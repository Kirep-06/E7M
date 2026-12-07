import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction
from maa.define import RecognitionDetail

from battle_common import BattleError, recover_battle_network
from network_recovery import _NetGuard, _NetRecoveryFailed
from agent_common import KEY_BACK, _ControllerActionFailed, _parse_param, safe_return_home
from weak_net import ActionOutcome, FrameSession, OperationStatus, PendingOperation, RecoveryGate, RecoveryStatus

_POLL_INTERVAL = 0.18
_SETUP_CLICK_LIMIT = 3
_SETUP_COOLDOWN = 1.0
_SUPPORT_CHOICE = "OCR_WorldBossSupportChoice"
_SUPPORT_APPLY = "OCR_WorldBossSupportApply"
_AUTO_CONFIGURE = "OCR_WorldBossAutoConfigure"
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
    ("OCR_WorldBossSupportTitle", "select_support"),
    ("OCR_WorldBossAutoConfigure", "configure"),
    ("OCR_WorldBossStart", "start"),
    ("OCR_WorldBossLobby", "lobby"),
    ("OCR_WorldBossRewardPopup", "result"),
    ("OCR_WorldBossReturnConfirm", "result"),
    ("OCR_WorldBossResult", "result"),
    ("OCR_WorldBossSkipConfirm", "skipped"),
    ("OCR_WorldBossSkip", "battle"),
)
_PHASE_NODES = {
    "init": ("OCR_WorldBossBattleGradeReward", "OCR_WorldBossSupportTitle", "OCR_WorldBossAutoConfigure",
             "OCR_WorldBossStart", "OCR_WorldBossLobbyTitle", "OCR_WorldBossSkip", "OCR_WorldBossResult",
             "OCR_WorldBossSkipConfirm", "OCR_WorldBossRewardPopup", "OCR_WorldBossReturnConfirm"),
    "lobby": ("OCR_WorldBossLobbyTitle",),
    "open_support": ("OCR_WorldBossSupportTitle", "OCR_WorldBossAutoConfigure",
                     "OCR_WorldBossStart", "OCR_WorldBossLobbyTitle"),
    "select_support": ("OCR_WorldBossSupportTitle", "OCR_WorldBossAutoConfigure", "OCR_WorldBossStart"),
    "configure": ("OCR_WorldBossAutoConfigure", "OCR_WorldBossStart"),
    "start": ("OCR_WorldBossStart",),
    "battle": ("OCR_WorldBossSkip", "OCR_WorldBossBattleGradeReward", "OCR_WorldBossResult",
               "OCR_WorldBossSkipConfirm", "OCR_WorldBossRewardPopup", "OCR_WorldBossReturnConfirm",
               "OCR_AccountRankUp"),
    "skipped": ("OCR_WorldBossBattleGradeReward", "OCR_WorldBossResult", "OCR_WorldBossSkip",
                "OCR_WorldBossSkipConfirm", "OCR_WorldBossRewardPopup", "OCR_WorldBossReturnConfirm",
                "OCR_AccountRankUp"),
    "battle_result": ("OCR_WorldBossBattleGradeReward", "OCR_WorldBossResult",
                      "OCR_WorldBossRewardPopup", "OCR_WorldBossReturnConfirm", "OCR_AccountRankUp"),
    "result": ("OCR_WorldBossBattleGradeReward", "OCR_WorldBossResult", "OCR_WorldBossLobbyTitle",
               "HomeFlag", "OCR_WorldBossRewardPopup", "OCR_WorldBossReturnConfirm", "OCR_AccountRankUp"),
}


class _Frame:
    """在单张截图内复用识别命中、失败结果和点击位置。"""

    def __init__(self, screen: FrameSession, frame, click_times: dict[str, float]):
        self.screen = screen
        self.frame = frame
        self.captured_at = frame.captured_at
        self.click_times = click_times
        self.results: dict[str, RecognitionDetail | None] = {}

    def recognize(self, node: str) -> RecognitionDetail | None:
        if not self.screen.is_current(self.frame) or self.screen.context.tasker.stopping:
            return None
        if node not in self.results:
            self.results[node] = self.screen.recognize(self.frame, node)
        return self.results[node]

    def recover(self, gate, matched, expected_node=None):
        def probe():
            status = RecoveryStatus.FAILED
            try:
                status = recover_battle_network(self.screen.context, self.frame.image, self.screen.net,
                                              blocked=self.frame.blocked, expected_node=expected_node)
                return status
            finally:
                if status != RecoveryStatus.OK:
                    self.screen.invalidate()

        if self.frame.blocked:
            return probe()
        return gate.check(self.screen.context, matched, probe)

    def visible(self, node: str) -> bool:
        result = self.recognize(node)
        return bool(result and result.hit)

    def text(self, node: str) -> str:
        result = self.recognize(node)
        if result and result.hit:
            return str(getattr(result.best_result, "text", "")).strip()
        return ""

    def click(self, node: str, retry_after: float = 0.65, *, click_key: str | None = None, allowed=None) -> bool:
        key = click_key or node
        last_click = self.click_times.get(key)
        if last_click is not None and self.captured_at - last_click < retry_after:
            return False
        result = self.recognize(node)
        if not (result and result.hit and result.box is not None):
            return False
        def reverify(fresh):
            check = _Frame(self.screen, fresh, self.click_times)
            if allowed is None or allowed(check):
                match = check.recognize(node)
                if match and match.hit:
                    return match.box

        outcome = self.screen.dispatch_box(self.frame, result.box, reverify=reverify)
        if outcome is ActionOutcome.DEFERRED:
            return False
        self.click_times[key] = self.screen.clock()
        if outcome is ActionOutcome.UNCERTAIN:
            raise _ControllerActionFailed("世界首领点击结果不明")
        return True


def _parse_remaining_count(frame: _Frame) -> int | None:
    """区分剩余次数与已用次数，未确认的数字不用于发起挑战。"""
    ratio_text = frame.text("OCR_WorldBossRemainingRatio")
    match = re.fullmatch(r"(?:(?:剩余|可用|可挑战|可参战|可入场|已挑战|已参战|已完成|已使用)\s*[:：]?\s*)?([0-2])\s*[/／]\s*2", ratio_text)
    if match:
        value = int(match[1])
        return 2 - value if _USED_COUNT_RE.search(ratio_text) else value
    if frame.visible("OCR_WorldBossZeroRemaining"):
        return 0

    text = frame.text("OCR_WorldBossRemaining")
    match = re.search(r"([0-2])", text)
    if match:
        value = int(match.group(1))
        if _USED_COUNT_RE.search(text):
            return 2 - value
        if _REMAINING_LABEL_RE.search(text):
            return value

    return None


@AgentServer.custom_action("world_boss_core")
class WorldBossCore(CustomAction):
    """按游戏内剩余次数挑战世界首领，处理奖励后返回主页。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        if context.tasker.stopping:
            return False
        succeeded = controller_failed = False
        try:
            options = _parse_param(argv.custom_action_param)
            max_battles = options.get("max_battles", 2)
            if type(max_battles) is not int or not 1 <= max_battles <= 2:
                print("[世界首领] 挑战上限必须为 1 或 2")
                return False
            net = _NetGuard()
            succeeded = (self._run_daily(context, max_battles, net=net)
                         and self._back_to_home(context, net=net) and not context.tasker.stopping)
            return succeeded
        except (RuntimeError, _NetRecoveryFailed) as error:
            controller_failed = isinstance(error, (_ControllerActionFailed, _NetRecoveryFailed, BattleError))
            print(f"[世界首领] {error}")
            return False
        finally:
            if not succeeded and not controller_failed and not context.tasker.stopping:
                safe_return_home(context, blocked_nodes=("NetWaitBanner",))

    def _run_daily(self, context: Context, max_battles: int, *, net=None) -> bool:
        phase = "init"
        started = 0
        previous_remaining = None
        pending_start = None
        count_before_start = None
        count_unverified = False
        recheck_count = False
        resumed_battle = False
        click_times: dict[str, float] = {}
        setup_clicks: dict[str, int] = {}
        deadline = time.monotonic() + 15.0
        screen = FrameSession(context, _ControllerActionFailed, net=net)
        gate = RecoveryGate(clock=time.monotonic, miss_seconds=1.2, net=screen.net)
        next_poll = time.monotonic()

        def setup_due(current: _Frame, node: str) -> bool:
            return (setup_clicks.get(node, 0) < _SETUP_CLICK_LIMIT
                    and current.captured_at - click_times.get(node, float("-inf")) >= _SETUP_COOLDOWN)

        def click_setup(current: _Frame, node: str) -> bool:
            if not setup_due(current, node) or not current.click(node):
                return False
            setup_clicks[node] = setup_clicks.get(node, 0) + 1
            return True

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                if pending_start is not None:
                    print(pending_start.log())
                return False
            delay = next_poll - time.monotonic()
            if delay > 0:
                time.sleep(delay)
                continue
            next_poll = time.monotonic() + _POLL_INTERVAL

            frame = screen.capture()
            if frame.image is None:
                continue
            current = _Frame(screen, frame, click_times)
            # 等待开战结果期间只核对局内状态和挑战次数，避免重试弹窗重放开战请求。
            net_state = RecoveryStatus.OK
            if frame.blocked:
                net_state = current.recover(gate, False, _PHASE_NODES[phase][0])
            elif pending_start is None:
                matched = any(current.visible(node) for node in _PHASE_NODES[phase])
                if not matched and phase == "start" and _AUTO_CONFIGURE in setup_clicks and setup_due(current, _AUTO_CONFIGURE):
                    matched = current.visible(_AUTO_CONFIGURE)
                net_state = current.recover(gate, matched, _PHASE_NODES[phase][0])
            if net_state in (RecoveryStatus.FAILED, RecoveryStatus.RETURNED_HOME, RecoveryStatus.STOPPED):
                print(f"[世界首领] 网络状态 {net_state.value}，当前流程无法核实")
                if pending_start is not None:
                    print(pending_start.log())
                return False
            if net_state == RecoveryStatus.RECOVERED_IN_PLACE:
                if not recheck_count:
                    deadline = time.monotonic() + 20.0
                recheck_count = True
                continue

            check_lobby = phase in ("init", "lobby", "open_support", "result") or pending_start is not None or recheck_count
            on_team_page = (phase in ("init", "lobby", "open_support")
                            or (check_lobby and current.visible("OCR_WorldBossLobbyTitle"))) and any(
                current.visible(node) for node in (
                    "OCR_WorldBossSupportTitle", "OCR_WorldBossAutoConfigure", "OCR_WorldBossStart",
                )
            )
            lobby_title = (
                check_lobby and not on_team_page and current.visible("OCR_WorldBossLobbyTitle")
                and not current.visible("OCR_WorldBossBattleGradeReward") and not current.visible("OCR_WorldBossResult")
            )
            remaining = None
            if lobby_title and (phase != "result" or pending_start is not None or recheck_count):
                remaining = _parse_remaining_count(current)
                if pending_start is not None or (recheck_count and count_unverified):
                    if count_before_start is None or remaining != count_before_start - 1:
                        if pending_start is not None:
                            pending_start.evidence["剩余次数"] = remaining
                        continue
                    if pending_start is not None:
                        pending_start.status = OperationStatus.CONFIRMED
                        pending_start = None
                        started += 1
                    count_unverified = False
                    recheck_count = False
                    phase = "lobby"
                    deadline = time.monotonic() + 15.0
                    if started >= max_battles:
                        return True
                elif recheck_count:
                    if (remaining is None or resumed_battle
                            or (previous_remaining is not None and remaining != previous_remaining)):
                        continue
                    recheck_count = False
                    phase = "lobby"
                    previous_remaining = None

            if phase == "init":
                detected = "lobby" if remaining is not None else self._detect_phase(context, current)
                if detected is None:
                    if current.visible("OCR_WorldBossClosed"):
                        print("[世界首领] 当前未开放或处于休息期，结束挑战")
                        return not recheck_count
                    if current.visible("OCR_WorldBossStaminaBlocked"):
                        print("[世界首领] 体力不足或出现购买弹窗")
                        return not recheck_count
                    continue
                phase = detected
                if started == 0 and phase in ("battle", "skipped", "result"):
                    resumed_battle = True
                deadline = time.monotonic() + _phase_timeout(phase)

            if pending_start is not None:
                if not (current.visible("OCR_WorldBossSkip") or self._find_result(context, current)
                        or current.visible("OCR_WorldBossSkipConfirm")):
                    if current.visible("OCR_WorldBossStaminaBlocked"):
                        if recheck_count or pending_start.evidence.get("发送失败"):
                            pending_start.evidence["界面"] = "体力不足或出现购买弹窗"
                            print(pending_start.log())
                            return False
                        print("[世界首领] 体力不足或出现购买弹窗")
                        return True
                    continue
                pending_start.status = OperationStatus.CONFIRMED
                started += 1
                pending_start = None
                phase = "battle"
                deadline = time.monotonic() + 120.0

            if phase in ("battle", "skipped", "battle_result", "result"):
                result = self._find_result(context, current, lobby=lobby_title)
                if result:
                    if phase != "result":
                        phase = "result"
                        deadline = time.monotonic() + 35.0
                    self._settle_result(current, result)
                    continue
                if current.visible("OCR_AccountRankUp"):
                    current.click("OCR_AccountRankUp", retry_after=0.8)
                    continue

            if phase == "result":
                if (resumed_battle or started >= max_battles) and current.visible("HomeFlag"):
                    return not recheck_count
                if not lobby_title:
                    if current.visible("OCR_WorldBossClosed"):
                        print("[世界首领] 当前未开放或处于休息期，结束挑战")
                        return not recheck_count
                    continue
                if resumed_battle or started >= max_battles:
                    return not recheck_count
                phase = "lobby"
                deadline = time.monotonic() + 15.0
                continue

            if recheck_count and phase not in ("battle", "skipped", "battle_result", "result"):
                continue
            in_lobby = phase in ("lobby", "open_support") and not on_team_page
            if in_lobby and remaining == 0:
                print("[世界首领] 当日挑战次数已用完，结束挑战")
                return True
            challenge = in_lobby and lobby_title and current.visible("OCR_WorldBossChallenge")
            if in_lobby and not (challenge and remaining in (1, 2)):
                if current.visible("OCR_WorldBossClosed"):
                    print("[世界首领] 当前未开放或处于休息期，结束挑战")
                    return True
                if current.visible("OCR_WorldBossExhausted"):
                    print("[世界首领] 当日挑战次数已用完，结束挑战")
                    return True
                if (not challenge and current.visible("OCR_WorldBossStaminaBlocked")
                        and not current.visible("OCR_WorldBossSupportEntry")):
                    print("[世界首领] 体力不足或出现购买弹窗")
                    return True

            if phase in ("lobby", "open_support", "select_support", "configure"):
                if current.visible("OCR_WorldBossSupportTitle"):
                    if phase != "select_support":
                        phase = "select_support"
                        deadline = time.monotonic() + 15.0
                    if current.visible(_SUPPORT_APPLY):
                        choice_at = click_times.get(_SUPPORT_CHOICE)
                        if choice_at is None or current.captured_at - choice_at >= 0.35:
                            click_setup(current, _SUPPORT_APPLY)
                    elif _SUPPORT_APPLY not in setup_clicks:
                        click_setup(current, _SUPPORT_CHOICE)
                    continue

                if current.visible(_AUTO_CONFIGURE):
                    if phase != "configure":
                        phase = "configure"
                        deadline = time.monotonic() + 15.0
                    if click_setup(current, _AUTO_CONFIGURE):
                        phase = "start"
                        deadline = time.monotonic() + 15.0
                    continue

                if current.visible("OCR_WorldBossStart"):
                    phase = "start"
                    deadline = time.monotonic() + 15.0
                elif phase == "open_support":
                    if challenge and remaining in (None, previous_remaining):
                        current.click("OCR_WorldBossChallenge", retry_after=1.0, click_key="open_support")
                    elif not challenge and (remaining is None or remaining == previous_remaining):
                        current.click("OCR_WorldBossSupportEntry", retry_after=1.0, click_key="open_support")
                    continue
                elif phase == "lobby" and lobby_title and remaining in (1, 2) and (
                    previous_remaining is None or remaining < previous_remaining
                ):
                    entry = "OCR_WorldBossChallenge" if challenge else "OCR_WorldBossSupportEntry"
                    if current.click(entry, retry_after=1.0, click_key="open_support"):
                        phase = "open_support"
                    if phase != "lobby":
                        previous_remaining = remaining
                        count_unverified = False
                        setup_clicks.clear()
                        for node in (_SUPPORT_CHOICE, _SUPPORT_APPLY, _AUTO_CONFIGURE):
                            if context.tasker.stopping:
                                return False
                            click_times.pop(node, None)
                        click_times.pop("全部开启", None)
                        click_times.pop("确认战斗级别奖励", None)
                        deadline = time.monotonic() + 15.0
                    continue
                else:
                    continue

            if phase == "start":
                if not current.visible("OCR_WorldBossStart"):
                    if (_AUTO_CONFIGURE in setup_clicks and setup_due(current, _AUTO_CONFIGURE)
                            and current.visible(_AUTO_CONFIGURE)
                            and not current.visible("OCR_WorldBossSupportTitle")
                            and not current.visible("OCR_WorldBossStaminaBlocked")
                            and not current.visible("OCR_WorldBossTeamsReady")):
                        click_setup(current, _AUTO_CONFIGURE)
                    continue
                if (current.visible("OCR_WorldBossSupportTitle") or current.visible("OCR_WorldBossChallenge")
                        or current.visible("OCR_WorldBossBattleGradeReward") or current.visible("OCR_WorldBossResult")):
                    continue
                if current.visible("OCR_WorldBossStaminaBlocked"):
                    print("[世界首领] 体力不足或出现购买弹窗")
                    return not recheck_count
                if not current.visible("OCR_WorldBossTeamsReady"):
                    if _AUTO_CONFIGURE in setup_clicks:
                        click_setup(current, _AUTO_CONFIGURE)
                    continue
                count_before_start = previous_remaining
                operation = PendingOperation("世界首领开战", before=count_before_start, phase="等待挑战结果")
                try:
                    if not current.click("OCR_WorldBossStart", allowed=lambda check: (
                        check.visible("OCR_WorldBossTeamsReady") and not check.visible("OCR_WorldBossStaminaBlocked")
                    )):
                        continue
                except _ControllerActionFailed as error:
                    operation.evidence["发送失败"] = str(error)
                pending_start = operation
                count_unverified = True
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
        if pending_start is not None:
            print(pending_start.log())
        elif recheck_count:
            print(f"[世界首领] 重连后未能核对剩余次数，开战前次数={count_before_start}")
        return False

    @staticmethod
    def _detect_phase(context: Context, frame: _Frame) -> str | None:
        for node, phase in _CORE_PHASES:
            if context.tasker.stopping:
                return None
            if frame.visible(node):
                return phase
        return None

    @staticmethod
    def _find_result(context: Context, frame: _Frame, *, lobby=False) -> str | None:
        grade = "OCR_WorldBossBattleGradeReward"
        standard = "OCR_WorldBossResult"
        if frame.visible(grade):
            return grade
        result = frame.visible(standard)
        if not result and (lobby or frame.visible("OCR_WorldBossSkip")):
            return None
        for node in ("OCR_WorldBossRewardPopup", "OCR_WorldBossReturnConfirm"):
            if context.tasker.stopping:
                return None
            if frame.visible(node):
                return node
        return standard if result else None

    @staticmethod
    def _settle_result(frame: _Frame, result: str) -> None:
        if result == "OCR_WorldBossBattleGradeReward":
            button = "OCR_WorldBossBattleGradeAction"
            label = frame.text(button)
            same_reward = lambda check: check.visible(result) and check.text(button) == label
            if label == "全部开启":
                frame.click(button, retry_after=float("inf"), click_key=label, allowed=same_reward)
            elif label == "确认":
                frame.click(button, retry_after=2.5, click_key="确认战斗级别奖励", allowed=same_reward)
        elif result == "OCR_WorldBossRewardPopup":
            frame.click("OCR_WorldBossRewardClose", allowed=lambda check: check.visible(result))
        elif result == "OCR_WorldBossReturnConfirm":
            frame.click(result)
        else:
            frame.click("OCR_WorldBossResultReturn", retry_after=2.5, allowed=lambda check: check.visible(result))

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

    def _back_to_home(self, context: Context, *, net=None) -> bool:
        deadline = time.monotonic() + 30.0
        next_poll = time.monotonic()
        earliest_back = next_poll
        retry_back = next_poll
        last_scene = None
        click_times: dict[str, float] = {}
        screen = FrameSession(context, _ControllerActionFailed, net=net)
        gate = RecoveryGate(clock=time.monotonic, miss_seconds=1.2, net=screen.net)

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            delay = next_poll - time.monotonic()
            if delay > 0:
                time.sleep(delay)
                continue
            next_poll = time.monotonic() + _POLL_INTERVAL
            captured = screen.capture()
            if captured.image is None:
                continue
            frame = _Frame(screen, captured, click_times)
            if captured.blocked:
                status = frame.recover(gate, False)
                if status == RecoveryStatus.RECOVERED_IN_PLACE:
                    continue
                return status == RecoveryStatus.RETURNED_HOME
            exit_popup = frame.visible("OCR_WorldBossExitGamePopup")
            blocked = frame.visible("OCR_WorldBossStaminaBlocked")
            rank_up = frame.visible("OCR_AccountRankUp")
            home = not (exit_popup or blocked or rank_up) and frame.visible("HomeFlag")
            scene = None
            if not (exit_popup or home):
                scene = "OCR_WorldBossStaminaBlocked" if blocked else (
                    "OCR_AccountRankUp" if rank_up else self._returnable_scene(context, frame)
                )
            net_state = frame.recover(gate, bool(exit_popup or home or scene))
            if net_state in (RecoveryStatus.FAILED, RecoveryStatus.STOPPED):
                return False
            if net_state == RecoveryStatus.RETURNED_HOME:
                return True
            if net_state == RecoveryStatus.RECOVERED_IN_PLACE:
                last_scene = None
                continue

            if exit_popup:
                if frame.click("OCR_WorldBossExitGameCancel",
                               allowed=lambda check: check.visible("OCR_WorldBossExitGamePopup")):
                    earliest_back = time.monotonic() + 2.0
                continue

            if home:
                return True

            now = frame.captured_at
            if now < earliest_back:
                continue
            if context.tasker.stopping:
                return False
            if scene is None or (now < retry_back and scene == last_scene):
                continue

            if blocked:
                if not frame.click("OCR_WorldBossPurchaseCancel", retry_after=2.2,
                                   allowed=lambda check: check.visible("OCR_WorldBossStaminaBlocked")):
                    continue
                cooldown = 2.2
            elif rank_up:
                if not frame.click("OCR_AccountRankUp", retry_after=0.8):
                    continue
                cooldown = 0.8
            else:
                def same_scene(fresh):
                    check = _Frame(screen, fresh, click_times)
                    return not any(check.visible(node) for node in (
                        "HomeFlag", "OCR_WorldBossExitGamePopup", "OCR_WorldBossStaminaBlocked", "OCR_AccountRankUp",
                    )) and check.visible(scene)

                if scene in ("OCR_WorldBossLobbyTitle", "OCR_GuildHeader"):
                    point = (55, 50, 0, 0)
                    outcome = screen.dispatch_box(captured, point, reverify=lambda fresh: point if same_scene(fresh) else None)
                else:
                    outcome = screen.dispatch_key(captured, "post_click_key", KEY_BACK, reverify=same_scene)
                if outcome is ActionOutcome.DEFERRED:
                    continue
                if outcome is ActionOutcome.UNCERTAIN:
                    raise _ControllerActionFailed("世界首领返回操作结果不明")
                cooldown = 2.5
            last_scene = scene
            sent_at = screen.clock()
            retry_back = sent_at + cooldown
            earliest_back = sent_at + 0.45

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
