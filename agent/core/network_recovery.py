from dataclasses import dataclass
import time

from agent.core.weak_net import BannerDetector, NetBudget, RecoveryResult, RecoveryStatus

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.event_sink import NotificationType
from maa.tasker import TaskerEventSink
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from agent.core.agent_common import _ControllerActionFailed, _check_visible, _checked_click, _find_and_click, _parse_param, _screencap


NET_OK = "ok"
NET_RECOVERED_INPLACE = "recovered_inplace"
NET_RECOVERED_HOME = "recovered_home"
NET_FAILED = "failed"

# 标题页安全点击坐标（避开右上角修复资源与底部版权区）
NET_TITLE_TAP_X = 960
NET_TITLE_TAP_Y = 540


class _NeedReenterHome(Exception):
    """内部控制信号：断线后已重连回大厅，需从大厅重新进入当前任务并续跑。"""


class _NetRecoveryFailed(Exception):
    """内部控制信号：断线重连超过上限或收到停止信号，需干净退出任务。"""


def _is_login_or_title_state(context: Context, image) -> bool:
    """判定当前画面是否处于标题页、登录公告或协议页。"""
    return (
        _check_visible(context, "Find_NetAgreement", image)
        or _check_visible(context, "Find_NetLoginAnnouncement", image)
        or _check_visible(context, "OCR_NetTitleScreen", image)
        or _check_visible(context, "WaitAnnouncement", image)
    )


@dataclass(frozen=True)
class _PopupEvidence:
    image: object
    kind: str
    box: object
    frame: object = None


_POPUP_PAIRS = (
    ("system", "OCR_NetSystemConfirmBtn", "OCR_NetSystemErrorPopup"),
    ("ingame", "OCR_NetPopupActionBtn", "OCR_NetInGameDisconnect"),
)


def _observe_network_popup(image, recognize, *, full_body, frame=None):
    def visible(node):
        result = recognize(node)
        return bool(result and result.hit)

    def find_box(node):
        result = recognize(node)
        return result.box if result and result.hit else None

    return _find_popup(image, find_box, visible, full_body=full_body, frame=frame)


def _exit_game_popup(image, find_box, visible, frame=None):
    if visible("OCR_ExitGamePrompt"):
        return _PopupEvidence(image, "exit_game", find_box("OCR_ExitGameCancel"), frame)
    return None


def _find_popup(image, find_box, visible, *, full_body, frame=None):
    exit_checked = False
    for kind, button, body in _POPUP_PAIRS:
        box = find_box(button)
        if box is not None or full_body:
            if not exit_checked:
                exit_checked = True
                exit_game = _exit_game_popup(image, find_box, visible, frame)
                if exit_game is not None:
                    return exit_game
            if visible(body):
                return _PopupEvidence(image, kind, box, frame)
    return None


def _try_dismiss_network_popup(context, image, *, full_body=True, evidence=None):
    if image is None or context.tasker.stopping:
        return None
    evidence = observe_network(context, image, full_body=full_body, blocked=False, evidence=evidence)
    if evidence is None:
        return None
    if evidence.box is None:
        return evidence.kind + "_no_btn"
    x, y, w, h = evidence.box
    _checked_click(context, x + w // 2, y + h // 2)
    return evidence.kind


def _banner_retry_box(context, image):
    if context.tasker.stopping:
        return None
    box = _recognize_node_cropped(context, "OCR_NetBannerRetryBtn", image)
    if box is not None and not context.tasker.stopping and not _check_visible(context, "OCR_ExitGamePrompt", image):
        return box
    return None


def _relogin_to_home(context: Context, max_retries: int = 1) -> bool:
    """
    从标题页/公告/协议状态自动重连回大厅 HomeFlag（不触发冷启动 LaunchGame）。
    """
    detector = BannerDetector()
    passive = False
    for attempt in range(1, max_retries + 1):
        if context.tasker.stopping:
            return False
        print(f"[Network] 开始自动重连登录回大厅（第 {attempt}/{max_retries} 次）...")
        deadline = time.monotonic() + 75.0
        last_tap = float("-inf")
        popup_hits = 0
        banner_clicks = 0
        home_frames = 0

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False

            img = _screencap(context)
            if img is not None:
                passive = (detector.tinted(context, img) if passive else
                           detector.blocked(context, img, time.monotonic))
            if img is None or passive:
                home_frames = 0
                if img is not None and banner_clicks < 3:
                    box = _banner_retry_box(context, img)
                    if context.tasker.stopping:
                        return False
                    if box is not None and time.monotonic() < deadline:
                        x, y, w, h = box
                        _checked_click(context, x + w // 2, y + h // 2)
                        banner_clicks += 1
                time.sleep(0.5)
                continue

            # 1. 优先处理登录途中再次弹出的断线弹窗
            popup = _try_dismiss_network_popup(context, img, full_body=False)
            if popup is not None:
                home_frames = 0
            if popup in ("system", "ingame"):
                popup_hits += 1
                time.sleep(1.2)
                if popup_hits >= 6:
                    print("[Network] 本轮重连连续出现断线弹窗过多，切换下一轮重试")
                    break
                continue
            if popup in ("system_no_btn", "ingame_no_btn"):
                time.sleep(0.5)
                continue

            # 两帧都必须通过启动流程的大厅及遮挡校验。
            if any(_find_and_click(context, node, img) for node in (
                "CloseAnnouncement", "CloseFriendPoints", "CloseCheckinReward", "CloseLobbyClickClose",
            )):
                home_frames = 0
                time.sleep(0.3)
                continue
            if _check_visible(context, "HomeFlag", img):
                home_frames += 1
                if home_frames >= 2:
                    print("[Network] 自动重连登录成功，已回到大厅")
                    return True
                time.sleep(0.3)
                continue
            home_frames = 0

            # 标题页辅助特征用于识别退回登录，出现入场提示后才点击。
            if (_check_visible(context, "Find_StartupLobbyUncovered", img)
                    and (_check_visible(context, "Find_NetAgreement", img)
                         or _check_visible(context, "OCR_NetTitleTapToStart", img))):
                now = time.monotonic()
                if now - last_tap >= 2.5:
                    print(f"[Network] 检测到标题/登录页，点击 ({NET_TITLE_TAP_X}, {NET_TITLE_TAP_Y}) 进入游戏")
                    _checked_click(context, NET_TITLE_TAP_X, NET_TITLE_TAP_Y)
                    last_tap = time.monotonic()
                    continue

            time.sleep(0.5)

        print(f"[Network] 第 {attempt}/{max_retries} 次重连超时，准备重试")

    print(f"[Network] 重连回大厅失败（已达最大重试次数 {max_retries}）")
    return False


def observe_network(context, image, *, detector=None, clock=None, blocked=None,
                    full_body=False, check_title=False, evidence=None):
    if context.tasker.stopping or image is None:
        return None
    if blocked is None:
        detector = detector or BannerDetector()
        blocked = detector.blocked(context, image, clock or time.monotonic)
    if blocked:
        return _PopupEvidence(image, "banner", None)
    def find_box(node):
        if not context.tasker.stopping:
            return _recognize_node_cropped(context, node, image)
        return None

    def visible(node):
        return not context.tasker.stopping and _check_visible(context, node, image)

    if evidence is not None and evidence.image is image:
        if evidence.kind in ("system", "ingame"):
            return _exit_game_popup(image, find_box, visible, evidence.frame) or evidence
        return evidence
    popup = _find_popup(image, find_box, visible, full_body=full_body)
    if popup is not None:
        return popup
    if check_title and not context.tasker.stopping and _is_login_or_title_state(context, image):
        return _PopupEvidence(image, "title", None)
    return None


def recover_episode(context, image, *, detector=None, clock=None, expected_node=None, blocked=None,
                    full_body=False, check_title=False, evidence=None, retry_kind=None, max_retries=1):
    clock = clock or time.monotonic
    detector = detector or BannerDetector()
    started = clock()
    kind = retry_kind or "none"

    def finish(status, verified=False):
        return RecoveryResult(status, verified, kind, clock() - started)

    if context.tasker.stopping:
        return finish(RecoveryStatus.STOPPED)
    if image is None and not retry_kind and not blocked:
        return finish(RecoveryStatus.OK)
    observation = observe_network(context, image, detector=detector, clock=clock, blocked=blocked,
                                  full_body=full_body, check_title=check_title, evidence=evidence)
    blocked = blocked or (observation is not None and observation.kind == "banner")
    if not blocked and observation is None and not retry_kind:
        return finish(RecoveryStatus.OK)
    passive = blocked
    if blocked:
        kind = "banner"
        image = None  # 重截横幅，避免对进入恢复前的按钮位置发出点击。
    deadline = started + 21
    passive_left = 15.0
    delay = 0.0
    verify_until = None
    previous_anchor = clean_since = None
    clicks = body_frames = 0
    while not context.tasker.stopping and clock() < deadline:
        if passive:
            previous_anchor = clean_since = None
            before = clock()
            if image is None:
                image = _screencap(context)
            if context.tasker.stopping:
                break
            still_blocked = image is not None and (
                detector.tinted(context, image) if kind == "banner" else detector.blocked(context, image, clock)
            )
            observation = None
            if still_blocked:
                kind = "banner"
                box = _banner_retry_box(context, image)
                if box is not None:
                    observation = _PopupEvidence(image, "banner", box)
            if context.tasker.stopping or clock() >= deadline:
                break
            passive_left -= clock() - before
            if passive_left <= 0:
                break
            if image is None or (still_blocked and observation is None):
                delay = 0.5 if image is not None and delay == 0 else 1.0
                wait = max(0, min(delay, passive_left, deadline - clock()))
                before = clock()
                if wait:
                    time.sleep(wait)
                passive_left -= clock() - before
                if passive_left <= 0:
                    break
                image = None
                continue
            passive = False
            body_frames = 0
            verify_until = None
            if not still_blocked:
                observation = observe_network(context, image, blocked=False, check_title=True)

        if observation is not None:
            previous_anchor = clean_since = None
            kind = observation.kind
            if kind == "title":
                try:
                    ok = _relogin_to_home(context, max_retries=max_retries)
                except _ControllerActionFailed:
                    ok = False
                return finish(RecoveryStatus.RETURNED_HOME if ok else RecoveryStatus.FAILED, ok)
            if observation.box is None:
                body_frames += 1
                if body_frames > 3:
                    passive, delay = True, 0
                    image = None
                    continue
                delay = 0.35
            else:
                if clicks >= 3 or context.tasker.stopping:
                    return finish(RecoveryStatus.FAILED)
                x, y, w, h = observation.box
                try:
                    _checked_click(context, x + w // 2, y + h // 2)
                except _ControllerActionFailed:
                    return finish(RecoveryStatus.FAILED)
                clicks += 1
                body_frames = 0
                delay = 0.5 if kind == "banner" else 0
            verify_until = None
        elif image is not None:
            body_frames = 0
            if clean_since is None:
                clean_since = clock()
            anchor = None
            if expected_node and _check_visible(context, expected_node, image):
                anchor = RecoveryStatus.RECOVERED_IN_PLACE
            elif _check_visible(context, "HomeFlag", image):
                anchor = RecoveryStatus.RETURNED_HOME
            if anchor and anchor == previous_anchor:
                return finish(anchor, True)
            previous_anchor = anchor
            delay = 0.35
        else:
            previous_anchor = clean_since = None
            delay = 0.35

        if verify_until is None and observation is None:
            verify_until = min(deadline, clock() + 6)
        remaining_until = verify_until or deadline
        if clock() >= remaining_until:
            if clean_since is not None and clock() - clean_since >= 6:
                return finish(RecoveryStatus.RECOVERED_IN_PLACE)
            break
        if delay:
            time.sleep(max(0, min(delay, remaining_until - clock())))
        if context.tasker.stopping:
            break
        if observation is not None and observation.kind == "banner":
            passive, delay = True, 0
            image = None
            continue
        image = _screencap(context)
        passive = image is not None and detector.blocked(context, image, clock)
        if passive:
            kind, delay = "banner", 0
        observation = None if passive or image is None else observe_network(
            context, image, blocked=False, full_body=body_frames > 0, check_title=True)
    if not context.tasker.stopping:
        print(
            f"[Network] 恢复失败 kind={kind} passive={passive} "
            f"passive_left={passive_left:.1f}s clicks={clicks} body_frames={body_frames}"
        )
    return finish(RecoveryStatus.STOPPED if context.tasker.stopping else RecoveryStatus.FAILED)


_STATUS = {
    RecoveryStatus.OK: NET_OK, RecoveryStatus.RECOVERED_IN_PLACE: NET_RECOVERED_INPLACE,
    RecoveryStatus.RETURNED_HOME: NET_RECOVERED_HOME, RecoveryStatus.FAILED: NET_FAILED,
    RecoveryStatus.STOPPED: NET_FAILED,
}


def _recover_network(context, image=None, *, expected_node=None, max_retries=1,
                     full_body=True, check_title=True, evidence=None):
    if context.tasker.stopping:
        return NET_FAILED
    if image is None:
        image = _screencap(context)
    result = recover_episode(context, image, full_body=full_body, check_title=check_title, evidence=evidence,
                             expected_node=expected_node, max_retries=max_retries)
    return _STATUS[result.status]


class _NetGuard:
    def __init__(self, min_interval=2.5, *, clock=None):
        self.clock = clock or (lambda: time.monotonic())
        self.budget = NetBudget()
        self.detector = BannerDetector()
        self.min_interval = min_interval
        self._last_check = self._last_title = float("-inf")
        self._last_body = self._last_progress = self.clock()
        self._miss_since = None
        self._in_recovery = False
        self._negatives = 0

    @property
    def recovery_seq(self):
        return self.budget.recovery_seq

    recoveries = recovery_seq

    def classify(self, context, image):
        self.budget.expire(self.clock())
        blocked = self.detector.blocked(context, image, self.clock)
        if self.budget.last_blocked and not blocked:
            self._negatives = 0
        self.budget.last_blocked = blocked or image is None
        self.require_budget()
        return blocked

    def require_budget(self):
        if not self.budget.exhausted:
            return
        if self.budget.unproductive >= 6:
            raise _NetRecoveryFailed("连续六次恢复后业务无推进")
        raise _NetRecoveryFailed("连续三次网络恢复失败")

    def mark_progress(self):
        self.budget.expire(self.clock())
        self.require_budget()
        self.budget.mark_progress()
        if not self.budget.last_blocked:
            self._last_progress = self.clock()
            self._miss_since = None
            self._negatives = 0

    def body_due(self):
        return self.clock() - self._last_body >= 10

    def body_checked(self):
        self._last_body = self.clock()

    def resolve_blocked(self, context, image, expected_node):
        status = self.check(context, image, expected_node=expected_node, blocked=True)
        if status == NET_FAILED:
            raise _NetRecoveryFailed("网络恢复停止")
        return (RecoveryStatus.RETURNED_HOME if status == NET_RECOVERED_HOME
                else RecoveryStatus.RECOVERED_IN_PLACE)

    def check(self, context, image=None, *, expected_node=None, force=False, evidence=None,
              max_retries=1, blocked=None, full_body=False, check_title=False, retry_kind=None):
        if context.tasker.stopping:
            return NET_FAILED
        if self._in_recovery:
            return NET_OK
        now = self.clock()
        if self._miss_since is None:
            self._miss_since = now
        interval = min(10, self.min_interval * 2 ** min(2, max(0, self._negatives - 1)))
        due = force or evidence is not None or now - self._last_check >= interval
        if image is None and not blocked:
            if not due:
                return NET_OK
            try:
                image = _screencap(context)
            finally:
                self._last_check = self.clock()
        if blocked is None:
            blocked = self.classify(context, image)
        else:
            self.require_budget()
        if not blocked and not due:
            return NET_OK
        miss_start = self._last_progress if force else self._miss_since
        check_title = check_title or (now - miss_start >= 4 and (force or now - self._last_title >= 5))
        self._in_recovery = True
        try:
            while not context.tasker.stopping:
                result = recover_episode(context, image, detector=self.detector, clock=self.clock,
                                         expected_node=expected_node, blocked=blocked, full_body=full_body,
                                         check_title=check_title, evidence=evidence,
                                         retry_kind=retry_kind, max_retries=1)
                if context.tasker.stopping or result.status == RecoveryStatus.STOPPED:
                    return NET_FAILED
                self.budget.on_episode(result, self.clock())
                self.require_budget()
                if result.status != RecoveryStatus.FAILED:
                    if result.status == RecoveryStatus.OK:
                        self._negatives += 1
                    else:
                        self._last_progress = self.clock()
                        self._negatives = 0
                        self._miss_since = None
                        self.budget.last_blocked = False
                    return _STATUS[result.status]
                end = self.clock() + self.budget.failures
                while not context.tasker.stopping and self.clock() < end:
                    time.sleep(max(0, min(0.2, end - self.clock())))
                if context.tasker.stopping:
                    return NET_FAILED
                image = _screencap(context)
                blocked = self.classify(context, image)
                retry_kind, check_title, evidence = result.kind, True, None
            return NET_FAILED
        finally:
            self._last_check = self.clock()
            if check_title:
                self._last_title = self._last_check
            self._in_recovery = False

    def check_or_raise(
        self,
        context: Context,
        image=None,
        *,
        expected_node: str | None = None,
        force: bool = False,
        evidence=None,
        max_retries: int = 1,
        blocked=None,
    ) -> bool:
        """
        返回 True 表示发生了原地恢复（调用方应重截继续）；
        若重连回大厅则抛出 _NeedReenterHome，恢复失败则抛出 _NetRecoveryFailed。
        """
        status = self.check(
            context,
            image,
            expected_node=expected_node,
            force=force, evidence=evidence, blocked=blocked,
            max_retries=max_retries,
        )
        if status == NET_RECOVERED_HOME:
            raise _NeedReenterHome()
        if status == NET_FAILED:
            raise _NetRecoveryFailed()
        return status == NET_RECOVERED_INPLACE


_NET_NODE_ROIS = {
    "OCR_NetSystemConfirmBtn": (800, 540, 700, 260),
    "OCR_NetSystemErrorPopup": (360, 260, 1200, 480),
    "OCR_NetPopupActionBtn": (640, 580, 640, 220),
    "OCR_NetBannerRetryBtn": (640, 580, 640, 220),
    "OCR_NetInGameDisconnect": (520, 340, 880, 280),
    "OCR_ExitGameCancel": (675, 615, 255, 150),
    "OCR_NetTitleTapToStart": (700, 830, 520, 110),
    "OCR_NetTitleCopyright": (680, 995, 560, 75),
}


def _recognize_node_cropped(context: Context, node: str, image, roi=None):
    """对单 ROI 纯识别节点在 Agent 侧先裁图再识别，并将命中框映回全图坐标。"""
    target_roi = roi or _NET_NODE_ROIS.get(node)
    shape = getattr(image, "shape", None)
    if target_roi and shape is not None and len(shape) >= 2:
        img_h, img_w = int(shape[0]), int(shape[1])
        x0 = max(0, min(img_w, int(target_roi[0])))
        y0 = max(0, min(img_h, int(target_roi[1])))
        x1 = max(x0, min(img_w, x0 + int(target_roi[2])))
        y1 = max(y0, min(img_h, y0 + int(target_roi[3])))
        cw, ch = x1 - x0, y1 - y0
        if cw > 0 and ch > 0 and (cw < img_w or ch < img_h):
            crop = image[y0:y1, x0:x1]
            result = context.run_recognition(
                node, crop, {node: {"recognition": {"param": {"roi": [0, 0, cw, ch]}}}},
            )
            if result and result.hit and result.box is not None:
                bx, by, bw, bh = result.box
                return (bx + x0, by + y0, bw, bh)
            return None
    result = context.run_recognition(node, image)
    if result and result.hit and result.box is not None:
        return tuple(result.box)
    return None


@AgentServer.custom_recognition("net_popup_guard")
class NetPopupGuard(CustomRecognition):
    """供纯 Pipeline 导航 [JumpBack] 按需顺序检测网络弹窗，避免正文被引擎提前预取。"""

    def analyze(self, context: Context, argv: CustomRecognition.AnalyzeArg):
        if context.tasker.stopping or argv.image is None:
            return None
        param = _parse_param(argv.custom_recognition_param)
        button = param.get("button")
        body = param.get("body")
        if not button or not body:
            return None
        btn_box = _recognize_node_cropped(context, button, argv.image)
        if btn_box is None or context.tasker.stopping:
            return None
        body_box = _recognize_node_cropped(context, body, argv.image)
        if body_box is None or _check_visible(context, "OCR_ExitGamePrompt", argv.image):
            return None
        return CustomRecognition.AnalyzeResult(box=btn_box, detail={"button": button, "body": body})


@AgentServer.custom_action("net_relogin_to_home")
class NetReloginToHome(CustomAction):
    """供纯 Pipeline 导航节点在被踢回标题页时调用的重连动作。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        max_retries = max(1, int(param.get("max_retries", 1)))
        return _relogin_to_home(context, max_retries=max_retries)


# task_id 标识一次运行。两个 JumpBack 节点共享守卫，交错运行的任务各自计数。
_navigation_runs = {}


@AgentServer.tasker_sink()
class NavigationRecoveryLifecycle(TaskerEventSink):
    def on_tasker_task(self, tasker, noti_type, detail):
        if noti_type in (NotificationType.Starting, NotificationType.Succeeded, NotificationType.Failed):
            _navigation_runs.pop(detail.task_id, None)


@AgentServer.custom_action("net_wait_recover")
class NetWaitRecover(CustomAction):
    def run(self, context, argv):
        if context.tasker.stopping:
            return False
        task = argv.task_detail
        previous = _navigation_runs.get(task.task_id)
        guard = previous[0] if previous else _NetGuard()
        try:
            if previous and len(task.node_id_list) > previous[1] + 1:
                # 只认已完成的业务节点；横幅和弹窗互相切换不算推进。
                for index in range(len(task.node_id_list) - 1, previous[1] - 1, -1):
                    if context.tasker.stopping:
                        return False
                    node = context.tasker.get_node_detail(task.node_id_list[index])
                    if node and node.completed and node.name not in ("NetWaitBanner", "NetHandlePopup"):
                        guard.mark_progress()
                        break
            _navigation_runs[task.task_id] = guard, len(task.node_id_list)
            banner = argv.node_name == "NetWaitBanner"
            return guard.check(context, blocked=True if banner else None, force=True,
                               full_body=not banner, check_title=True,
                               retry_kind="banner" if banner else "popup") != NET_FAILED
        except _NetRecoveryFailed as exc:
            print(f"[Network] {exc}")
            return False
