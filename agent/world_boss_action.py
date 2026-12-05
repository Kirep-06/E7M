import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction
from maa.define import RecognitionDetail

from my_action import (
    KEY_BACK,
    NET_FAILED,
    NET_RECOVERED_HOME,
    NET_RECOVERED_INPLACE,
    _recover_network,
    _parse_param,
    _screencap,
)

_POLL_INTERVAL = 0.18
_USED_COUNT_RE = re.compile(r"已(?:挑战|参战|完成|使用)")
_REMAINING_LABEL_RE = re.compile(r"(?:剩余|可用|可挑战|可参战|可入场)")
_RESULT_NODES = (
    "OCR_WorldBossBattleGradeReward",
    "OCR_WorldBossRewardPopup",
    "OCR_WorldBossReturnConfirm",
    "OCR_WorldBossResult",
)
_CORE_PHASES = (
    ("OCR_WorldBossBattleGradeReward", "result"),
    ("OCR_WorldBossLobby", "lobby"),
    ("OCR_WorldBossSupportTitle", "select_support"),
    ("OCR_WorldBossAutoConfigure", "configure"),
    ("OCR_WorldBossStart", "start"),
    ("OCR_WorldBossRewardPopup", "result"),
    ("OCR_WorldBossReturnConfirm", "result"),
    ("OCR_WorldBossResult", "result"),
    ("OCR_WorldBossSkipConfirm", "skipped"),
    ("OCR_WorldBossSkip", "battle"),
)


class _Frame:
    """在单张截图内复用识别命中、失败结果和点击位置。"""

    def __init__(self, context: Context, image, click_times: dict[str, float]):
        self.context = context
        self.image = image
        self.click_times = click_times
        self.results: dict[str, RecognitionDetail | None] = {}

    def seed(self, detail: RecognitionDetail) -> None:
        self.results[detail.name] = detail
        for child in getattr(detail.best_result, "sub_results", ()):
            if self.context.tasker.stopping:
                return
            self.seed(child)

    def recognize(self, node: str) -> RecognitionDetail | None:
        if node not in self.results:
            self.results[node] = self.context.run_recognition(node, self.image)
        return self.results[node]

    def visible(self, node: str) -> bool:
        result = self.recognize(node)
        return bool(result and result.hit)

    def text(self, node: str) -> str:
        result = self.recognize(node)
        if result and result.hit:
            return str(getattr(result.best_result, "text", "")).strip()
        return ""

    def click(self, node: str, retry_after: float = 0.65, *, click_key: str | None = None) -> bool:
        key = click_key or node
        last_click = self.click_times.get(key)
        if last_click is not None and time.monotonic() - last_click < retry_after:
            return False
        result = self.recognize(node)
        if not (result and result.hit and result.box is not None):
            return False
        if self.context.tasker.stopping:
            return False

        x, y, width, height = result.box
        job = self.context.tasker.controller.post_click(x + width // 2, y + height // 2).wait()
        self.click_times[key] = time.monotonic()
        return bool(job and job.succeeded)


def _parse_remaining_count(frame: _Frame) -> int | None:
    """区分剩余次数与已用次数，未确认的数字不用于发起挑战。"""
    text = frame.text("OCR_WorldBossRemaining")
    match = re.search(r"([0-2])", text)
    if match:
        value = int(match.group(1))
        if _USED_COUNT_RE.search(text):
            return 2 - value
        if _REMAINING_LABEL_RE.search(text):
            return value

    if not frame.visible("OCR_WorldBossChallenge"):
        return None
    ratio_text = frame.text("OCR_WorldBossRemainingRatio")
    match = re.search(r"([0-2])\s*[/／]\s*2", ratio_text)
    if match:
        value = int(match.group(1))
        return 2 - value if _USED_COUNT_RE.search(ratio_text) else value
    return None


@AgentServer.custom_action("world_boss_core")
class WorldBossCore(CustomAction):
    """按游戏内剩余次数挑战世界首领，处理奖励后返回主页。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        if context.tasker.stopping:
            return False
        options = _parse_param(argv.custom_action_param)
        max_battles = options.get("max_battles", 2)
        if type(max_battles) is not int or not 1 <= max_battles <= 2:
            print("[世界首领] 挑战上限必须为 1 或 2")
            return False
        completed, last_frame = self._run_daily(context, argv.reco_detail, max_battles)
        if context.tasker.stopping:
            return False
        if not completed and last_frame is not None:
            return False
        returned = self._back_to_home(context, last_frame)
        return completed and returned

    def _run_daily(
        self, context: Context, entry: RecognitionDetail, max_battles: int
    ) -> tuple[bool, _Frame | None]:
        phase = "init"
        started = 0
        previous_remaining = None
        pending_start = False
        support_chosen = False
        resumed_battle = False
        click_times: dict[str, float] = {}
        last_result_frame = None
        deadline = time.monotonic() + 15.0

        try:
            image = context.tasker.controller.cached_image
        except RuntimeError:
            image = None
        frame = _Frame(context, image, click_times) if image is not None else None
        if frame is not None:
            frame.seed(entry)
        next_poll = time.monotonic()

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False, None
            delay = next_poll - time.monotonic()
            if delay > 0:
                time.sleep(delay)
                continue
            next_poll = time.monotonic() + _POLL_INTERVAL

            if frame is None:
                image = _screencap(context)
                if image is None:
                    continue
                frame = _Frame(context, image, click_times)

            current = frame
            frame = None
            # 已确认首领大厅时只需排除遮挡，无需探测登录页。
            if (
                phase in ("init", "lobby")
                and current.visible("OCR_WorldBossZeroRemaining")
                and not current.visible("OCR_NetSystemErrorPopup")
                and not current.visible("OCR_NetInGameDisconnect")
                and not current.visible("OCR_WorldBossStaminaBlocked")
            ):
                print("[世界首领] 当日挑战次数已用完，结束挑战")
                return True, current

            net_state = _recover_network(context, current.image)
            if net_state == NET_FAILED:
                print("[世界首领] 网络恢复失败，结束流程")
                return False, None
            if net_state == NET_RECOVERED_HOME:
                if started >= max_battles:
                    print("[世界首领] 断线重连后已回到大厅且已完成当日挑战")
                    return True, None
                print("[世界首领] 断线重连已退回大厅，中止本轮以防状态错位")
                return False, None
            if net_state == NET_RECOVERED_INPLACE:
                if pending_start:
                    return False, None
                phase = "init"
                deadline = time.monotonic() + 20.0
                continue

            if current.visible("OCR_WorldBossStaminaBlocked"):
                print("[世界首领] 体力不足或出现购买弹窗，安全结束挑战")
                return True, current

            if phase == "init":
                detected = self._detect_phase(context, current)
                if detected is None:
                    if current.visible("OCR_WorldBossClosed"):
                        print("[世界首领] 当前未开放或处于休息期，结束挑战")
                        return True, current
                    continue
                phase = detected
                if started == 0 and phase in ("battle", "skipped", "result"):
                    resumed_battle = True
                deadline = time.monotonic() + _phase_timeout(phase)

            if pending_start:
                if current.visible("OCR_WorldBossStart"):
                    continue
                if current.visible("OCR_WorldBossClosed") or current.visible("OCR_WorldBossExhausted"):
                    return True, current
                started += 1
                pending_start = False
                phase = "battle"
                deadline = time.monotonic() + 120.0

            if phase in ("battle", "skipped", "battle_result", "result"):
                result = self._find_result(context, current)
                if result:
                    last_result_frame = current
                    if phase != "result":
                        phase = "result"
                        deadline = time.monotonic() + 35.0
                    self._settle_result(current, result)
                    continue

            if phase == "result":
                if (resumed_battle or started >= max_battles) and current.visible("HomeFlag"):
                    return True, current
                if current.visible("OCR_WorldBossZeroRemaining"):
                    return True, current
                if not current.visible("OCR_WorldBossLobby"):
                    if current.visible("OCR_WorldBossClosed"):
                        print("[世界首领] 当前未开放或处于休息期，结束挑战")
                        return True, current
                    continue
                if resumed_battle or started >= max_battles:
                    return True, current
                phase = "lobby"
                deadline = time.monotonic() + 15.0

            lobby_visible = phase == "lobby" and current.visible("OCR_WorldBossLobbyTitle")
            if phase in ("lobby", "open_support") and current.visible("OCR_WorldBossClosed"):
                print("[世界首领] 当前未开放或处于休息期，结束挑战")
                return True, current
            if phase in ("lobby", "open_support") and current.visible("OCR_WorldBossExhausted"):
                print("[世界首领] 当日挑战次数已用完，结束挑战")
                return True, current
            remaining = None
            if lobby_visible:
                # 次数尚未刷新时等待下一帧，避免沿用上一场的次数。
                remaining = _parse_remaining_count(current)
                if remaining == 0:
                    print("[世界首领] 当日挑战次数已用完，结束挑战")
                    return True, current

            if phase in ("lobby", "open_support", "select_support", "configure"):
                if current.visible("OCR_WorldBossSupportTitle"):
                    if phase != "select_support":
                        phase = "select_support"
                        deadline = time.monotonic() + 15.0
                    if current.visible("OCR_WorldBossSupportApply"):
                        choice_at = click_times.get("OCR_WorldBossSupportChoice")
                        if "OCR_WorldBossSupportApply" not in click_times and (
                            choice_at is None or time.monotonic() - choice_at >= 0.35
                        ):
                            current.click("OCR_WorldBossSupportApply")
                    elif not support_chosen and current.click("OCR_WorldBossSupportChoice"):
                        support_chosen = True
                    continue

                if current.visible("OCR_WorldBossAutoConfigure"):
                    if phase != "configure":
                        phase = "configure"
                        deadline = time.monotonic() + 15.0
                    if current.click("OCR_WorldBossAutoConfigure"):
                        phase = "start"
                        deadline = time.monotonic() + 15.0
                    continue

                if current.visible("OCR_WorldBossStart"):
                    phase = "start"
                    deadline = time.monotonic() + 15.0
                elif phase == "open_support":
                    current.click("OCR_WorldBossSupportEntry")
                    continue
                elif lobby_visible and remaining in (1, 2) and (
                    previous_remaining is None or remaining < previous_remaining
                ):
                    if current.click("OCR_WorldBossSupportEntry"):
                        phase = "select_support"
                    elif current.click("OCR_WorldBossChallenge"):
                        phase = "open_support"
                    if phase != "lobby":
                        previous_remaining = remaining
                        support_chosen = False
                        click_times.pop("OCR_WorldBossSupportApply", None)
                        click_times.pop("全部开启", None)
                        click_times.pop("确认战斗级别奖励", None)
                        deadline = time.monotonic() + 15.0
                    continue
                else:
                    continue

            if phase == "start" and not pending_start:
                if current.visible("OCR_WorldBossTeamsReady") and current.click("OCR_WorldBossStart"):
                    pending_start = True
                    deadline = time.monotonic() + 20.0

            if phase in ("battle", "skipped", "battle_result"):
                if current.visible("OCR_WorldBossSkipConfirm"):
                    if current.click("OCR_WorldBossSkipConfirm") and phase != "battle_result":
                        phase = "battle_result"
                        deadline = time.monotonic() + 45.0
                elif phase != "battle_result":
                    if current.click("OCR_WorldBossSkip", retry_after=1.5) and phase == "battle":
                        phase = "skipped"
                        deadline = time.monotonic() + 35.0

        print(f"[世界首领] 等待{_PHASE_LABELS[phase]}超时")
        return False, last_result_frame if phase == "result" else None

    @staticmethod
    def _detect_phase(context: Context, frame: _Frame) -> str | None:
        for node, phase in _CORE_PHASES:
            if context.tasker.stopping:
                return None
            result = frame.results.get(node)
            if result and result.hit:
                return phase
        for node, phase in _CORE_PHASES:
            if context.tasker.stopping:
                return None
            if frame.visible(node):
                return phase
        return None

    @staticmethod
    def _find_result(context: Context, frame: _Frame) -> str | None:
        for node in _RESULT_NODES:
            if context.tasker.stopping:
                return None
            if frame.visible(node):
                return node
        return None

    @staticmethod
    def _settle_result(frame: _Frame, result: str) -> None:
        if result == "OCR_WorldBossBattleGradeReward":
            button = "OCR_WorldBossBattleGradeAction"
            label = frame.text(button)
            if label == "全部开启":
                frame.click(button, retry_after=float("inf"), click_key=label)
            elif label == "确认":
                frame.click(button, retry_after=2.5, click_key="确认战斗级别奖励")
        elif result == "OCR_WorldBossRewardPopup":
            frame.click("OCR_WorldBossRewardClose")
        elif result == "OCR_WorldBossReturnConfirm":
            frame.click(result)
        else:
            frame.click("OCR_WorldBossResultReturn", retry_after=2.5)

    @staticmethod
    def _returnable_scene(context: Context, frame: _Frame) -> str | None:
        for node in (
            "OCR_WorldBossLobbyTitle",
            "OCR_WorldBossBattlefieldHeader",
            "OCR_GuildHeader",
            "OCR_WorldBossSupportTitle",
            "OCR_WorldBossAutoConfigure",
            "OCR_WorldBossStart",
            *_RESULT_NODES,
        ):
            if context.tasker.stopping:
                return None
            if frame.visible(node):
                return node
        return None

    def _back_to_home(self, context: Context, last_frame: _Frame | None) -> bool:
        deadline = time.monotonic() + 30.0
        next_poll = time.monotonic()
        earliest_back = next_poll
        retry_back = next_poll
        last_scene = None
        click_times: dict[str, float] = {}

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            delay = next_poll - time.monotonic()
            if delay > 0:
                time.sleep(delay)
                continue
            next_poll = time.monotonic() + _POLL_INTERVAL
            if last_frame is not None:
                frame = last_frame
                last_frame = None
            else:
                image = _screencap(context)
                if image is None:
                    continue
                net_state = _recover_network(context, image)
                if net_state == NET_FAILED:
                    return False
                if net_state == NET_RECOVERED_HOME:
                    return True
                if net_state == NET_RECOVERED_INPLACE:
                    last_scene = None
                    continue
                frame = _Frame(context, image, click_times)

            if frame.visible("OCR_WorldBossExitGamePopup"):
                if frame.click("OCR_WorldBossExitGameCancel"):
                    earliest_back = time.monotonic() + 2.0
                continue

            blocked = frame.visible("OCR_WorldBossStaminaBlocked")
            if not blocked and frame.visible("HomeFlag"):
                return True

            now = time.monotonic()
            if now < earliest_back:
                continue
            scene = "OCR_WorldBossStaminaBlocked" if blocked else self._returnable_scene(
                context, frame
            )
            if context.tasker.stopping:
                return False
            if scene is None or (now < retry_back and scene == last_scene):
                continue

            if blocked and frame.click("OCR_WorldBossPurchaseCancel", retry_after=2.2):
                retry_back = time.monotonic() + 2.2
            else:
                controller = context.tasker.controller
                if scene in ("OCR_WorldBossLobbyTitle", "OCR_GuildHeader"):
                    controller.post_click(55, 50).wait()
                else:
                    controller.post_click_key(KEY_BACK).wait()
                retry_back = time.monotonic() + 2.5
            last_scene = scene
            earliest_back = time.monotonic() + 0.45

        print("[世界首领] 返回后未检测到主页")
        return False


def _phase_timeout(phase: str) -> float:
    if phase == "battle":
        return 120.0
    if phase == "skipped":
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
