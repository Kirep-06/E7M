from dataclasses import dataclass
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from agent_common import _check_visible, _checked_click, _find_and_click, _parse_param, _screencap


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


def _observe_network_popup(image, recognize, *, full_body, frame=None):
    for kind, button, body in (
        ("system", "OCR_NetSystemConfirmBtn", "OCR_NetSystemErrorPopup"),
        ("ingame", "OCR_NetPopupActionBtn", "OCR_NetInGameDisconnect"),
    ):
        result = recognize(button)
        box = result.box if result and result.hit else None
        if box is not None or full_body:
            detail = recognize(body)
            if detail and detail.hit:
                return _PopupEvidence(image, kind, box, frame)
    return None


def _try_dismiss_network_popup(context, image, *, full_body=True, evidence=None):
    if image is None or context.tasker.stopping:
        return None
    if evidence is None or evidence.image is not image:
        evidence = _observe_network_popup(
            image, lambda node: context.run_recognition(node, image), full_body=full_body,
        )
    if evidence is None:
        return None
    if evidence.box is None:
        return evidence.kind + "_no_btn"
    x, y, w, h = evidence.box
    _checked_click(context, x + w // 2, y + h // 2)
    return evidence.kind


def _relogin_to_home(context: Context, max_retries: int = 3) -> bool:
    """
    从标题页/公告/协议状态自动重连回大厅 HomeFlag（不触发冷启动 LaunchGame）。
    """
    for attempt in range(1, max_retries + 1):
        if context.tasker.stopping:
            return False
        print(f"[Network] 开始自动重连登录回大厅（第 {attempt}/{max_retries} 次）...")
        deadline = time.monotonic() + 75.0
        last_tap = float("-inf")
        popup_hits = 0
        home_frames = 0

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False

            img = _screencap(context)
            if img is None:
                home_frames = 0
                time.sleep(0.5)
                continue

            # 1. 优先处理登录途中再次弹出的断线弹窗
            popup = _try_dismiss_network_popup(context, img)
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


def _recover_network(
    context: Context,
    image=None,
    *,
    expected_node: str | None = None,
    max_retries: int = 3,
    full_body=True,
    check_title=True,
    evidence=None,
) -> str:
    """
    统一网络断线检测与恢复入口（复用调用方已截取的帧，无异常时快速返回 NET_OK）。
    """
    if context.tasker.stopping:
        return NET_FAILED

    img = _screencap(context) if image is None else image
    if img is None:
        return NET_OK

    popup = _try_dismiss_network_popup(context, img, full_body=full_body, evidence=evidence)
    if popup is None:
        if check_title and _is_login_or_title_state(context, img):
            print("[Network] 检测到已退回标题/登录页，开始自动重连...")
            return (
                NET_RECOVERED_HOME
                if _relogin_to_home(context, max_retries=max_retries)
                else NET_FAILED
            )
        return NET_OK

    # 检测到断线弹窗正文但首帧未点到按钮 → 短重试最多 3 帧
    if popup in ("system_no_btn", "ingame_no_btn"):
        clicked = False
        for _ in range(3):
            if context.tasker.stopping:
                return NET_FAILED
            time.sleep(0.35)
            retry_img = _screencap(context)
            if retry_img is None:
                continue
            res = _try_dismiss_network_popup(context, retry_img)
            if res in ("system", "ingame"):
                clicked = True
                break
            if res is None:
                clicked = True
                break
        if not clicked:
            print("[Network] 检测到断线弹窗但未能定位关闭按钮")
            return NET_FAILED

    # 关闭弹窗后有界复检：区分原地重连成功 vs 退回标题页
    time.sleep(0.9)
    clean_frames = 0
    extra_popups = 0
    post_deadline = time.monotonic() + 4.5
    while time.monotonic() < post_deadline:
        if context.tasker.stopping:
            return NET_FAILED
        chk_img = _screencap(context)
        if chk_img is None:
            time.sleep(0.35)
            continue

        again = _try_dismiss_network_popup(context, chk_img)
        if again in ("system", "ingame"):
            clean_frames = 0
            extra_popups += 1
            if extra_popups >= 4:
                print("[Network] 关闭断线弹窗后持续反复弹窗，中止恢复")
                return NET_FAILED
            time.sleep(1.0)
            continue
        if again in ("system_no_btn", "ingame_no_btn"):
            clean_frames = 0
            time.sleep(0.35)
            continue

        if _is_login_or_title_state(context, chk_img):
            print("[Network] 断线弹窗关闭后退回标题/登录页，开始自动重连...")
            return (
                NET_RECOVERED_HOME
                if _relogin_to_home(context, max_retries=max_retries)
                else NET_FAILED
            )

        if expected_node and expected_node != "HomeFlag" and _check_visible(context, expected_node, chk_img):
            print("[Network] 断线弹窗已关闭，原页面已恢复")
            return NET_RECOVERED_INPLACE

        if _check_visible(context, "HomeFlag", chk_img):
            if expected_node == "HomeFlag":
                print("[Network] 断线弹窗已关闭，大厅已恢复")
                return NET_RECOVERED_INPLACE
            print("[Network] 断线弹窗关闭后已回到大厅")
            return NET_RECOVERED_HOME

        clean_frames += 1
        if expected_node is None and clean_frames >= 3:
            print("[Network] 断线弹窗已关闭，继续当前流程")
            return NET_RECOVERED_INPLACE
        time.sleep(0.35)

    print("[Network] 断线弹窗关闭后未能验证页面，停止恢复")
    return NET_FAILED


class _NetGuard:
    """按时间节流且防重入的轻量网络守卫，仅在业务元素未命中时复用同帧检查。"""

    def __init__(self, min_interval: float = 2.5):
        self.min_interval = min_interval
        self._last_check = float("-inf")
        self._last_body = time.monotonic()
        self._last_title = float("-inf")
        self._miss_since = None
        self._in_recovery = False
        self._recoveries = 0

    def mark_progress(self):
        self._miss_since = None

    def body_due(self):
        return time.monotonic() - self._last_body >= 10.0

    def body_checked(self):
        self._last_body = time.monotonic()

    def check(
        self,
        context: Context,
        image=None,
        *,
        expected_node: str | None = None,
        force: bool = False,
        evidence=None,
        max_retries: int = 3,
    ) -> str:
        if context.tasker.stopping:
            return NET_FAILED
        if self._in_recovery:
            return NET_OK
        now = time.monotonic()
        if self._miss_since is None:
            self._miss_since = now
        if evidence is None and not force and (now - self._last_check) < self.min_interval:
            return NET_OK
        if self._recoveries >= max_retries:
            return NET_FAILED
        full_body = force or self.body_due()
        check_title = force or (now - self._miss_since >= 4 and now - self._last_title >= 5)
        self._in_recovery = True
        try:
            if image is None:
                image = _screencap(context)
                if image is None:
                    return NET_OK
            status = _recover_network(
                context,
                image,
                full_body=full_body, check_title=check_title, evidence=evidence,
                expected_node=expected_node,
                max_retries=max_retries,
            )
            if full_body:
                self.body_checked()
            if check_title:
                self._last_title = time.monotonic()
            if status in (NET_RECOVERED_INPLACE, NET_RECOVERED_HOME):
                self._miss_since = None
                self._recoveries += 1
            return status
        finally:
            self._last_check = time.monotonic()
            self._in_recovery = False

    def check_or_raise(
        self,
        context: Context,
        image=None,
        *,
        expected_node: str | None = None,
        force: bool = False,
        evidence=None,
        max_retries: int = 3,
    ) -> bool:
        """
        返回 True 表示发生了原地恢复（调用方应重截继续）；
        若重连回大厅则抛出 _NeedReenterHome，恢复失败则抛出 _NetRecoveryFailed。
        """
        status = self.check(
            context,
            image,
            expected_node=expected_node,
            force=force, evidence=evidence,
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
    "OCR_NetPopupActionBtn": (520, 560, 880, 360),
    "OCR_NetInGameDisconnect": (420, 220, 1080, 560),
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
        if body_box is None:
            return None
        return CustomRecognition.AnalyzeResult(box=btn_box, detail={"button": button, "body": body})


@AgentServer.custom_action("net_relogin_to_home")
class NetReloginToHome(CustomAction):
    """供纯 Pipeline 导航节点在被踢回标题页时调用的重连动作。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        max_retries = max(1, int(param.get("max_retries", 3)))
        return _relogin_to_home(context, max_retries=max_retries)
