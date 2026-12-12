from dataclasses import dataclass, field
import re
from threading import Lock
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction
from maa.event_sink import NotificationType
from maa.tasker import TaskerEventSink

from agent.core.agent_common import _ControllerActionFailed, _check_visible, _screencap
from agent.core.weak_net import BannerDetector, FrameSession, NetBudget, RecoveryResult, RecoveryStatus


class _NeedReenterHome(Exception):
    """断线恢复后已回到大厅，原业务页面需要重新进入。"""


class _NetRecoveryFailed(Exception):
    """网络恢复超过上限或任务已停止。"""


def _is_login_or_title_state(context: Context, image) -> bool:
    for node in ("Find_NetAgreement", "Find_NetLoginAnnouncement", "OCR_NetTitleScreen", "WaitAnnouncement"):
        if context.tasker.stopping:
            return False
        if _check_visible(context, node, image):
            return True
    return False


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
_SYSTEM_BTN_RE = re.compile(r"^(确定|确认|重试)$")
_INGAME_BTN_RE = re.compile(r"^(点击重试|点击关闭|确定|确认|重试|重新连接|关闭)$")
_LOBBY_CLOSERS = (
    "CloseAnnouncement", "CloseFriendPoints", "CloseCheckinReward", "CloseLobbyClickClose",
    "CloseWebBannerPopup",
)
_RESTART_BACKOFF = (15, 30, 60, 90, 120)
_DEFAULT_GAME_PACKAGE = "com.stove.epic7.google"


def _game_package(context):
    getter = getattr(context, "get_node_data", None)
    data = getter("LaunchGame") if callable(getter) else None
    for key in ("action", "param", "package"):
        data = data.get(key) if isinstance(data, dict) else None
    return data.strip() if isinstance(data, str) and data.strip() else _DEFAULT_GAME_PACKAGE


def _restart_frame(context):
    try:
        return _screencap(context)
    except RuntimeError:
        return None


def _node_roi(context, node):
    getter = getattr(context, "get_node_data", None)
    data = getter(node) if callable(getter) else None
    if not isinstance(data, dict):
        return None
    rec = data.get("recognition")
    param = rec.get("param") if isinstance(rec, dict) else None
    roi = param.get("roi") if isinstance(param, dict) else None
    if isinstance(roi, (list, tuple)) and len(roi) == 4:
        return tuple(roi)
    return None


def _box_in_roi(box, roi):
    if box is None or roi is None:
        return True
    x, y, w, h = box
    rx, ry, rw, rh = roi
    cx, cy = x + w // 2, y + h // 2
    return rx <= cx <= rx + rw and ry <= cy <= ry + rh


def _pick_gate_box(result, pattern, roi):
    if not result or not result.hit:
        return None
    items = getattr(result, "filtered_results", None) or (getattr(result, "best_result", None),)
    for item in items:
        if item is None:
            continue
        text = str(getattr(item, "text", "") or "").strip()
        box = getattr(item, "box", None)
        if box is not None and (not text or pattern.search(text)) and _box_in_roi(box, roi):
            return tuple(box)
    box = getattr(result, "box", None)
    if box is not None and _box_in_roi(box, roi):
        best = getattr(result, "best_result", None)
        text = str(getattr(best, "text", "") or "").strip() if best is not None else ""
        if not text or pattern.search(text):
            return tuple(box)
    return None


def _observe_network_popup(image, recognize, *, full_body, frame=None, context=None):
    def visible(node):
        result = recognize(node)
        return bool(result and result.hit)

    def find_box(node):
        result = recognize(node)
        return result.box if result and result.hit else None

    gate_roi = _node_roi(context, "OCR_NetNavigationButton") if context is not None else None
    if gate_roi is not None:
        gate = recognize("OCR_NetNavigationButton")
        gate_hit = bool(gate and gate.hit)
        if not gate_hit and not full_body:
            return None
        if gate_hit:
            if visible("OCR_ExitGamePrompt"):
                return _PopupEvidence(image, "exit_game", find_box("OCR_ExitGameCancel"), frame)
            sys_box = _pick_gate_box(gate, _SYSTEM_BTN_RE, _node_roi(context, "OCR_NetSystemConfirmBtn"))
            in_box = _pick_gate_box(gate, _INGAME_BTN_RE, _node_roi(context, "OCR_NetPopupActionBtn"))
            if sys_box is not None and visible("OCR_NetSystemErrorPopup"):
                return _PopupEvidence(image, "system", sys_box, frame)
            if in_box is not None and visible("OCR_NetInGameDisconnect"):
                return _PopupEvidence(image, "ingame", in_box, frame)
            if not full_body:
                return None
        if visible("OCR_ExitGamePrompt"):
            return _PopupEvidence(image, "exit_game", find_box("OCR_ExitGameCancel"), frame)
        for kind, _, body in _POPUP_PAIRS:
            if visible(body):
                return _PopupEvidence(image, kind, None, frame)
        return None

    exit_checked = False
    for kind, button, body in _POPUP_PAIRS:
        box = find_box(button)
        if box is not None or full_body:
            if not exit_checked:
                exit_checked = True
                if visible("OCR_ExitGamePrompt"):
                    return _PopupEvidence(image, "exit_game", find_box("OCR_ExitGameCancel"), frame)
            if visible(body):
                return _PopupEvidence(image, kind, box, frame)
    return None


def has_network_popup(screen, frame) -> bool:
    """低开销弱网弹窗检测：优先单次合并按钮预检，未命中时跳过大正文 OCR。"""
    context = getattr(screen, "context", None)
    if _node_roi(context, "OCR_NetNavigationButton") is not None:
        gate = screen.recognize(frame, "OCR_NetNavigationButton")
        if not (gate and gate.hit):
            return False
        sys_box = _pick_gate_box(gate, _SYSTEM_BTN_RE, _node_roi(context, "OCR_NetSystemConfirmBtn"))
        if sys_box is not None and screen.visible(frame, "OCR_NetSystemErrorPopup"):
            return True
        in_box = _pick_gate_box(gate, _INGAME_BTN_RE, _node_roi(context, "OCR_NetPopupActionBtn"))
        if in_box is not None and screen.visible(frame, "OCR_NetInGameDisconnect"):
            return True
        return False
    return (screen.visible(frame, "OCR_NetSystemErrorPopup")
            or screen.visible(frame, "OCR_NetInGameDisconnect"))


@dataclass
class _RecoveryInput:
    submitted: dict[str, int] = field(default_factory=dict)

    def observe(self, action, *, valid):
        # 同一按钮须在两帧有效截图上消失，才允许再次提交。
        for kind, absent in tuple(self.submitted.items()):
            if not valid or kind == action:
                self.submitted[kind] = 0
            elif absent:
                del self.submitted[kind]
            else:
                self.submitted[kind] = 1
        return action is not None and action not in self.submitted

    def submit(self, context, action, box):
        self.submitted[action] = 0
        x, y, w, h = box
        try:
            sent = context.tasker.controller.post_click(x + w // 2, y + h // 2).wait().succeeded
        except Exception:
            sent = False
        print(f"[Network] {'已发点击' if sent else '点击结果不明'}（{action}），等待新画面确认")


def observe_network(screen, frame, *, full_body=False, evidence=None):
    if evidence is not None and evidence.image is frame.image:
        if evidence.kind != "exit_game" and screen.visible(frame, "OCR_ExitGamePrompt"):
            return _PopupEvidence(frame.image, "exit_game", screen.find_box(frame, "OCR_ExitGameCancel"))
        return evidence
    return _observe_network_popup(
        frame.image, lambda node: screen.recognize(frame, node), full_body=full_body,
        context=getattr(screen, "context", None),
    )


def recover_episode(context, image, *, detector=None, clock=None, expected_node=None, blocked=None,
                    full_body=False, check_title=False, evidence=None, retry_kind=None,
                    guard=None, hard_deadline=None, capture=None):
    clock = clock or time.monotonic
    detector = detector or BannerDetector()
    capture = capture or _screencap
    started = clock()
    login_deadline = hard_deadline if hard_deadline is not None else started + 75
    input_state = guard.recovery_input if guard is not None else _RecoveryInput()
    # 恢复识别与业务帧共用固定 ROI 裁图和坐标映射。
    screen = FrameSession(context, _ControllerActionFailed, clock=clock, net=guard)
    kind = retry_kind or "none"
    active = retry_kind is not None or bool(blocked)
    login = retry_kind == "title"
    deadline = login_deadline if login else min(started + 21, login_deadline)
    banner = bool(blocked) or retry_kind == "banner"
    waiting_body = full_body
    clean_since = previous_anchor = None
    stage = None
    clicks = 0
    banner_deadline = None

    def enter(stage_name, message):
        nonlocal stage
        if stage != stage_name:
            stage = stage_name
            print(f"[Network] {message}")

    def finish(status, verified=False):
        return RecoveryResult(status, verified, "title" if login else kind, clock() - started)

    while not context.tasker.stopping and clock() < deadline:
        action = box = popup = anchor = None
        delay = 0.35
        if image is not None:
            frame = screen.adopt(image, classify=False)

            def visible(node):
                return screen.visible(frame, node)

            def find_box(node):
                return screen.find_box(frame, node)

            was_banner = banner
            banner = (blocked if blocked is not None else
                      detector.tinted(context, image) if banner else detector.blocked(context, image, clock))
            if banner:
                if not login and banner_deadline is None:
                    banner_deadline = clock() + 15
                kind = action = "banner"
                # 转圈或重试文字短暂消失时，蓝底仍属于同一次遮挡。
                if action not in input_state.submitted:
                    box = find_box("OCR_NetBannerRetryBtn")
                    if box is not None and visible("OCR_ExitGamePrompt"):
                        box = None
            else:
                banner_deadline = None
                popup = observe_network(screen, frame, full_body=waiting_body or was_banner, evidence=evidence)
                waiting_body = popup is not None and popup.box is None
                if popup is not None:
                    kind, box = popup.kind, popup.box
                    action = kind if box is not None else None
                else:
                    if not login and (active or check_title) and _is_login_or_title_state(context, image):
                        login = True
                    if login:
                        deadline = login_deadline
                        for node in _LOBBY_CLOSERS:
                            box = find_box(node)
                            if box is not None:
                                action = node
                                break
                        if action is None:
                            if visible("HomeFlag"):
                                anchor = RecoveryStatus.RETURNED_HOME
                            elif (not visible("WaitAnnouncement")
                                  and (visible("Find_NetAgreement") or visible("OCR_NetTitleTapToStart"))):
                                action, box = "title", (960, 540, 0, 0)
                    elif active:
                        if expected_node and visible(expected_node):
                            anchor = RecoveryStatus.RECOVERED_IN_PLACE
                        elif visible("HomeFlag"):
                            anchor = RecoveryStatus.RETURNED_HOME

        if context.tasker.stopping:
            break
        if banner_deadline is not None and clock() >= banner_deadline:
            break
        if not (active or banner or popup is not None or login):
            return finish(RecoveryStatus.OK)
        if guard is not None:
            guard.block_input()
        active = True

        may_click = input_state.observe(action, valid=image is not None)
        if banner or popup is not None or action is not None:
            clean_since = previous_anchor = None
            if may_click and box is not None and clock() < deadline and not context.tasker.stopping:
                if clicks >= 6:
                    enter("limit", "本轮恢复点击次数耗尽")
                    break
                clicks += 1
                screen.clear()
                input_state.submit(context, action, box)
                stage = "verify"
            elif action in input_state.submitted:
                enter("verify", "等待已提交点击的画面变化")
            else:
                enter("wait", f"遮挡仍在，等待可操作按钮（{kind}）")
            delay = 0.5
        elif anchor is not None and anchor == previous_anchor and not context.tasker.stopping:
            enter("home" if anchor is RecoveryStatus.RETURNED_HOME else "resumed",
                  "已确认回大厅" if anchor is RecoveryStatus.RETURNED_HOME else "已确认原地恢复")
            return finish(anchor, True)
        elif image is not None and not login:
            now = clock()
            if clean_since is None:
                clean_since = now
                if kind in ("ingame", "system"):
                    deadline = min(max(deadline, clean_since + 15), login_deadline)
            enter("anchor", "遮挡已消退，核验业务锚点或大厅")
            clean_window = 15 if kind in ("ingame", "system") else 6
            if now - clean_since >= clean_window:
                enter("unverified", "锚点未确认，交由业务继续核验")
                return finish(RecoveryStatus.RECOVERED_IN_PLACE)
        else:
            clean_since = None
            if login:
                enter("login", "等待登录回大厅")

        previous_anchor = anchor
        now = now if clean_since is not None else clock()
        remaining = (min(deadline, banner_deadline) if banner_deadline is not None else deadline) - now
        if clean_since is not None:
            clean_window = 15 if kind in ("ingame", "system") else 6
            remaining = min(remaining, clean_since + clean_window - now)
        if remaining <= 0 or context.tasker.stopping:
            break
        time.sleep(min(delay, remaining))
        if context.tasker.stopping or clock() >= deadline:
            break
        image = capture(context)
        blocked = evidence = None

    if context.tasker.stopping:
        return finish(RecoveryStatus.STOPPED)
    print(f"[Network] 恢复失败 kind={'title' if login else kind} stage={stage} clicks={clicks}")
    return finish(RecoveryStatus.FAILED)


class _NetGuard:
    def __init__(self, min_interval=2.5, *, clock=None, restart_enabled=True,
                 restart_backoff=_RESTART_BACKOFF, warm_start_window=18, cold_start_delay=2):
        self.clock = clock or (lambda: time.monotonic())
        self.budget = NetBudget()
        self.detector = BannerDetector()
        self.min_interval = min_interval
        self._last_check = self._last_title = float("-inf")
        self._last_body = self._last_progress = self.clock()
        self._miss_since = None
        self._in_recovery = False
        self._restart_lock = Lock()
        self._restart_failure = None
        self._restart_backoff = tuple(restart_backoff) if restart_enabled else ()
        self._warm_start_window = warm_start_window
        self._cold_start_delay = cold_start_delay
        self._negatives = 0
        self._banner_blocked = False
        self._obstruction_active = False
        self.input_epoch = 0
        self.recovery_input = _RecoveryInput()
        self.navigation_cursor = 0

    @property
    def recovery_seq(self):
        return self.budget.recovery_seq

    recoveries = recovery_seq

    def block_input(self):
        if not (self._banner_blocked or self._obstruction_active):
            self.input_epoch += 1
        self._obstruction_active = True

    def input_allowed(self, epoch):
        return (epoch == self.input_epoch and not self._banner_blocked
                and not self._obstruction_active and not self._in_recovery)

    def classify(self, context, image):
        self.budget.expire(self.clock())
        if image is None or context.tasker.stopping:
            self.budget.last_blocked = True
            return False
        blocked = (self.detector.tinted(context, image) if self._banner_blocked
                   else self.detector.blocked(context, image, self.clock))
        if blocked and not (self._banner_blocked or self._obstruction_active):
            self.input_epoch += 1
        if self._banner_blocked and not blocked:
            self._negatives = 0
        self._banner_blocked = blocked
        self.budget.last_blocked = blocked or self._obstruction_active
        self.require_budget()
        return blocked

    def require_budget(self):
        if self._restart_failure is not None:
            raise _NetRecoveryFailed(self._restart_failure)
        if not self.budget.exhausted:
            return
        if self.budget.unproductive >= 6:
            raise _NetRecoveryFailed("网络恢复预算耗尽，连续六次恢复后业务无推进")
        raise _NetRecoveryFailed("网络恢复预算耗尽，连续三次网络恢复失败")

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
        if status in (RecoveryStatus.RECOVERED_IN_PLACE, RecoveryStatus.RETURNED_HOME):
            return status
        raise _NetRecoveryFailed("网络恢复停止")

    def _wait_restart(self, context, deadline):
        while not context.tasker.stopping:
            remaining = deadline - self.clock()
            if remaining <= 0:
                return True
            time.sleep(min(0.5, remaining))
        return False

    def _observe_warm_start(self, context, expected_node):
        deadline = self.clock() + self._warm_start_window
        screen = FrameSession(context, _ControllerActionFailed, clock=self.clock, net=self)
        previous_business = False
        while not context.tasker.stopping:
            image = _restart_frame(context)
            business = False
            if image is not None and not self.detector.blocked(context, image, self.clock):
                frame = screen.adopt(image, classify=False)
                if observe_network(screen, frame, full_body=True) is None:
                    if (_is_login_or_title_state(context, image)
                            or any(screen.visible(frame, node) for node in ("HomeFlag", *_LOBBY_CLOSERS))):
                        return image, False
                    business = bool(expected_node and screen.visible(frame, expected_node))
                    if business and previous_business:
                        return image, True
            previous_business = business
            if self.clock() >= deadline or not self._wait_restart(context, min(deadline, self.clock() + 0.5)):
                break
        return None, False

    @staticmethod
    def _post_app(operation, package, label):
        try:
            job = operation(package)
            result = job.wait() if callable(getattr(job, "wait", None)) else job
            if result.succeeded:
                return
            print(f"[Network] 控制器{label}游戏返回失败: package={package}")
        except Exception as exc:
            print(f"[Network] 控制器{label}游戏异常: package={package} err={exc}")
            raise _NetRecoveryFailed(f"控制器{label}游戏失败") from exc
        raise _NetRecoveryFailed(f"控制器{label}游戏失败")

    def _finish_recovery(self, result):
        self._last_progress = self.clock()
        self._negatives = 0
        self._miss_since = None
        self._banner_blocked = self._obstruction_active = self.budget.last_blocked = False
        return result.status

    def _can_restart(self, context):
        if not self._restart_backoff or self._restart_failure is not None or self.budget.unproductive >= 6:
            return False
        controller = getattr(context.tasker, "controller", None)
        start = getattr(controller, "post_start_app", None) if "post_start_app" in dir(controller) else None
        return callable(start)

    def _restart_after_l1(self, context, expected_node, *, initial_delay=None):
        if context.tasker.stopping:
            return RecoveryStatus.STOPPED
        if self._restart_failure is not None or self.budget.unproductive >= 6:
            self.require_budget()
        if not self._restart_backoff:
            self.require_budget()
            return RecoveryStatus.FAILED
        controller = getattr(context.tasker, "controller", None)
        # Maa 的启停接口是控制器公开方法。旧控制器可能只提供截图和输入。
        start = getattr(controller, "post_start_app", None) if "post_start_app" in dir(controller) else None
        if not callable(start):
            self.require_budget()
            return RecoveryStatus.FAILED
        if not self._restart_lock.acquire(blocking=False):
            raise _NetRecoveryFailed("网络恢复正在进行")
        try:
            self.block_input()
            self.budget.last_blocked = True
            package = _game_package(context)
            delays = (initial_delay, *self._restart_backoff) if initial_delay is not None else self._restart_backoff
            for delay in delays:
                if delay > 0 and not self._wait_restart(context, self.clock() + delay):
                    return RecoveryStatus.STOPPED
                ctrl = getattr(context.tasker, "controller", None)
                start_op = getattr(ctrl, "post_start_app", None)
                self._post_app(start_op, package, "启动")
                image, business = self._observe_warm_start(context, expected_node)
                if context.tasker.stopping:
                    return RecoveryStatus.STOPPED
                if business:
                    result = RecoveryResult(RecoveryStatus.RECOVERED_IN_PLACE, True, "restart", 0)
                else:
                    if image is None:
                        ctrl = getattr(context.tasker, "controller", None)
                        self._post_app(getattr(ctrl, "post_stop_app", None), package, "停止")
                        if not self._wait_restart(context, self.clock() + self._cold_start_delay):
                            return RecoveryStatus.STOPPED
                        ctrl = getattr(context.tasker, "controller", None)
                        self._post_app(getattr(ctrl, "post_start_app", None), package, "启动")
                        self.recovery_input = _RecoveryInput()
                    result = recover_episode(context, image, detector=self.detector, clock=self.clock,
                                             full_body=True, retry_kind="title", guard=self, capture=_restart_frame)
                if context.tasker.stopping or result.status is RecoveryStatus.STOPPED:
                    return RecoveryStatus.STOPPED
                if result.verified and result.status in (RecoveryStatus.RETURNED_HOME,
                                                         RecoveryStatus.RECOVERED_IN_PLACE):
                    self.budget.on_episode(result, self.clock())
                    self.input_epoch += 1
                    return self._finish_recovery(result)
            raise _NetRecoveryFailed("长时间断网重登失败")
        except _NetRecoveryFailed as exc:
            self._restart_failure = str(exc)
            raise
        finally:
            self._restart_lock.release()

    def check(self, context, image=None, *, expected_node=None, force=False, evidence=None,
              blocked=None, full_body=False, check_title=False, retry_kind=None):
        if context.tasker.stopping:
            return RecoveryStatus.STOPPED
        if self._in_recovery or self._restart_lock.locked():
            raise _NetRecoveryFailed("网络恢复正在进行")
        now = self.clock()
        self.budget.expire(now)
        if self.budget.short_recovery_exhausted:
            return self._restart_after_l1(context, expected_node)
        self.require_budget()
        hard_deadline = now + 75
        if self._miss_since is None:
            self._miss_since = now
        interval = min(10, self.min_interval * 2 ** min(2, max(0, self._negatives - 1)))
        due = (force or self._obstruction_active or retry_kind is not None or evidence is not None
               or now - self._last_check >= interval)
        if image is None and not blocked:
            if not due:
                return RecoveryStatus.OK
            try:
                image = _screencap(context)
            finally:
                self._last_check = self.clock()
        if blocked is None:
            if retry_kind == "banner" and image is not None:
                # Pipeline 已识别横幅，重截图仅核对蓝底是否仍在。
                blocked = self.detector.tinted(context, image)
            else:
                blocked = self.classify(context, image)
        if not blocked and not due:
            return RecoveryStatus.OK
        miss_start = self._last_progress if force else self._miss_since
        check_title = check_title or (now - miss_start >= 4 and (force or now - self._last_title >= 5))
        self._in_recovery = True
        try:
            while not context.tasker.stopping:
                result = recover_episode(context, image, detector=self.detector, clock=self.clock,
                                         expected_node=expected_node, blocked=blocked, full_body=full_body,
                                         check_title=check_title, evidence=evidence,
                                         retry_kind=retry_kind, guard=self, hard_deadline=hard_deadline)
                if context.tasker.stopping or result.status == RecoveryStatus.STOPPED:
                    return RecoveryStatus.STOPPED
                self.budget.on_episode(result, self.clock())
                if result.status is RecoveryStatus.FAILED and (
                    self.budget.short_recovery_exhausted or self.clock() >= hard_deadline
                ):
                    return self._restart_after_l1(context, expected_node)
                self.require_budget()
                if result.status != RecoveryStatus.FAILED:
                    if result.status == RecoveryStatus.OK:
                        self._negatives += 1
                        if (force and expected_node and image is not None
                                and self._can_restart(context)
                                and not _check_visible(context, expected_node, image)
                                and not _check_visible(context, "HomeFlag", image)):
                            return self._restart_after_l1(context, expected_node, initial_delay=0)
                    else:
                        return self._finish_recovery(result)
                    if image is not None:
                        self._banner_blocked = self._obstruction_active = False
                        self.budget.last_blocked = False
                    return result.status
                end = min(hard_deadline, self.clock() + self.budget.failures)
                while not context.tasker.stopping and self.clock() < end:
                    time.sleep(max(0, min(0.2, end - self.clock())))
                if context.tasker.stopping:
                    return RecoveryStatus.STOPPED
                if self.clock() >= hard_deadline:
                    return self._restart_after_l1(context, expected_node)
                image = _screencap(context)
                blocked = self.classify(context, image)
                retry_kind, check_title, evidence = result.kind, True, None
            return RecoveryStatus.STOPPED
        finally:
            self._last_check = self.clock()
            if check_title:
                self._last_title = self._last_check
            self._in_recovery = False

    def check_or_raise(self, context: Context, image=None, **probe) -> bool:
        """
        返回 True 表示发生了原地恢复（调用方应重截继续）；
        若重连回大厅则抛出 _NeedReenterHome，恢复失败则抛出 _NetRecoveryFailed。
        """
        status = self.check(context, image, **probe)
        if status is RecoveryStatus.RETURNED_HOME:
            raise _NeedReenterHome("网络恢复后已回到大厅")
        if status in (RecoveryStatus.FAILED, RecoveryStatus.STOPPED):
            raise _NetRecoveryFailed("网络恢复超时或任务已停止")
        return status is RecoveryStatus.RECOVERED_IN_PLACE


_task_guards = {}
_RECOVERY_NODES = {"NetWaitBanner", "NetHandlePopup", "NetRecoverArenaTitle", "NetRecoverShopTitle"}
_HOME_ROUTES = {
    "AltarDaily": "AltarOpenBattle",
    "ArenaDaily": "CheckArenaHome",
    "DailyShop": "ClickDailyShopEntry",
    "DailyShopEnergy": "DailyShopEnergyEntry",
    "HuntDaily": "HuntOpenBattle",
    "LabyrinthShop": "LabyrinthOpenBattle",
    "RiftDaily": "RiftOpenBattle",
    "SecretShop": "ClickSecretShopEntry",
    "StartUp": "ConfirmHomeSettled",
    "WorldBossDaily": "WorldBossFromHome",
    "WorldBossFromGuild": "WorldBossFromHome",
    "WorldBossResume": "WorldBossFromHome",
}


def task_recovery_guard(context, *, task=None, clock=None):
    job = None
    if task is not None:
        task_id = task.task_id
    else:
        get_job = getattr(context, "get_task_job", None)
        try:
            job = get_job() if get_job is not None else None
        except ValueError:
            pass
        task_id = job.job_id if job is not None else None
    if type(task_id) is not int or task_id <= 0:
        return _NetGuard(clock=clock)
    if task_id not in _task_guards:
        guard = _NetGuard(clock=clock)
        detail = task if task is not None else job.get()
        history = getattr(detail, "node_id_list", None)
        if isinstance(history, list):
            guard.navigation_cursor = len(history)
        _task_guards[task_id] = guard
    return _task_guards[task_id]


@AgentServer.tasker_sink()
class NavigationRecoveryLifecycle(TaskerEventSink):
    def on_tasker_task(self, tasker, noti_type, detail):
        if noti_type in (NotificationType.Starting, NotificationType.Succeeded, NotificationType.Failed):
            _task_guards.pop(detail.task_id, None)


def _navigation_guard(context, task):
    guard = task_recovery_guard(context, task=task)
    entry = getattr(task, "entry", None)
    for node_id in reversed(task.node_id_list[guard.navigation_cursor:]):
        if context.tasker.stopping:
            break
        node = context.tasker.get_node_detail(node_id)
        if not node or node.completed is not True or node.name in _RECOVERY_NODES or node.name == entry:
            continue
        action = getattr(node, "action", None)
        if action is None or action.success:
            guard.mark_progress()
            break
    guard.navigation_cursor = len(task.node_id_list)
    return guard


@AgentServer.custom_action("net_relogin_to_home")
class NetReloginToHome(CustomAction):
    def run(self, context, argv):
        try:
            guard = _navigation_guard(context, argv.task_detail)
            status = guard.check(context, force=True, retry_kind="title")
            return status is RecoveryStatus.RETURNED_HOME
        except _NetRecoveryFailed as exc:
            print(f"[Network] {exc}")
            return False


@AgentServer.custom_action("net_wait_recover")
class NetWaitRecover(CustomAction):
    def run(self, context, argv):
        if context.tasker.stopping:
            return False
        task = argv.task_detail
        banner = argv.node_name == "NetWaitBanner"
        try:
            guard = _navigation_guard(context, task)
            status = guard.check(context, force=True, full_body=not banner, check_title=True,
                                 retry_kind="banner" if banner else "popup")
        except _NetRecoveryFailed as exc:
            print(f"[Network] {exc}")
            return False
        if status is RecoveryStatus.RECOVERED_IN_PLACE:
            print("[Network] 原地恢复，重新检查上游节点的后继")
            return True
        if status is RecoveryStatus.RETURNED_HOME:
            return self._continue_from_home(context, task)
        return False

    @staticmethod
    def _continue_from_home(context, task):
        # JumpBack 重新识别上游的后继。需要重进的导航从大厅锚点接续，
        # 避免重放上游已经执行的点击。
        destination = _HOME_ROUTES.get(getattr(task, "entry", None))
        if destination is None:
            print("[Network] 已回大厅，交由上游后继重新识别")
            return not context.tasker.stopping
        for node_id in reversed(task.node_id_list):
            if context.tasker.stopping:
                return False
            node = context.tasker.get_node_detail(node_id)
            if not node or not node.completed or node.name in _RECOVERY_NODES:
                continue
            data = context.get_node_data(node.name)
            if isinstance(data, dict):
                successors = [
                    node if isinstance(node, str) else (
                        ("[JumpBack]" if node.get("jump_back") else "")
                        + ("[Anchor]" if node.get("anchor") else "") + node["name"]
                    )
                    for node in data.get("next", [])
                ]
                if "[JumpBack]NetWaitBanner" in successors or "[JumpBack]NetHandlePopup" in successors:
                    if context.tasker.stopping:
                        return False
                    if "HomeFlag" in successors or node.name == "AltarNavFailed":
                        print("[Network] 已回大厅，继续上游的大厅确认")
                        return True
                    if destination in successors or context.override_next(node.name, [destination, *successors]):
                        print(f"[Network] 已回大厅，从 {destination} 接续导航")
                        return True
                    break
        print("[Network] 已回大厅，但未能接续原导航")
        return False
