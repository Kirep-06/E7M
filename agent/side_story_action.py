import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from battle_common import (
    BattleError,
    BattleOptions,
    BattleSession,
    BattleStopped,
    RepeatedBattle,
    bool_param,
    parse_strict_param,
)


DIFFICULTIES = {
    "normal": "普通",
    "hard": "困难",
    "hell": "地狱",
}
PARAMETERS = {
    "mode", "difficulty", "max_runs", "refill_mode",
    "stop_on_full_bag", "pet_repeat", "return_only",
}
START_NODE = "OCR_SideStoryStart"
RETRY_NODE = "OCR_BattleRetry"
QUICK_PROGRESS_NODE = "OCR_SideStoryQuickBattleRunning"
MAP_NODES = (
    "OCR_SideStoryEpilogueTitle", "OCR_SideStoryAdventureHeader",
    "OCR_SideStoryHeader", "OCR_SideStoryStagePanel",
)


def parse_options(raw_param):
    param = parse_strict_param(raw_param)
    unknown = param.keys() - PARAMETERS
    if unknown:
        raise ValueError(f"不支持的支线参数：{', '.join(sorted(map(str, unknown)))}")

    mode = param.get("mode", "epilogue")
    if not isinstance(mode, str) or mode not in ("epilogue", "current"):
        raise ValueError("mode 必须为 epilogue 或 current")

    difficulty = param.get("difficulty", "auto")
    if not isinstance(difficulty, str) or (
        difficulty != "auto" and difficulty not in DIFFICULTIES
    ):
        raise ValueError("difficulty 必须为 normal、hard、hell 或 auto")

    if not isinstance(param.get("refill_mode", "none"), str):
        raise ValueError("refill_mode 必须为 none、leif 或 skystone")

    options = BattleOptions.from_param(param)
    return_only = bool_param(param.get("return_only", False), "return_only")
    return mode, difficulty, options, return_only


def recognized_text(result):
    if result is None:
        return ""
    return getattr(result.best_result, "text", "").strip()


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
        self.waiting_old_settlement = False
        self.transition_at = 0.0
        self.transition_hits = 0
        self.prepare_confirm_sent = False
        self.launch_deadline = 0.0

    def click_result(self, image, result, dy=0):
        if result is None or result.box is None:
            return False
        self.screen.click_box(image, result.box, dy=dy)
        return True

    def recognize(self, node, image, override=None):
        result = super().recognize(node, image, override)
        if result is None and node == "OCR_BattleClearBanner" and override is None:
            return super().recognize("OCR_SideStoryClearBanner", image)
        return result

    def click(self, node, image):
        if node == START_NODE:
            start = self.preparation.validate_launch(image)
            if start is None or start.box is None:
                return False
        if node in (START_NODE, RETRY_NODE):
            self.reset_transition()
            self.launch_pending = True
            self.waiting_old_settlement = node == RETRY_NODE
            self.launch_deadline = time.monotonic() + 45
        if node == START_NODE:
            return self.click_result(image, start)
        return super().click(node, image)

    def resource_blocker(self, image):
        for node in (
            "OCR_BattleSpendDialog",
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
        now = time.monotonic()
        if now - self.transition_at < 0.75:
            return
        if self.transition_hits >= 8:
            raise BattleError("剧情或准备战斗确认反复出现")
        if self.click(button, image):
            self.transition_at = now
            self.transition_hits += 1

    def frame(self, *expected):
        handling_launch = self.launch_pending and self.pending is not None and self.pending.kind == "开战"
        if handling_launch:
            if time.monotonic() >= self.launch_deadline:
                raise BattleError("支线开战后未能核实新战斗")
            expected += ("Find_SideStoryBattleStarted", "OCR_SideStoryPreparePrompt", "OCR_SideStorySkipPrompt")
        image = super().frame(*expected)
        if image is None or not handling_launch:
            return image

        if self.waiting_old_settlement:
            # 保留旧结算帧供公共流程处理缺体、满包及关闭后的重试。
            if self.recognize("OCR_BattleSettlement", image):
                return image
            self.waiting_old_settlement = False

        button = self.transition_button(image, launched=True, allow_prepare=True)
        if button is None or button == "OCR_SideStorySkip":
            if self.recognize("Find_SideStoryBattleStarted", image):
                self.launch_pending = False
                return image
        if button is not None:
            if self.resource_blocker(image):
                return image
            if button == "OCR_SideStoryPrepareConfirm":
                if not self.prepare_confirm_sent:
                    confirm = self.recognize(button, image)
                    if confirm is not None and confirm.box is not None and self.pending is not None:
                        self.prepare_confirm_sent = True
                        try:
                            self.screen.click_box(image, confirm.box)
                        except BattleError as error:
                            self.pending.evidence["发送失败"] = str(error)
                            self.pending.evidence["发送成功"] = False
            else:
                self.advance_transition(image, button)
            return None
        return image


class SideStoryPreparation:
    def __init__(self, session, mode, difficulty, options):
        self.ui = session
        self.mode = mode
        self.difficulty = DIFFICULTIES.get(difficulty)
        self.options = options
        self.stage = None
        self.identity = None
        self.difficulty_pattern = None
        if self.difficulty:
            self.difficulty_pattern = (
                rf"^(?:(?:当前)?难度\s*[:：]?\s*)?{self.difficulty}(?:难度|级)?$"
            )

    def _match(self, node, image, expected):
        return self.ui.recognize(node, image, {
            node: {"recognition": {"type": "OCR", "param": {"expected": expected}}}
        })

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
        if self.stage is not None and stage != self.stage:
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

    def _selected_difficulty(self, image):
        return self.difficulty_pattern is None or self._match(
            "OCR_SideStoryDifficultyControl", image, self.difficulty_pattern
        ) is not None

    def validate_launch(self, image):
        if self.ui.resource_blocker(image):
            raise BattleError("开战前出现资源弹窗")
        if self.ui.recognize("OCR_SideStoryDifficultyPickerTitle", image):
            raise BattleError("开战前难度选择弹窗仍未关闭")
        if self.ui.recognize("OCR_SideStoryPreparePrompt", image) or self.ui.recognize(
            "OCR_SideStorySkipPrompt", image
        ):
            raise BattleError("开战前仍有剧情或准备战斗弹窗")
        if not self.ui.recognize("OCR_SideStoryPrepTitle", image):
            raise BattleError("开战前已离开准备战斗页")
        self._preparation_target(image)
        if not self._selected_difficulty(image):
            raise BattleError(f"开战前无法确认已选中{self.difficulty}难度")
        return self.ui.recognize(START_NODE, image)

    def _click(self, node, image, dy=0):
        return self.ui.click_result(image, self.ui.recognize(node, image), dy=dy)

    def _navigate(self, image, home):
        if home:
            return (
                self._click("OCR_SideStoryHomeAdventure", image)
                or self._click("OCR_SideStoryShortcut", image)
                or self._click("OCR_SideStoryHomeBattle", image)
            )
        if self.ui.recognize("OCR_SideStoryHeader", image):
            return self._click("OCR_SideStoryEpilogueEntry", image)
        if self.ui.recognize("OCR_SideStoryBattleMenu", image):
            return self._click("OCR_SideStoryBattleMenuEntry", image, dy=80)
        if self.ui.recognize("OCR_SideStoryAdventureHeader", image):
            return (
                self._click("OCR_SideStoryPrepareButton", image)
                or self._click("OCR_SideStoryShortcut", image)
                or self._click("OCR_SideStoryEpilogueEntry", image)
            )
        return False

    def _open_map_stage(self, image, epilogue_map):
        prepare = self.ui.recognize("OCR_SideStoryPrepareButton", image)
        if prepare is None:
            return False

        if self.identity is None:
            if not epilogue_map:
                return False
        else:
            identity = self._identity(image)
            if identity != self.identity and not (
                epilogue_map and self.identity == "后记" and not identity
            ):
                raise BattleError("结算后无法确认原支线或冒险地图")

        if self.ui.click_result(image, prepare):
            return True
        return False

    def _select_difficulty(self, image):
        result = self._match(
            "OCR_SideStoryDifficultyOption",
            image,
            rf"^{self.difficulty}(?:难度|级)?$",
        )
        if not self.ui.click_result(image, result):
            raise BattleError(f"难度选择界面未找到{self.difficulty}")

    def prepare(self):
        self.ui.reset_transition()
        last_click = 0.0
        actions = 0
        bag_dismissed = False
        bag_clear_frames = 0
        difficulty_opened = False
        difficulty_chosen = False
        opening_stage = False
        current_transition_until = 0.0
        navigated = False

        for image in self.ui.frames(40, interval=0.18, expected=(
            QUICK_PROGRESS_NODE, "OCR_SideStoryPrepTitle", "OCR_SideStoryDifficultyPickerTitle",
            "HomeFlag", *MAP_NODES, "OCR_SideStoryBattleMenu",
            "OCR_SideStoryPreparePrompt", "OCR_SideStorySkipPrompt",
        )):
            self.ui.check_stopping()
            if self.ui.recognize(QUICK_PROGRESS_NODE, image):
                self.ui.quick_battle_detected = True
                raise BattleError("当前正在进行快速战斗，请等待完成或关闭后再运行")
            prep_title = self.ui.recognize("OCR_SideStoryPrepTitle", image)
            if (prep_title and self.ui.recognize("OCR_SideStoryQuickBattle", image)
                    and not self.ui.recognize(START_NODE, image)):
                self.ui.quick_battle_detected = True
                raise BattleError("当前处于快速战斗模式，请先手动切换为普通战斗后再运行")
            now = time.monotonic()
            blocker = self.ui.resource_blocker(image)
            if blocker == "OCR_BattleSpendDialog":
                raise BattleError("准备阶段出现消费确认弹窗")
            if blocker == "OCR_BattleStaminaPopup":
                raise BattleStopped("准备阶段体力不足，停止连刷")
            if blocker == "OCR_BattleBagFull":
                if self.options.stop_on_full_bag:
                    raise BattleStopped("准备阶段背包已满，停止连刷")
                if not bag_dismissed:
                    if not self._click("OCR_BattleBagDismiss", image):
                        raise BattleStopped("准备阶段背包已满，找不到安全关闭按钮")
                    bag_dismissed = True
                    last_click = now
                elif now - last_click >= 3.5:
                    raise BattleStopped("准备阶段背包弹窗未能关闭")
                bag_clear_frames = 0
                continue
            if bag_dismissed and bag_clear_frames < 2:
                bag_clear_frames += 1
                if bag_clear_frames < 2:
                    continue

            if now - last_click < 0.40:
                continue

            if difficulty_opened and self.ui.recognize(
                "OCR_SideStoryDifficultyPickerTitle", image
            ):
                if not difficulty_chosen:
                    self._select_difficulty(image)
                    difficulty_chosen = True
                    last_click = now
                continue

            if opening_stage or navigated:
                button = self.ui.transition_button(
                    image, launched=False, allow_prepare=opening_stage
                )
                if button is not None:
                    self.ui.advance_transition(image, button)
                    continue

            if prep_title:
                if self.ui.recognize("OCR_SideStorySelectTeam", image):
                    if self.difficulty and not difficulty_chosen:
                        diff_btn = self._match(
                            "OCR_SideStoryRegionDiff",
                            image,
                            rf"^{self.difficulty}(?:难度|级)?$",
                        )
                        if diff_btn is not None and self.ui.click_result(image, diff_btn):
                            difficulty_chosen = True
                            last_click = now
                            continue
                    if self._click("OCR_SideStorySelectTeam", image):
                        navigated = True
                        last_click = now
                        if opening_stage:
                            current_transition_until = now + 6.0
                    continue
                identity, stage = self._preparation_target(image)
                if self.ui.recognize(START_NODE, image) is None:
                    continue
                if self._selected_difficulty(image):
                    self.identity = identity
                    self.stage = stage
                    return image
                if not difficulty_opened and self._click("OCR_SideStoryDifficultyControl", image):
                    difficulty_opened = True
                    last_click = now
                continue

            home = self.ui.recognize("HomeFlag", image)
            if self.mode == "current" and self.stage is None:
                if opening_stage:
                    if now >= current_transition_until:
                        raise BattleError("点击准备战斗后未能确认已进入准备战斗页")
                    continue
                if (not home and self.ui.recognize("OCR_SideStoryPrepareButton", image)
                        and any(self.ui.recognize(node, image) for node in MAP_NODES)
                        and self._click("OCR_SideStoryPrepareButton", image)):
                    opening_stage = navigated = True
                    current_transition_until = now + 6.0
                    last_click = now
                    continue
                raise BattleError("current 模式要求先打开可识别的支线或冒险准备战斗页")

            if home and (self.stage is not None or navigated):
                raise BattleError("已返回主页，无法确认仍在原关卡")

            epilogue_map = not home and self.ui.recognize("OCR_SideStoryEpilogueTitle", image)
            if self.stage is not None or epilogue_map:
                opening_stage = self._open_map_stage(image, epilogue_map) or opening_stage
                clicked = opening_stage and self.stage is not None
                if not opening_stage and epilogue_map:
                    clicked = self._click("OCR_SideStoryFirstStage", image)
                elif opening_stage:
                    # 进入队伍页期间继续核对新帧，避免重复点同一地图按钮。
                    if last_click and now - last_click < 1.2:
                        continue
            else:
                clicked = self._navigate(image, home)

            if clicked:
                navigated = True
                actions += 1
                last_click = now
                if actions >= 14:
                    raise BattleError("导航多次操作后仍未到达准备战斗页")

        if bag_dismissed and bag_clear_frames < 2:
            raise BattleStopped("准备阶段无法确认背包弹窗已关闭")
        if self.difficulty and difficulty_opened:
            raise BattleError(f"未能确认已选中{self.difficulty}难度")
        raise BattleError("未能确认原关卡的准备战斗页及开战按钮")


@AgentServer.custom_action("side_story_core")
class SideStoryCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        session = SideStorySession(context)
        succeeded = False
        returned = False
        try:
            session.check_stopping()
            mode, difficulty, options, return_only = parse_options(argv.custom_action_param)
            if not return_only:
                preparation = SideStoryPreparation(session, mode, difficulty, options)
                session.preparation = preparation
                RepeatedBattle(session, options).run(
                    preparation.prepare, START_NODE, "OCR_SideStoryReturned"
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
