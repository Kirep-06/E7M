import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from my_action import (
    KEY_BACK,
    NET_FAILED,
    NET_RECOVERED_HOME,
    NET_RECOVERED_INPLACE,
    _check_visible,
    _ocr_text,
    _recover_network,
    _screencap,
)

_USED_COUNT_RE = re.compile(r"已(?:挑战|参战|完成|使用)")
_REMAINING_LABEL_RE = re.compile(r"(?:剩余|可用|可挑战|可参战|可入场)")


def _safe_click(context: Context, node_name: str, image) -> bool:
    """识别并点击匹配区域中心，检查点击作业结果。"""
    result = context.run_recognition(node_name, image)
    if not (result and result.hit and result.box is not None):
        return False
    box = result.box
    cx = box[0] + box[2] // 2
    cy = box[1] + box[3] // 2
    job = context.tasker.controller.post_click(cx, cy).wait()
    if job is None:
        return False
    return bool(getattr(job, "succeeded", True))


def _parse_remaining_count(context: Context, image) -> int | None:
    """解析世界首领当日剩余挑战次数，区分剩余次数与已用次数。"""
    text = _ocr_text(context, "OCR_WorldBossRemaining", image)
    if text:
        match = re.search(r"([0-2])", text)
        if match:
            value = int(match.group(1))
            if _USED_COUNT_RE.search(text):
                return max(0, 2 - value)
            if _REMAINING_LABEL_RE.search(text):
                return value

    ratio_text = _ocr_text(context, "OCR_WorldBossRemainingRatio", image)
    if ratio_text:
        match = re.search(r"([0-2])\s*[/／]\s*2", ratio_text)
        if match:
            value = int(match.group(1))
            if _USED_COUNT_RE.search(ratio_text):
                return max(0, 2 - value)
            if _REMAINING_LABEL_RE.search(ratio_text):
                return value
            if _check_visible(context, "OCR_WorldBossChallenge", image):
                return value
    return None


@AgentServer.custom_action("world_boss_core")
class WorldBossCore(CustomAction):
    """按游戏内剩余次数挑战世界首领，处理奖励后返回主页。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        completed = self._run_daily(context)
        if context.tasker.stopping:
            return False
        returned = self._back_to_home(context)
        return completed and returned

    def _run_daily(self, context: Context) -> bool:
        phase = "init"
        started = 0
        previous_remaining = None
        pending_start = False
        support_chosen = False
        last_action_at = 0.0
        deadline = time.monotonic() + 15.0

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False

            image = _screencap(context)
            if image is None:
                time.sleep(0.4)
                continue

            net_state = _recover_network(context, image)
            if net_state == NET_FAILED:
                print("[世界首领] 网络恢复失败，结束流程")
                return False
            if net_state == NET_RECOVERED_HOME:
                if started >= 2:
                    print("[世界首领] 断线重连后已回到大厅且已完成当日挑战")
                    return True
                print("[世界首领] 断线重连已退回大厅，中止本轮以防状态错位")
                return False
            if net_state == NET_RECOVERED_INPLACE:
                phase = "init"
                pending_start = False
                deadline = time.monotonic() + 20.0
                time.sleep(0.5)
                continue

            if _check_visible(context, "OCR_WorldBossStaminaBlocked", image):
                print("[世界首领] 体力不足或出现购买弹窗，安全结束挑战")
                return True
            if _check_visible(context, "OCR_WorldBossClosed", image):
                print("[世界首领] 当前未开放或处于休息期，结束挑战")
                return True

            if phase == "init":
                detected = self._detect_phase(context, image)
                if detected is None:
                    time.sleep(0.4)
                    continue
                phase = detected
                deadline = time.monotonic() + _phase_timeout(phase)

            reward_visible = _check_visible(context, "OCR_WorldBossRewardPopup", image)
            return_confirm_visible = _check_visible(
                context, "OCR_WorldBossReturnConfirm", image
            )
            result_visible = _check_visible(context, "OCR_WorldBossResult", image)
            skip_confirm_visible = _check_visible(
                context, "OCR_WorldBossSkipConfirm", image
            )
            skip_visible = _check_visible(context, "OCR_WorldBossSkip", image)

            if pending_start and (
                skip_visible
                or skip_confirm_visible
                or result_visible
                or reward_visible
                or return_confirm_visible
                or not _check_visible(context, "OCR_WorldBossStart", image)
            ):
                started += 1
                pending_start = False
                if phase == "start":
                    phase = "battle"
                    deadline = time.monotonic() + 120.0

            if reward_visible or return_confirm_visible or result_visible:
                if phase != "result":
                    phase = "result"
                    deadline = time.monotonic() + 35.0

            now = time.monotonic()

            if phase == "result":
                if now - last_action_at >= 0.8 and self._settle_result(
                    context, image, result_visible, reward_visible, return_confirm_visible
                ):
                    last_action_at = time.monotonic()
                    time.sleep(0.4)
                    continue
                if result_visible or reward_visible or return_confirm_visible:
                    time.sleep(0.4)
                    continue
                if started >= 2 and _check_visible(context, "HomeFlag", image):
                    return True
                if _check_visible(context, "OCR_WorldBossLobby", image):
                    if started >= 2:
                        return True
                    phase = "lobby"
                    deadline = time.monotonic() + 15.0
                    continue
                time.sleep(0.4)
                continue

            if phase == "lobby":
                if _check_visible(context, "OCR_WorldBossSupportTitle", image):
                    phase = "select_support"
                    deadline = time.monotonic() + 15.0
                    continue
                if _check_visible(context, "OCR_WorldBossAutoConfigure", image):
                    phase = "configure"
                    deadline = time.monotonic() + 15.0
                    continue
                if _check_visible(context, "OCR_WorldBossStart", image):
                    phase = "start"
                    deadline = time.monotonic() + 15.0
                    continue
                if _check_visible(context, "OCR_WorldBossLobby", image):
                    remaining = _parse_remaining_count(context, image)
                    if remaining == 0 or _check_visible(
                        context, "OCR_WorldBossExhausted", image
                    ):
                        print("[世界首领] 当日挑战次数已用完，结束挑战")
                        return True
                    # 结算后等待次数刷新，避免用上一场的次数再次挑战。
                    if (
                        remaining in (1, 2)
                        and (previous_remaining is None or remaining < previous_remaining)
                        and now - last_action_at >= 0.8
                    ):
                        support_chosen = False
                        if _safe_click(context, "OCR_WorldBossSupportEntry", image):
                            previous_remaining = remaining
                            phase = "select_support"
                            last_action_at = time.monotonic()
                            deadline = time.monotonic() + 15.0
                            time.sleep(0.4)
                            continue
                        if _safe_click(context, "OCR_WorldBossChallenge", image):
                            previous_remaining = remaining
                            phase = "open_support"
                            last_action_at = time.monotonic()
                            deadline = time.monotonic() + 15.0
                            time.sleep(0.4)
                            continue
                time.sleep(0.4)
                continue

            if phase == "open_support":
                if _check_visible(context, "OCR_WorldBossSupportTitle", image):
                    phase = "select_support"
                    deadline = time.monotonic() + 15.0
                    continue
                if _check_visible(context, "OCR_WorldBossAutoConfigure", image):
                    phase = "configure"
                    deadline = time.monotonic() + 15.0
                    continue
                if now - last_action_at >= 0.8 and (
                    _safe_click(context, "OCR_WorldBossSupportEntry", image)
                    or _safe_click(context, "OCR_WorldBossSupportChoice", image)
                ):
                    last_action_at = time.monotonic()
                    time.sleep(0.4)
                    continue
                time.sleep(0.4)
                continue

            if phase == "select_support":
                if _check_visible(context, "OCR_WorldBossAutoConfigure", image) and not _check_visible(
                    context, "OCR_WorldBossSupportTitle", image
                ):
                    phase = "configure"
                    deadline = time.monotonic() + 15.0
                    continue
                if now - last_action_at >= 0.8:
                    if not support_chosen and _safe_click(
                        context, "OCR_WorldBossSupportChoice", image
                    ):
                        support_chosen = True
                        last_action_at = time.monotonic()
                        time.sleep(0.4)
                        continue
                    if _safe_click(context, "OCR_WorldBossSupportApply", image):
                        last_action_at = time.monotonic()
                        time.sleep(0.4)
                        continue
                    if support_chosen and _safe_click(
                        context, "OCR_WorldBossSupportChoice", image
                    ):
                        last_action_at = time.monotonic()
                        time.sleep(0.4)
                        continue
                time.sleep(0.4)
                continue

            if phase == "configure":
                if _check_visible(context, "OCR_WorldBossSupportTitle", image):
                    if now - last_action_at >= 0.8 and _safe_click(
                        context, "OCR_WorldBossSupportApply", image
                    ):
                        last_action_at = time.monotonic()
                        time.sleep(0.4)
                        continue
                elif _check_visible(context, "OCR_WorldBossAutoConfigure", image):
                    if now - last_action_at >= 0.8 and _safe_click(
                        context, "OCR_WorldBossAutoConfigure", image
                    ):
                        phase = "start"
                        last_action_at = time.monotonic()
                        deadline = time.monotonic() + 15.0
                        time.sleep(0.4)
                        continue
                elif _check_visible(context, "OCR_WorldBossStart", image):
                    phase = "start"
                    deadline = time.monotonic() + 15.0
                    continue
                time.sleep(0.4)
                continue

            if phase == "start":
                if now - last_action_at >= 1.2 and _safe_click(
                    context, "OCR_WorldBossStart", image
                ):
                    pending_start = True
                    last_action_at = time.monotonic()
                    deadline = time.monotonic() + 20.0
                    time.sleep(0.4)
                    continue
                time.sleep(0.4)
                continue

            if phase == "battle":
                if skip_confirm_visible:
                    phase = "skipped"
                    deadline = time.monotonic() + 30.0
                    continue
                if skip_visible and now - last_action_at >= 0.8:
                    if _safe_click(context, "OCR_WorldBossSkip", image):
                        phase = "skipped"
                        last_action_at = time.monotonic()
                        deadline = time.monotonic() + 35.0
                        time.sleep(0.4)
                        continue
                time.sleep(0.4)
                continue

            if phase == "skipped":
                if skip_confirm_visible and now - last_action_at >= 0.8:
                    if _safe_click(context, "OCR_WorldBossSkipConfirm", image):
                        phase = "battle_result"
                        last_action_at = time.monotonic()
                        deadline = time.monotonic() + 45.0
                        time.sleep(0.4)
                        continue
                elif skip_visible and now - last_action_at >= 1.5:
                    if _safe_click(context, "OCR_WorldBossSkip", image):
                        last_action_at = time.monotonic()
                        time.sleep(0.4)
                        continue
                time.sleep(0.4)
                continue

            time.sleep(0.4)

        print(f"[世界首领] 等待{_PHASE_LABELS.get(phase, phase)}超时")
        return False

    @staticmethod
    def _detect_phase(context: Context, image) -> str | None:
        if (
            _check_visible(context, "OCR_WorldBossRewardPopup", image)
            or _check_visible(context, "OCR_WorldBossReturnConfirm", image)
            or _check_visible(context, "OCR_WorldBossResult", image)
        ):
            return "result"
        if _check_visible(context, "OCR_WorldBossSkipConfirm", image):
            return "skipped"
        if _check_visible(context, "OCR_WorldBossSkip", image):
            return "battle"
        if _check_visible(context, "OCR_WorldBossSupportTitle", image):
            return "select_support"
        if _check_visible(context, "OCR_WorldBossAutoConfigure", image):
            return "configure"
        if _check_visible(context, "OCR_WorldBossStart", image):
            return "start"
        if _check_visible(context, "OCR_WorldBossLobby", image):
            return "lobby"
        return None

    @staticmethod
    def _settle_result(
        context: Context,
        image,
        result_visible: bool,
        reward_visible: bool,
        return_confirm_visible: bool,
    ) -> bool:
        if reward_visible:
            return _safe_click(context, "OCR_WorldBossRewardClose", image)
        if return_confirm_visible:
            return _safe_click(context, "OCR_WorldBossReturnConfirm", image)
        if result_visible:
            return _safe_click(context, "OCR_WorldBossClaim", image) or _safe_click(
                context, "OCR_WorldBossResultReturn", image
            )
        return False

    @staticmethod
    def _is_returnable_scene(context: Context, image) -> bool:
        return (
            _check_visible(context, "OCR_WorldBossLobby", image)
            or _check_visible(context, "OCR_WorldBossSupportTitle", image)
            or _check_visible(context, "OCR_WorldBossAutoConfigure", image)
            or _check_visible(context, "OCR_WorldBossStart", image)
            or _check_visible(context, "OCR_WorldBossResult", image)
            or _check_visible(context, "OCR_WorldBossRewardPopup", image)
            or _check_visible(context, "OCR_WorldBossReturnConfirm", image)
            or _check_visible(context, "OCR_WorldBossBattlefieldHeader", image)
            or _check_visible(context, "OCR_GuildHeader", image)
        )

    def _back_to_home(self, context: Context) -> bool:
        deadline = time.monotonic() + 30.0
        next_back = time.monotonic()
        home_hits = 0
        non_home_frames = 0
        purchase_cancel_clicked = False

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False

            image = _screencap(context)
            if image is None:
                time.sleep(0.4)
                continue

            net_state = _recover_network(context, image)
            if net_state == NET_FAILED:
                return False
            if net_state == NET_RECOVERED_HOME:
                return True
            if net_state == NET_RECOVERED_INPLACE:
                home_hits = 0
                non_home_frames = 0
                time.sleep(0.5)
                continue

            if _check_visible(context, "OCR_WorldBossExitGamePopup", image):
                home_hits = 0
                non_home_frames = 0
                if _safe_click(context, "OCR_WorldBossExitGameCancel", image):
                    next_back = time.monotonic() + 2.0
                time.sleep(0.5)
                continue

            blocked = _check_visible(context, "OCR_WorldBossStaminaBlocked", image)
            if not blocked and _check_visible(context, "HomeFlag", image):
                home_hits += 1
                non_home_frames = 0
                if home_hits >= 2:
                    return True
                time.sleep(0.4)
                continue

            home_hits = 0
            non_home_frames += 1
            if not blocked:
                purchase_cancel_clicked = False

            if time.monotonic() >= next_back:
                if blocked and not purchase_cancel_clicked:
                    purchase_cancel_clicked = _safe_click(
                        context, "OCR_WorldBossPurchaseCancel", image
                    )
                    if purchase_cancel_clicked:
                        next_back = time.monotonic() + 2.2
                        time.sleep(0.4)
                        continue
                if blocked or self._is_returnable_scene(context, image) or non_home_frames >= 3:
                    context.tasker.controller.post_click_key(KEY_BACK).wait()
                    non_home_frames = 0
                    next_back = time.monotonic() + 2.5

            time.sleep(0.4)

        print("[世界首领] 返回后未检测到主页")
        return False


def _phase_timeout(phase: str) -> float:
    if phase == "battle":
        return 120.0
    if phase in ("skipped", "battle_result"):
        return 45.0
    if phase == "result":
        return 35.0
    return 15.0


_PHASE_LABELS = {
    "init": "世界首领界面",
    "lobby": "世界首领页面及剩余次数",
    "open_support": "支援入口",
    "select_support": "支援团员",
    "configure": "自动配置",
    "start": "开始战斗按钮",
    "battle": "跳过按钮或战斗结果",
    "skipped": "跳过确认或战斗结果",
    "battle_result": "战斗结果",
    "result": "奖励结算",
}
