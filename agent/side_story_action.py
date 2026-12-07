import re

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction
from weak_net import NAVIGATION_MAX_AGE, ActionOutcome

from agent_common import parse_strict_param
from battle_common import (
    BattleError,
    BattleOptions,
    BattleSession,
    BattleStopped,
    RepeatedBattle,
    bool_param,
    merge_config_attach,
)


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
QUICK_PROGRESS_NODE = "OCR_SideStoryQuickBattleRunning"
MAP_NODES = (
    "OCR_SideStoryEpilogueTitle", "OCR_SideStoryAdventureHeader",
    "OCR_SideStoryHeader", "OCR_SideStoryStagePanel",
)
STAGE_PUNCTUATION = str.maketrans("．，、：–－", ".,,:--")


def parse_options(raw_param):
    param = parse_strict_param(raw_param)
    unknown = param.keys() - PARAMETERS
    if unknown:
        raise ValueError(f"不支持的支线参数：{', '.join(sorted(map(str, unknown)))}")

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
    def __init__(self, context):
        super().__init__(context)
        self.preparation = None
        self.quick_battle_detected = False
        self.reset_transition()

    @property
    def can_return_home(self):
        return not self.quick_battle_detected and super().can_return_home

    def reset_transition(self):
        self.launch_pending = False
        self.battle_active = False
        self.waiting_old_settlement = False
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
            result = super().recognize("Find_BattleInProgress", image)
            if result is not None:
                return result
            if self._has_pipeline_node(node):
                return None
        result = super().recognize(node, image, override)
        if result is None and node == "OCR_BattleClearBanner" and override is None:
            return super().recognize("OCR_SideStoryClearBanner", image)
        return result

    def dispatch_click(self, node, image, *, allowed=None, refresh=False, dy=0):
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
        if self.recognize("OCR_SideStorySkipPrompt", image):
            return "OCR_SideStorySkipConfirm"
        if self.recognize("OCR_SideStoryPreparePrompt", image):
            if not allow_prepare:
                raise BattleError("无法确认准备战斗弹窗对应的关卡")
            if launched:
                return "OCR_SideStoryPrepareConfirm"
            return "OCR_SideStoryPrepareContinue"
        if self.recognize("OCR_SideStorySkip", image):
            return "OCR_SideStorySkip"
        return None

    def battle_visible(self, image):
        return super().battle_visible(image) or self.recognize("Find_SideStoryBattleStarted", image)

    def advance_transition(self, image, button):
        now = image.captured_at
        same_button = button == self.transition_button_name
        if same_button and now - self.transition_at < 0.75:
            return
        if self.transition_hits >= 24 or (same_button and self.same_transition_hits >= 6):
            raise BattleError("剧情或准备战斗确认反复出现")
        if self.sent(self.dispatch_click(button, image, allowed=lambda check: not self.resource_blocker(check)
                                        and self.transition_button(check, launched=False, allow_prepare=True) == button)):
            self.transition_at = self.clock()
            self.transition_hits += 1
            self.same_transition_hits = self.same_transition_hits + 1 if same_button else 1
            self.transition_button_name = button

    def _exit_dialog(self, image):
        popup = super()._exit_dialog(image)
        if popup is not None:
            return popup
        if self.recognize("OCR_SideStorySkipPrompt", image):
            return "OCR_SideStorySkipPrompt", "OCR_SideStorySkipConfirm"
        if self.recognize("OCR_SideStorySkip", image):
            return "OCR_SideStorySkip", "OCR_SideStorySkip"
        return None

    def frame(self, *expected):
        handling_launch = self.launch_pending and self.pending is not None and self.pending.kind == "开战"
        handling_story = self.battle_active and not handling_launch and self.pending is None
        if handling_launch:
            if self.clock() >= self.launch_deadline:
                raise BattleError("支线开战后未能核实新战斗")
            expected += (
                "Find_SideStoryBattleStarted",
                "OCR_SideStoryPreparePrompt",
                "OCR_SideStorySkipPrompt",
                "OCR_SideStorySkip",
            )
        elif handling_story and (self.transition_button_name or
                                 (self.recovery_gate.misses and self.clock() >= self.next_story_probe)):
            # 真正失配的过场才检查剧情按钮，暂停图标消失首帧只走模板。
            self.next_story_probe = self.clock() + 2.0
            expected += ("OCR_SideStorySkipPrompt", "OCR_SideStorySkip")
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

        if self.waiting_old_settlement:
            # 保留旧结算帧供公共流程处理缺体、满包及关闭后的重试。
            if self.recognize("OCR_BattleSettlement", image):
                return image
            self.waiting_old_settlement = False

        if self.recognize("Find_BattlePauseIcon", image):
            self.launch_pending = False
            self._clear_transition_counters()
            return image

        button = self.transition_button(image, launched=True, allow_prepare=True)
        if button is None or button == "OCR_SideStorySkip":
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
        if self.ui.resource_blocker(image):
            raise BattleError("开战前出现资源弹窗")
        if self.ui.recognize("OCR_SideStoryPreparePrompt", image) or self.ui.recognize(
            "OCR_SideStorySkipPrompt", image
        ):
            raise BattleError("开战前仍有剧情或准备战斗弹窗")
        if not self.ui.recognize("OCR_SideStoryPrepTitle", image):
            raise BattleError("开战前已离开准备战斗页")
        self._preparation_target(image)
        return self.ui.recognize(START_NODE, image)

    def _click(self, node, image, dy=0, *, scene=None):
        allowed = (lambda check: self.ui.recognize(scene, check)) if scene else None
        return self.ui.sent(self.ui.dispatch_click(node, image, dy=dy, allowed=allowed))

    def _navigate(self, image, home):
        if home:
            return (
                self._click("OCR_SideStoryHomeAdventure", image, scene="HomeFlag")
                or self._click("OCR_SideStoryShortcut", image, scene="HomeFlag")
                or self._click("OCR_SideStoryHomeBattle", image, scene="HomeFlag")
            )
        if self.ui.recognize("OCR_SideStoryHeader", image):
            return self._click("OCR_SideStoryEpilogueEntry", image, scene="OCR_SideStoryHeader")
        if self.ui.recognize("OCR_SideStoryBattleMenu", image):
            return self._click("OCR_SideStoryBattleMenuEntry", image, dy=80, scene="OCR_SideStoryBattleMenu")
        if self.ui.recognize("OCR_SideStoryAdventureHeader", image):
            return (
                self._click("OCR_SideStoryPrepareButton", image, scene="OCR_SideStoryAdventureHeader")
                or self._click("OCR_SideStoryShortcut", image, scene="OCR_SideStoryAdventureHeader")
                or self._click("OCR_SideStoryEpilogueEntry", image, scene="OCR_SideStoryAdventureHeader")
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
        def reverify(check):
            if not self.ui.recognize("HomeFlag", check):
                try:
                    return self._map_stage_button(check, self.ui.recognize("OCR_SideStoryEpilogueTitle", check))
                except BattleError:
                    return None

        return self.ui.sent(self.ui.dispatch_result(image, self._map_stage_button(image, epilogue_map), reverify,
                                                    max_age=NAVIGATION_MAX_AGE))

    def prepare(self):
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
        current_map = None
        navigated = False
        left_home = False

        for image in self.ui.frames(40, interval=0.18, expected=(
            "OCR_SideStoryPrepTitle", "HomeFlag", *MAP_NODES,
            "OCR_SideStoryBattleMenu", QUICK_PROGRESS_NODE,
            "OCR_SideStoryPreparePrompt", "OCR_SideStorySkipPrompt", "OCR_SideStorySkip",
        )):
            self.ui.check_stopping()
            home = self.ui.recognize("HomeFlag", image)
            if not home and self.ui.recognize(QUICK_PROGRESS_NODE, image):
                self.ui.quick_battle_detected = True
                raise BattleError("当前正在进行快速战斗，请等待完成或关闭后再运行")
            prep_title = None if home else self.ui.recognize("OCR_SideStoryPrepTitle", image)
            start_hit = self.ui.recognize(START_NODE, image) if prep_title else None
            if (prep_title and not start_hit
                    and self.ui.recognize("OCR_SideStoryQuickBattle", image)):
                self.ui.quick_battle_detected = True
                raise BattleError("当前处于快速战斗模式，请先手动切换为普通战斗后再运行")
            now = image.captured_at
            blocker = self.ui.resource_blocker(image)
            if blocker == "OCR_BattleStaminaPopup":
                raise BattleStopped("准备阶段行动力不足，停止连刷")
            if blocker == "OCR_BattleBagFull":
                if self.options.stop_on_full_bag:
                    raise BattleStopped("准备阶段背包已满，停止连刷")
                if bag_clicks >= 3 and now - bag_clicked_at >= 0.6:
                    raise BattleStopped("准备阶段背包弹窗未能关闭")
                if bag_clicks < 3 and (not bag_clicks or now - bag_clicked_at >= 0.6):
                    if self._click("OCR_BattleBagDismiss", image, scene="OCR_BattleBagFull"):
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
            if now - last_click < 0.40:
                continue

            if prep_title:
                current_map = None
                select_team = None if start_hit else self.ui.recognize("OCR_SideStorySelectTeam", image)
                if select_team:
                    if (team_clicks < 3 and (not team_clicks or now - team_clicked_at >= 1.0)
                            and self._click("OCR_SideStorySelectTeam", image, scene="OCR_SideStoryPrepTitle")):
                        navigated = True
                        team_clicks += 1
                        team_clicked_at = last_click = self.ui.clock()
                        if opening_stage and team_clicks == 1:
                            current_transition_until = last_click + 6.0
                    continue
                if not start_hit and (opening_stage or navigated):
                    button = self.ui.transition_button(
                        image, launched=False, allow_prepare=opening_stage
                    )
                    if button is not None:
                        self.ui.advance_transition(image, button)
                        continue
                identity, stage = self._preparation_target(image)
                if start_hit is None:
                    continue
                self.identity = identity
                self.stage = stage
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
                def on_map(check):
                    return not self.ui.recognize("HomeFlag", check) and any(
                        self.ui.recognize(node, check) for node in MAP_NODES
                    )

                if self.ui.recognize("OCR_SideStoryPrepareButton", image) and on_map(image):
                    if self.ui.sent(self.ui.dispatch_click("OCR_SideStoryPrepareButton", image, allowed=on_map)):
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
                    clicked = self._click("OCR_SideStoryFirstStage", image, scene="OCR_SideStoryEpilogueTitle")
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
        succeeded = False
        returned = False
        try:
            session.check_stopping()
            param = merge_config_attach(
                context, parse_strict_param(argv.custom_action_param), SIDE_STORY_CONFIG_NODES
            )
            mode, options, return_only = parse_options(param)
            if not return_only:
                preparation = SideStoryPreparation(session, mode, options)
                session.preparation = preparation
                RepeatedBattle(session, options).run(
                    preparation.prepare,
                    START_NODE,
                    "OCR_SideStoryReturned",
                    retry_prepare_nodes=("OCR_SideStoryQuickBattle",),
                )
            succeeded = True
        except BattleStopped as error:
            print(f"[SideStory] {error}")
            succeeded = True
        except (BattleError, ValueError) as error:
            print(f"[SideStory] {error}")
        finally:
            session.reset_transition()
            if session.can_return_home:
                try:
                    returned = session.return_home()
                except BattleError as error:
                    print(f"[SideStory] 返回主页失败：{error}")
                if not returned:
                    print("[SideStory] 收尾时未能确认主页")
        return succeeded and returned and not context.tasker.stopping
