import re

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction
from agent.core.config import bool_param, merge_config_attach, validate_keys
from agent.core.weak_net import ActionOutcome

from agent.core.agent_common import parse_strict_param
from agent.domains.battle import (
    BattleError,
    BattleOptions,
    BattleSession,
    BattleStopped,
    run_battle_action,
    RepeatedBattle,
)
from agent.domains.story_skip import StorySkipGuard


SIDE_STORY_CONFIG_NODES = (
    "SideStoryModeConfig",
    "SideStoryMaxRunsConfig",
    "SideStoryRefillModeConfig",
    "SideStoryFullBagConfig",
)


PARAMETERS = {
    "mode", "max_runs", "refill_mode",
    "stop_on_full_bag", "return_only",
}
START_NODE = "OCR_SideStoryStart"
RETRY_NODE = "OCR_BattleRetry"
SELECT_TEAM_NODE = "OCR_SideStorySelectTeam"
RETRY_PREPARE_NODES = (SELECT_TEAM_NODE, "OCR_SideStoryQuickBattle")
QUICK_PROGRESS_NODE = "OCR_SideStoryQuickBattleRunning"
MAP_NODES = (
    "OCR_SideStoryEpilogueTitle", "OCR_SideStoryAdventureHeader",
    "OCR_SideStoryHeader", "OCR_SideStoryStagePanel",
)
STAGE_PUNCTUATION = str.maketrans("．，、：–－", ".,,:--")


def parse_options(raw_param):
    param = parse_strict_param(raw_param)
    validate_keys(param, PARAMETERS, "支线")

    mode = param.get("mode", "epilogue")
    if not isinstance(mode, str) or mode not in ("epilogue", "current"):
        raise ValueError("mode 必须为 epilogue 或 current")

    if not isinstance(param.get("refill_mode", "none"), str):
        raise ValueError("refill_mode 必须为 none、leif 或 skystone")

    options = BattleOptions.from_param(param)
    return_only = bool_param(param.get("return_only", False), "return_only")
    return mode, options, return_only


def recognized_text(result):
    if result is None:
        return ""
    return getattr(result.best_result, "text", "").strip()


def normalize_stage(stage):
    stage = re.sub(r"\s+", "", stage.translate(STAGE_PUNCTUATION))
    return re.sub(r"^((?:关卡)?\d+(?:-\d+)?)[.,:]", r"\1.", stage)


class SideStorySession(BattleSession):
    poll_launch_hud = True
    exit_back_nodes = (
        "Find_CommonBackArrow", "OCR_SideStoryPrepTitle",
        "OCR_SideStoryEpilogueTitle", "OCR_SideStoryAdventureHeader", "OCR_SideStoryHeader",
    )

    def __init__(self, context):
        super().__init__(context)
        self.preparation = None
        self.quick_battle_detected = False
        self.story_skip = StorySkipGuard(
            "OCR_SideStorySkip", "OCR_SideStorySkipPrompt", skip_cooldown=0.75, confirm_cooldown=0.75,
        )
        self.reset_transition()

    @property
    def can_return_home(self):
        return not self.quick_battle_detected and super().can_return_home

    def reset_transition(self):
        self.launch_pending = False
        self.battle_active = False
        self.waiting_old_settlement = False
        self.next_launch_probe = 0.0
        self.transition_at = 0.0
        self.transition_hits = 0
        self.same_transition_hits = 0
        self.transition_button_name = None
        self.next_story_probe = 0.0
        self.prepare_confirm_sent = False
        self.launch_deadline = 0.0

    def _clear_transition_counters(self):
        self.transition_hits = 0
        self.same_transition_hits = 0
        self.transition_button_name = None

    def recognize(self, node, image, override=None):
        if override is None and node == "Find_SideStoryBattleStarted":
            result = (
                self.battle_icon(image)
                or self.recognize("OCR_SideStoryBattleControls", image)
                or self.recognize("OCR_BattleWaveCounter", image)
            )
            if result is not None:
                return result
            if self._has_pipeline_node(node):
                return None
        result = super().recognize(node, image, override)
        if result is None and node == "OCR_BattleClearBanner" and override is None:
            return super().recognize("OCR_SideStoryClearBanner", image)
        return result

    def dispatch_click(self, node, image, *, allowed=None, refresh=False, dy=0):
        if node in ("OCR_SideStorySkip", "OCR_SideStorySkipConfirm"):
            confirm = node == "OCR_SideStorySkipConfirm"
            if not self.story_skip.ready(image.captured_at, confirm=confirm):
                return ActionOutcome.DEFERRED

            def allow_skip(check):
                if confirm and not self.story_skip.probe_confirmation(check, self.recognize):
                    return False
                return allowed is None or allowed(check)

            outcome = super().dispatch_click(node, image, allowed=allow_skip, refresh=refresh, dy=dy)
            if outcome is not ActionOutcome.DEFERRED:
                self.story_skip.record(self.clock(), confirm=confirm)
            return outcome
        if node == START_NODE:
            start = self.preparation.validate_launch(image)
            def reverify(check):
                try:
                    return self.preparation.validate_launch(check)
                except BattleError:
                    return None

            outcome = self.dispatch_result(image, start, reverify, allowed=allowed)
        else:
            outcome = super().dispatch_click(node, image, allowed=allowed, refresh=refresh, dy=dy)
        if outcome is not ActionOutcome.DEFERRED and node in (START_NODE, RETRY_NODE):
            self.reset_transition()
            self.launch_pending = True
            self.battle_active = True
            self.waiting_old_settlement = node == RETRY_NODE
            self.next_launch_probe = self.clock() if node == RETRY_NODE else self.clock() + 0.6
            self.launch_deadline = self.clock() + 45
        return outcome

    def resource_blocker(self, image):
        for node in (
            "OCR_BattleStaminaPopup",
            "OCR_BattleBagFull",
        ):
            self.check_stopping()
            if self.recognize(node, image):
                return node
        return None

    def transition_button(self, image, *, launched, allow_prepare):
        if self.story_skip.probe_confirmation(image, self.recognize):
            return "OCR_SideStorySkipConfirm"
        if self.recognize("OCR_SideStoryPreparePrompt", image):
            if not allow_prepare:
                raise BattleError("无法确认准备战斗弹窗对应的关卡")
            if launched:
                return "OCR_SideStoryPrepareConfirm"
            return "OCR_SideStoryPrepareContinue"
        if self.story_skip.probe_skip(image, self.recognize, image.captured_at):
            return "OCR_SideStorySkip"
        return None

    def battle_visible(self, image):
        if self.launch_pending:
            return self.battle_icon(image)
        return self.recognize("Find_SideStoryBattleStarted", image)

    def first_launch_scan_at(self):
        return self.next_launch_probe if self.launch_pending else super().first_launch_scan_at()

    def advance_transition(self, image, button):
        now = image.captured_at
        same_button = button == self.transition_button_name
        if same_button and now - self.transition_at < 0.75:
            return
        if self.transition_hits >= 24 or (same_button and self.same_transition_hits >= 6):
            raise BattleError("剧情或准备战斗确认反复出现")
        def allowed(check):
            return (not self.resource_blocker(check)
                    and self.transition_button(check, launched=False, allow_prepare=True) == button)

        if self.sent(self.dispatch_click(button, image, allowed=allowed)):
            self.transition_at = self.clock()
            self.transition_hits += 1
            self.same_transition_hits = self.same_transition_hits + 1 if same_button else 1
            self.transition_button_name = button

    def _exit_dialog(self, image):
        popup = super()._exit_dialog(image)
        if popup is not None:
            return popup
        if self.story_skip.probe_confirmation(image, self.recognize):
            return "OCR_SideStorySkipPrompt", "OCR_SideStorySkipConfirm"
        if self.story_skip.probe_skip(image, self.recognize, image.captured_at):
            return "OCR_SideStorySkip", "OCR_SideStorySkip"
        return None

    def frame(self, *expected):
        handling_launch = self.launch_pending and self.pending is not None and self.pending.kind == "开战"
        handling_story = self.battle_active and not handling_launch and self.pending is None
        if handling_launch:
            if self.clock() >= self.launch_deadline:
                raise BattleError("支线开战后未能核实新战斗")
            expected = ("Find_BattlePauseIcon", "Find_BattleFieldIcon")
        elif handling_story and (self.transition_button_name or
                                 (self.recovery_gate.misses and self.clock() >= self.next_story_probe)):
            # 真正失配的过场才检查剧情按钮，暂停图标消失首帧只走模板。
            self.next_story_probe = self.clock() + 2.0
            expected += ("OCR_SideStorySkipPrompt",)
            if self.story_skip.allows_skip(self.clock()):
                expected += ("OCR_SideStorySkip",)
        image = super().frame(*expected)
        if image is None:
            return None
        if handling_story:
            if self._matches.get("OCR_SideStorySkipPrompt"):
                if self.resource_blocker(image):
                    return image
                self.advance_transition(image, "OCR_SideStorySkipConfirm")
                return None
            if self._matches.get("OCR_SideStorySkip"):
                if self.resource_blocker(image):
                    return image
                self.advance_transition(image, "OCR_SideStorySkip")
                return None
            if any(
                self._matches.get(node)
                for node in expected
                if node not in ("OCR_SideStorySkipPrompt", "OCR_SideStorySkip")
            ):
                self._clear_transition_counters()
            return image
        if not handling_launch:
            return image

        icon = self.battle_icon(image)
        if not icon:
            if image.captured_at < self.next_launch_probe:
                return image
            self.next_launch_probe = image.captured_at + self.launch_scan_seconds
        if self.waiting_old_settlement:
            # 旧结算帧仍交给公共流程检查扣体、补体及重试回流。
            if self.recognize("OCR_BattleSettlement", image):
                return image
            self.waiting_old_settlement = False

        if icon:
            self.launch_pending = False
            self._clear_transition_counters()
            return image

        if self.pending.target == RETRY_NODE and any(
            self.recognize(node, image) for node in (START_NODE, *RETRY_PREPARE_NODES)
        ):
            # 公共轮询先排除资源弹窗并核实回流，再交给准备流程选择队伍。
            return image

        button = self.transition_button(image, launched=True, allow_prepare=True)
        if button in (None, "OCR_SideStorySkip"):
            if self.recognize("Find_SideStoryBattleStarted", image):
                self.launch_pending = False
                self._clear_transition_counters()
                return image
        if button is not None:
            if self.resource_blocker(image):
                return image
            if button == "OCR_SideStoryPrepareConfirm":
                if not self.prepare_confirm_sent:
                    outcome = self.dispatch_click(
                        button, image, allowed=lambda check: self.recognize("OCR_SideStoryPreparePrompt", check)
                        and not self.resource_blocker(check),
                    )
                    if outcome is not ActionOutcome.DEFERRED:
                        self.prepare_confirm_sent = True
                        if outcome is ActionOutcome.UNCERTAIN:
                            self.pending.evidence["发送失败"] = "准备战斗确认发送结果未知"
                            self.pending.evidence["发送成功"] = False
            else:
                self.advance_transition(image, button)
            return None
        return image


class SideStoryPreparation:
    def __init__(self, session, mode, options):
        self.ui = session
        self.mode = mode
        self.options = options
        self.stage = None
        self.identity = None
        self.validated_frame = None
        self.validated_start = None

    def _identity(self, image):
        tab = recognized_text(self.ui.recognize("OCR_SideStoryTeamTab", image))
        if tab:
            return re.sub(r"\d*队$", "", tab).strip()
        text = recognized_text(self.ui.recognize("OCR_SideStoryIdentity", image))
        return re.sub(r"^(?:未记载的故事|后记)", "后记", text)

    def _stage(self, image):
        text = recognized_text(self.ui.recognize("OCR_SideStoryStageTitle", image))
        if text:
            return text
        fallback = self.ui.recognize(
            "OCR_SideStoryStageTitle",
            image,
            {"OCR_SideStoryStageTitle": {"recognition": {"type": "OCR", "param": {"roi": [1360, 155, 380, 80], "expected": ".+"}}}},
        )
        return recognized_text(fallback)

    def _check_stage(self, stage):
        if not stage:
            raise BattleError("无法识别关卡名称，停止连刷")
        if self.stage is not None and normalize_stage(stage) != normalize_stage(self.stage):
            raise BattleError(f"当前关卡与已锁定关卡不一致：{self.stage}")

    def _preparation_target(self, image):
        identity = self._identity(image)
        if (
            not identity
            or (self.mode == "epilogue" and not (identity.startswith("后记") or identity.startswith("Episode")))
            or (self.identity is not None and identity != self.identity)
            or self.ui.recognize("OCR_HuntPrepDifficulty", image)
            or self.ui.recognize("OCR_HuntPrepType", image)
        ):
            raise BattleError("无法确认准备页属于目标支线或冒险")
        stage = self._stage(image)
        self._check_stage(stage)
        return identity, stage

    def validate_launch(self, image):
        self.ui.check_stopping()
        if image is self.validated_frame and self.ui.screen.is_current(image):
            return self.validated_start
        if self.ui.recognize("HomeFlag", image):
            raise BattleError("开战前已返回大厅")
        if self.ui.resource_blocker(image):
            raise BattleError("开战前出现资源弹窗")
        if any(self.ui.recognize(node, image) for node in (
            "OCR_SideStoryPreparePrompt", "OCR_SideStorySkipPrompt", "OCR_SideStorySkip",
        )):
            raise BattleError("开战前仍有剧情或准备战斗弹窗")
        if not self.ui.recognize("OCR_SideStoryPrepTitle", image):
            raise BattleError("开战前已离开准备战斗页")
        self._preparation_target(image)
        return self.ui.recognize(START_NODE, image)

    def _click(self, node, image, dy=0):
        return self.ui.sent(self.ui.dispatch_click(node, image, dy=dy))

    def _navigate(self, image, home):
        if home:
            return (
                self._click("OCR_SideStoryHomeAdventure", image)
                or self._click("OCR_SideStoryShortcut", image)
            )
        if self.ui.recognize("OCR_SideStoryHeader", image):
            return self._click("OCR_SideStoryEpilogueEntry", image)
        if self.ui.recognize("OCR_SideStoryAdventureHeader", image):
            return (
                self._click("OCR_SideStoryPrepareButton", image)
                or self._click("OCR_SideStoryShortcut", image)
                or self._click("OCR_SideStoryEpilogueEntry", image)
            )
        return False

    def _map_stage_button(self, image, epilogue_map):
        prepare = self.ui.recognize("OCR_SideStoryPrepareButton", image)
        if prepare is None:
            return None

        if self.identity is None:
            if not epilogue_map:
                return None
        else:
            identity = self._identity(image)
            if identity != self.identity:
                matching_map = not identity and (
                    (self.identity in ("后记", "未记载的故事", "Episode") and epilogue_map)
                    or (self.identity in ("冒险", "Episode")
                        and self.ui.recognize("OCR_SideStoryAdventureHeader", image))
                    or (self.identity == "支线故事" and self.ui.recognize("OCR_SideStoryHeader", image))
                )
                if not matching_map:
                    raise BattleError("结算后无法确认原支线或冒险地图")

        return prepare

    def _open_map_stage(self, image, epilogue_map):
        stage = self._map_stage_button(image, epilogue_map)
        return bool(stage and self.ui.sent(self.ui.screen.dispatch_box(image, stage.box, max_age=None)))

    def prepare(self, *, after_round=False):
        self.ui.reset_transition()
        last_click = 0.0
        actions = 0
        bag_clicks = 0
        bag_clicked_at = 0.0
        bag_clear_frames = 0
        team_clicks = 0
        team_clicked_at = 0.0
        opening_stage = False
        current_transition_until = 0.0
        current_entry_clicks = 0
        current_entry_at = 0.0
        navigated = False
        left_home = False
        home_frames = 0

        def expected():
            if self.ui.clock() - last_click < 0.40:
                return ("HomeFlag", "Find_CommonBackArrow")
            pages = ("HomeFlag", "OCR_SideStoryPrepTitle", "OCR_SideStoryPrepareButton")
            blockers = (QUICK_PROGRESS_NODE, "OCR_BattleStaminaPopup", "OCR_BattleBagFull")
            if opening_stage:
                transitions = ("OCR_SideStoryPreparePrompt", "OCR_SideStorySkipPrompt")
                if self.ui.story_skip.allows_skip(self.ui.clock()):
                    transitions += ("OCR_SideStorySkip",)
                return (*pages, *transitions, *blockers)
            return (*pages, "OCR_SideStoryEpilogueTitle", "OCR_SideStoryAdventureHeader",
                    "OCR_SideStoryHeader", *blockers)

        for image in self.ui.frames(40, interval=0.18, expected=expected):
            self.ui.check_stopping()
            home = self.ui.recognize("HomeFlag", image)
            now = image.captured_at
            if now - last_click < 0.40:
                left_home |= not home
                continue
            if not home and self.ui.recognize(QUICK_PROGRESS_NODE, image):
                self.ui.quick_battle_detected = True
                raise BattleError("当前正在进行快速战斗，请等待完成或关闭后再运行")
            prep_title = None if home else self.ui.recognize("OCR_SideStoryPrepTitle", image)
            start_hit = self.ui.recognize(START_NODE, image) if prep_title else None
            if (prep_title and not start_hit
                    and self.ui.recognize("OCR_SideStoryQuickBattle", image)):
                self.ui.quick_battle_detected = True
                raise BattleError("当前处于快速战斗模式，请先手动切换为普通战斗后再运行")
            blocker = None if home and not bag_clicks else self.ui.resource_blocker(image)
            if blocker == "OCR_BattleStaminaPopup":
                raise BattleStopped("准备阶段行动力不足，停止连刷")
            if blocker == "OCR_BattleBagFull":
                if self.options.stop_on_full_bag:
                    raise BattleStopped("准备阶段背包已满，停止连刷")
                if bag_clicks >= 3 and now - bag_clicked_at >= 0.6:
                    raise BattleStopped("准备阶段背包弹窗未能关闭")
                if bag_clicks < 3 and (not bag_clicks or now - bag_clicked_at >= 0.6):
                    if self._click("OCR_BattleBagDismiss", image):
                        bag_clicks += 1
                        bag_clicked_at = last_click = self.ui.clock()
                    elif self.ui.screen.is_current(image) and (not bag_clicks or now - bag_clicked_at >= 3.5):
                        raise BattleStopped("准备阶段背包已满，找不到安全关闭按钮")
                bag_clear_frames = 0
                continue
            if bag_clicks and bag_clear_frames < 2:
                bag_clear_frames += 1
                if bag_clear_frames < 2:
                    continue

            if not home:
                left_home = True
            if after_round and home:
                home_frames += 1
                if home_frames >= 2:
                    raise BattleStopped("结算后已返回大厅，结束连刷")
                continue
            home_frames = 0

            if prep_title:
                button = self.ui.transition_button(
                    image, launched=False, allow_prepare=opening_stage,
                )
                if button is not None:
                    if opening_stage or navigated:
                        self.ui.advance_transition(image, button)
                    continue
                select_team = None if start_hit else self.ui.recognize(SELECT_TEAM_NODE, image)
                if select_team:
                    def team_ready(check):
                        return (not self.ui.recognize("OCR_BattleSettlement", check)
                                and not self.ui.resource_blocker(check)
                                and not self.ui.transition_button(check, launched=False, allow_prepare=opening_stage))

                    if (team_clicks < 3 and (not team_clicks or now - team_clicked_at >= 1.0)
                            and team_ready(image)
                            and self.ui.sent(self.ui.dispatch_click(SELECT_TEAM_NODE, image, allowed=team_ready))):
                        navigated = True
                        team_clicks += 1
                        team_clicked_at = last_click = self.ui.clock()
                        if opening_stage and team_clicks == 1:
                            current_transition_until = last_click + 6.0
                    continue
                if start_hit is None:
                    continue
                if not self.ui.story_skip.allows_skip(now):
                    continue
                identity, stage = self._preparation_target(image)
                self.identity = identity
                self.stage = stage
                self.validated_frame = image
                self.validated_start = start_hit
                return image

            if opening_stage or navigated:
                button = self.ui.transition_button(
                    image, launched=False, allow_prepare=opening_stage
                )
                if button is not None:
                    self.ui.advance_transition(image, button)
                    continue

            if self.mode == "current" and self.stage is None:
                if opening_stage:
                    if now >= current_transition_until:
                        raise BattleError("点击准备战斗后未能确认已进入准备战斗页")
                    continue
                if (self.ui.recognize("OCR_SideStoryPrepareButton", image) and not home
                        and any(self.ui.recognize(node, image) for node in MAP_NODES)):
                    if self._click("OCR_SideStoryPrepareButton", image):
                        opening_stage = navigated = True
                        last_click = self.ui.clock()
                        current_transition_until = last_click + 6.0
                    continue
                raise BattleError("current 模式要求先打开可识别的支线或冒险准备战斗页")

            if home and (self.stage is not None or left_home):
                raise BattleError("已返回主页，无法确认仍在原关卡")
            if home and navigated and now - last_click < 1.5:
                continue

            epilogue_map = not home and self.ui.recognize("OCR_SideStoryEpilogueTitle", image)
            if self.mode == "current" and self.stage is not None:
                if (current_entry_clicks < 3
                        and (not current_entry_clicks or now - current_entry_at >= 1.2)
                        and self._open_map_stage(image, epilogue_map)):
                    opening_stage = navigated = True
                    current_entry_clicks += 1
                    current_entry_at = last_click = self.ui.clock()
                continue
            if self.stage is not None or epilogue_map:
                if opening_stage and now - last_click < 1.2:
                    continue
                clicked = self._open_map_stage(image, epilogue_map)
                opening_stage = clicked or opening_stage
                if not opening_stage and epilogue_map:
                    clicked = self._click("OCR_SideStoryFirstStage", image)
            else:
                clicked = self._navigate(image, home)

            if clicked:
                navigated = True
                actions += 1
                last_click = self.ui.clock()
                if actions >= 14:
                    raise BattleError("导航多次操作后仍未到达准备战斗页")

        if bag_clicks and bag_clear_frames < 2:
            raise BattleStopped("准备阶段无法确认背包弹窗已关闭")
        raise BattleError("未能确认原关卡的准备战斗页及开战按钮")


@AgentServer.custom_action("side_story_core")
class SideStoryCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        session = SideStorySession(context)

        def execute():
            session.check_stopping()
            param = merge_config_attach(
                context, parse_strict_param(argv.custom_action_param), SIDE_STORY_CONFIG_NODES
            )
            mode, options, return_only = parse_options(param)
            if not return_only:
                preparation = SideStoryPreparation(session, mode, options)
                session.preparation = preparation
                battle = RepeatedBattle(session, options)
                battle.run(
                    lambda: preparation.prepare(after_round=battle.completed > 0),
                    START_NODE,
                    "OCR_SideStoryReturned",
                    retry_prepare_nodes=RETRY_PREPARE_NODES,
                )

        return run_battle_action(session, "SideStory", execute, before_home=session.reset_transition, log_when_stopping=True)
