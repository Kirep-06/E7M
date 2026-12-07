import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from auto_battle import AutoBattleGuard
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
from weak_net import NAVIGATION_MAX_AGE, ActionOutcome, OperationStatus


RIFT_CONFIG_NODES = (
    "RiftDifficultyConfig",
    "RiftMaxRunsConfig",
    "RiftRefillModeConfig",
    "RiftFullBagConfig",
)


RIFT_PARAMS = {"difficulty", "max_runs", "refill_mode", "stop_on_full_bag", "return_only"}
RIFT_DIFFICULTIES = {
    "intermediate": "中级",
    "advanced": "上级",
    "hell": "地狱级",
}


class RiftPowerWarningError(BattleError):
    """开战后弹出敌方战斗力过高的战斗指南警告。"""


class RiftSession(BattleSession):
    exit_back_nodes = ("Find_CommonBackArrow", "OCR_RiftLobby", "OCR_RiftPrepTitle", "OCR_RiftResume",
                       "OCR_RiftBattleMenu", "Find_BattlePauseIcon")

    def __init__(self, context: Context):
        super().__init__(context)
        self._image = None
        self._rift_matches = {}

    def recognize(self, node, image, override=None):
        self.check_stopping()
        if not self.screen.is_current(image):
            return None
        if override is not None:
            return super().recognize(node, image, override)
        if image is not self._image:
            self._image = image
            self._rift_matches.clear()
        if node not in self._rift_matches:
            self._rift_matches[node] = self._recognize_rift(node, image)
        return self._rift_matches[node]

    def _recognize_rift(self, node, image):
        if node == "OCR_BattleRetry":
            button = self.recognize("OCR_RiftRetryButton", image)
            if button and (
                self.recognize("OCR_BattleResultTitle", image)
                or self.recognize("OCR_RiftCompleteTitle", image)
                or super().recognize("OCR_BattleGoLobby", image)
            ):
                return button
        elif node == "OCR_BattleGoLobby":
            button = super().recognize(node, image)
            if button and (
                self.recognize("OCR_BattleResultTitle", image)
                or self.recognize("OCR_RiftCompleteTitle", image)
                or self.recognize("OCR_RiftRetryButton", image)
            ):
                return button
        elif node == "OCR_BattleResultConfirm":
            if self.recognize("OCR_BattleResultTitle", image):
                return super().recognize(node, image) or self.recognize("OCR_RiftResultContinue", image)
        elif node == "OCR_BattleSettlement":
            return self.recognize("OCR_BattleResultConfirm", image)
        elif node == "OCR_RiftRetryButton":
            return super().recognize("OCR_BattleRetry", image) or self.recognize("OCR_RiftResultRetry", image)
        else:
            return super().recognize(node, image)
        return None

    def check_rift_access(self, image):
        if self.recognize("OCR_RiftSeasonClosed", image):
            raise BattleError("龟裂赛季尚未开放或已结束")
        if self.recognize("OCR_RiftSetupRequired", image):
            raise BattleError("请先在龟裂界面选择控能或核心")

    def has_refill_dialog(self, image):
        return bool(self.recognize("OCR_BattleStaminaPopup", image))

    def dispatch_click(self, node, image, *, allowed=None, refresh=False, dy=0):
        if node in (
            "OCR_RiftEnterPrep",
            "OCR_RiftTeamStart",
            "OCR_RiftReady",
            "OCR_RiftResume",
            "OCR_BattleRetry",
            "OCR_BattleExitConfirm",
        ):
            def blocked(check):
                return (self.has_refill_dialog(check)
                        or (node != "OCR_BattleExitConfirm" and self.recognize("OCR_BattleBagFull", check)))

            if not refresh and blocked(image):
                raise BattleError("资源不足弹窗或背包弹窗遮挡龟裂界面，无法确认当前操作")
            original_allowed = allowed
            allowed = lambda check: not blocked(check) and (original_allowed is None or original_allowed(check))
        return super().dispatch_click(node, image, allowed=allowed, refresh=refresh, dy=dy)

    def _exit_dialog(self, image):
        if self.recognize("OCR_BattlePowerWarning", image):
            return "OCR_BattlePowerWarning", "OCR_BattlePopupCancel"
        if self.has_refill_dialog(image) or self.recognize("OCR_BattleBagFull", image):
            return super()._exit_dialog(image)
        # 导航页只检查可能覆盖菜单的弹窗，无需遍历战斗结算按钮。
        if self.recognize("Find_CommonBackArrow", image) and self.recognize("OCR_RiftExitMenuTitle", image):
            for dialog, button in (("OCR_AccountRankUp", "OCR_AccountRankUp"),
                                   ("OCR_BattleExitPopup", "OCR_BattleExitConfirm")):
                if self.recognize(dialog, image):
                    return dialog, button
            return None
        if self.recognize("OCR_RiftResume", image):
            return None
        return super()._exit_dialog(image)


class RiftPreparation:
    def __init__(self, session: RiftSession, difficulty: str = "地狱级"):
        self.ui = session
        self.difficulty = difficulty

    def _click_difficulty(self, image):
        def difficulty(check):
            return self.ui.recognize(
                "OCR_RiftDifficulty", check,
                {"OCR_RiftDifficulty": {"recognition": {"type": "OCR", "param": {"expected": f"^{self.difficulty}$"}}}},
            )

        return self.ui.sent(self.ui.dispatch_result(
            image, difficulty(image), difficulty,
            max_age=NAVIGATION_MAX_AGE,
        ))

    def prepare(self):
        opened_at = None
        for image in self.ui.frames(12, interval=0.25, expected=(
            "OCR_RiftLobby", "OCR_RiftTeamStart", "OCR_RiftSeasonClosed", "OCR_RiftSetupRequired",
        )):
            self.ui.check_stopping()
            if self.ui.recognize("OCR_RiftReady", image):
                return image
            if opened_at is not None:
                # 已从龟裂大厅点击入口，允许队伍页只显示通用标题。
                if self.ui.recognize("OCR_RiftTeamStart", image):
                    return image
            elif self.ui.recognize("OCR_RiftLobby", image):
                if self._click_difficulty(image) or self.ui.click("OCR_RiftEnterPrep", image):
                    opened_at = self.ui.clock()
                    self.ui.sleep(0.25)
                    continue
            if self.ui.recognize("HomeFlag", image):
                raise BattleError("龟裂准备期间已返回主页")
            if self.ui.has_refill_dialog(image):
                raise BattleStopped("体力弹窗遮挡龟裂入口，停止连刷")
            self.ui.check_rift_access(image)
            if opened_at is not None and image.captured_at - opened_at >= 6:
                break

        if opened_at is not None:
            raise BattleError("点击龟裂入口后未进入队伍准备页，请检查赛季及控能、核心设置")
        raise BattleError("未找到可进入的龟裂战斗入口或已确认的龟裂队伍准备页")


class RiftRepeatedBattle(RepeatedBattle):
    round_timeout_per_run = 600
    resume_extend_seconds = 600
    max_resume_extensions = 2

    def _step_auto_battle(self, guard, frame, *, battle_ready, battle_ending):
        # 仅在可能触发自动按钮时核对奖励遮罩。
        if (battle_ready and not battle_ending and not guard.confirmed_on
                and self.ui.recognize("Find_BattleAutoOff", frame)):
            battle_ending = bool(self.ui.recognize("OCR_RiftRewardTap", frame)
                                 or self.ui.recognize("OCR_BattleClearBanner", frame))
        super()._step_auto_battle(guard, frame, battle_ready=battle_ready, battle_ending=battle_ending)

    def _refill_launch_ready(self, image, launch_node):
        return (super()._refill_launch_ready(image, launch_node)
                or (launch_node == "OCR_BattleRetry" and self.ui.recognize("OCR_RiftReady", image)))

    def _wait_round(self, launch_node, returned_node):
        # 沿用底座的计数逻辑，在单轮内跟踪龟裂特有的开战与结算转换。
        self._returned_from_result = False
        retry_launch = launch_node == "OCR_BattleRetry"
        in_battle = False
        auto_battle = AutoBattleGuard()
        refilled = False
        bag_dismissed = False
        pending_launch = False
        launch_candidate = None
        launch_frames = 0
        resume_field_frames = 0
        settlement_seen = False
        reward_confirm_at = None
        prompt_clicks = {}
        started_at = time.monotonic()
        launch_deadline = started_at + 45
        base_timeout = 45 + self.round_timeout_per_run
        hard_timeout = base_timeout + self.resume_extend_seconds * self.max_resume_extensions
        round_deadline = started_at + base_timeout
        hard_deadline = started_at + hard_timeout

        expected = ("Find_BattlePauseIcon", "Find_BattleInProgress",
                    "OCR_BattleSettlement", "OCR_RiftReady",
                    "OCR_RiftResume", "OCR_BattlePowerWarning", "OCR_BattleStaminaPopup",
                    "OCR_BattleBagFull", "OCR_AccountRankUp")

        def phase_interval():
            return 1.0 if in_battle and self.ui.pending is None and not settlement_seen else 0.35

        def phase_expected():
            if settlement_seen:
                return ("OCR_BattleSettlement", "OCR_RiftReturned", "OCR_AccountRankUp")
            if in_battle and self.ui.pending is None:
                return ("Find_BattlePauseIcon", "Find_BattleFieldIcon", "OCR_BattleGoLobby")
            return expected

        last_blocker_check = float("-inf")
        had_pause = False
        for image in self.ui.frames(hard_timeout, interval=phase_interval, expected=phase_expected):
            self.ui.check_stopping()
            now = time.monotonic()
            if now >= round_deadline:
                break
            pause_visible = self.ui.recognize("Find_BattlePauseIcon", image)
            pause_lost = had_pause and not pause_visible
            had_pause = bool(pause_visible)
            stable = in_battle and self.ui.pending is None and not settlement_seen
            icon = bool(pause_visible or self.ui.recognize("Find_BattleFieldIcon", image))
            patrol_interval = self.blocker_check_seconds if pause_visible else self.field_check_seconds
            if stable and not pause_lost and now - last_blocker_check < patrol_interval and (
                icon or not self.ui.recognize("OCR_BattleGoLobby", image)
            ):
                self._step_auto_battle(auto_battle, image, battle_ready=icon, battle_ending=False)
                continue

            last_blocker_check = now
            if stable and self.ui.recover_masked_disconnect(image):
                continue
            if not settlement_seen and (not stable or not pause_visible) and self.ui.recognize("HomeFlag", image):
                raise BattleError("战斗中已返回主页，场次无法核对")
            if (not in_battle or self.ui.pending is not None) and now >= launch_deadline:
                self._check_launch_debit(image)
                raise BattleError("龟裂开战后未看到新战斗或结算")

            if not in_battle and self.ui.recognize("OCR_BattlePowerWarning", image):
                self._launch_blocked(image, "敌方战斗力过高")
                self._close_round_popup(image, "OCR_BattlePowerWarning", "OCR_BattlePopupCancel")
                raise RiftPowerWarningError("敌方战斗力过高（触发战斗指南警告），终止异界之隙任务")

            if not settlement_seen and self.ui.recognize("OCR_BattleBagFull", image):
                self._launch_blocked(image, "背包已满")
                dismissed = not bag_dismissed and self._close_round_popup(
                    image, "OCR_BattleBagFull", "OCR_BattleBagDismiss",
                )
                if self.options.stop_on_full_bag or not dismissed:
                    raise BattleStopped("装备或英雄背包已满")
                bag_dismissed = True
                pending_launch = not in_battle
                launch_candidate = None
                launch_frames = 0
                continue

            if not settlement_seen and self.ui.recognize("OCR_BattleStaminaPopup", image):
                before_stamina = self._launch_blocked(image, "资源不足")
                if in_battle or refilled or self.options.refill_mode == "none":
                    self._close_round_popup(image, "OCR_BattleStaminaPopup", "OCR_BattlePopupCancel")
                    raise BattleStopped("行动力或光谱核心不足，停止连刷")
                entered_battle = self._refill(image, launch_node, before_stamina)
                if entered_battle is None:
                    continue
                refilled = True
                pending_launch = not entered_battle
                if entered_battle:
                    in_battle = True
                launch_candidate = None
                launch_frames = 0
                launch_deadline = time.monotonic() + 45
                continue

            if not in_battle:
                self.ui.check_rift_access(image)

            # 已确认奖励后只在后续画面计数，准备页必须带龟裂标识。
            if reward_confirm_at is not None and self.ui.recognize("OCR_RiftReturned", image):
                self._returned_from_result = True
                return 1, image

            # 稳定战中间隔检查续打与暗化遮罩结算，兼顾底层暂停按钮仍可见的弹窗/奖励层。
            if reward_confirm_at is None and self.ui.recognize("OCR_RiftResume", image):
                settlement_seen = False
                resume_field_frames = 0
                operation = self.ui.pending
                if operation is None or (operation.target != "OCR_RiftResume"
                                         and operation.evidence.get("发送成功")):
                    self._resolve_pending(OperationStatus.CONFIRMED, "已进入龟裂续打界面")
                    if self._launch("OCR_RiftResume", image) is ActionOutcome.DEFERRED:
                        last_blocker_check = float("-inf")
                        continue
                    sent_at = self.ui.clock()
                    launch_deadline = sent_at + 45
                    round_deadline = min(hard_deadline, max(round_deadline, sent_at + self.resume_extend_seconds))
                    print("[Rift] 继续当前龟裂战斗")
                pending_launch = False
                launch_candidate = None
                launch_frames = 0
                continue

            if in_battle:
                if self.ui.recognize("OCR_RiftRewardTap", image):
                    settlement_seen = True
                    if self._click_round_prompt(image, "OCR_RiftRewardTap", prompt_clicks):
                        last_blocker_check = float("-inf")
                    continue
                # HUD 仍在时，需标题佐证，避免把底层按钮当作结算。
                result_layer = (not icon or self.ui.recognize("OCR_RiftCompleteTitle", image)
                                or self.ui.recognize("OCR_BattleResultTitle", image))
                if result_layer and (self.ui.recognize("OCR_BattleGoLobby", image)
                                     or self.ui.recognize("OCR_BattleRetry", image)):
                    self._resolve_pending(OperationStatus.CONFIRMED, "已进入战斗结算")
                    return 1, image
                if result_layer and self.ui.recognize("OCR_BattleResultConfirm", image):
                    settlement_seen = True
                    self._resolve_pending(OperationStatus.CONFIRMED, "已进入战斗结算")
                    if self._click_round_prompt(
                        image, "OCR_BattleResultConfirm", prompt_clicks, scene="OCR_BattleResultTitle",
                    ):
                        reward_confirm_at = time.monotonic()
                    continue
            if in_battle and self.ui.recognize("OCR_BattleClearBanner", image):
                settlement_seen = True
                self._click_round_prompt(image, "OCR_BattleClearBanner", prompt_clicks)
                continue
            if in_battle and self.ui.recognize("OCR_AccountRankUp", image):
                auto_battle.interrupt()
                self._click_rank_up(image, prompt_clicks)
                continue

            if stable:
                self._step_auto_battle(auto_battle, image, battle_ready=icon, battle_ending=False)
                continue

            candidate = None
            if not in_battle and retry_launch and (launch_node == "OCR_BattleRetry" or pending_launch):
                if self.ui.recognize("OCR_RiftReady", image):
                    candidate = "OCR_RiftReady"
            if candidate is None and pending_launch and self.ui.recognize(launch_node, image):
                candidate = launch_node

            if candidate is not None:
                launch_frames = launch_frames + 1 if candidate == launch_candidate else 1
                launch_candidate = candidate
                if launch_frames >= 2:
                    if self.ui.pending is not None:
                        operation = self.ui.pending
                        self._check_launch_debit(image)
                        if (operation.target != "OCR_BattleRetry" or candidate != "OCR_RiftReady"
                                or not operation.evidence.get("发送成功") or "扣体后" in operation.evidence
                                or self.ui.recognize("OCR_BattleRetry", image) or pause_visible):
                            continue
                        self._resolve_pending(OperationStatus.NOT_EXECUTED, "重试已进入龟裂队伍准备页")
                    if self._launch(candidate, image) is ActionOutcome.DEFERRED:
                        continue
                    launch_node = candidate
                    pending_launch = False
                    launch_candidate = None
                    launch_frames = 0
                    launch_deadline = time.monotonic() + 45
                continue

            launch_candidate = None
            launch_frames = 0
            # 奖励已推进时继续等结算目的页，避免将过场识别为新战斗。
            if settlement_seen:
                continue
            settled = False if pause_visible else self.ui.recognize("OCR_BattleSettlement", image)
            field = (not settled
                     and not (self.ui.pending and self.ui.recognize(launch_node, image))
                     and self.ui.battle_visible(image))
            if field:
                if self.ui.pending is not None and self.ui.pending.target == "OCR_RiftResume":
                    resume_field_frames += 1
                    if resume_field_frames < 2:
                        continue
                self._resolve_pending(OperationStatus.CONFIRMED, "已进入龟裂战斗")
                in_battle = True
                pending_launch = False
                self._step_auto_battle(auto_battle, image, battle_ready=True, battle_ending=settled)
            else:
                self._step_auto_battle(auto_battle, image, battle_ready=False, battle_ending=settled)
                resume_field_frames = 0
                self._sample_launch_debit(image, now)

        raise BattleError("等待龟裂战斗结算超时，场次无法核对")

    def _finish_settlement(self, returned_node):
        if self.completed < self.options.max_runs and not self._returned_from_result:
            super()._finish_settlement(returned_node)


@AgentServer.custom_action("rift_core")
class RiftCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        session = RiftSession(context)
        try:
            session.check_stopping()
            param = merge_config_attach(
                context, parse_strict_param(argv.custom_action_param), RIFT_CONFIG_NODES
            )
            unknown = param.keys() - RIFT_PARAMS
            if unknown:
                names = ", ".join(sorted(map(str, unknown)))
                raise ValueError(f"不支持的龟裂参数：{names}")
            return_only = bool_param(param.get("return_only", False), "return_only")
            if "refill_mode" in param and not isinstance(param["refill_mode"], str):
                raise ValueError("refill_mode 必须为 none、leif 或 skystone")
            raw_diff = param.get("difficulty", "hell")
            if not isinstance(raw_diff, str) or raw_diff.strip().lower() not in RIFT_DIFFICULTIES:
                raise ValueError("difficulty 必须为 intermediate、advanced 或 hell")
            difficulty = RIFT_DIFFICULTIES[raw_diff.strip().lower()]
            options = BattleOptions.from_param(param)
        except (BattleError, ValueError) as error:
            print(f"[Rift] {error}")
            return False

        succeeded = False
        returned = False
        try:
            if not return_only:
                preparation = RiftPreparation(session, difficulty)
                print(f"[Rift] 开始异界之隙连刷（{difficulty}），最多 {options.max_runs} 场")
                RiftRepeatedBattle(session, options).run(
                    preparation.prepare, "OCR_RiftTeamStart", "OCR_RiftReturned"
                )
            succeeded = True
        except BattleStopped as error:
            print(f"[Rift] {error}")
            succeeded = True
        except RiftPowerWarningError as error:
            print(f"[Rift] {error}")
            if hasattr(context, "override_pipeline"):
                context.override_pipeline({"RiftRun": {"on_error": ["RiftPowerInsufficientFailed"]}})
        except BattleError as error:
            print(f"[Rift] {error}")
        finally:
            if session.can_return_home:
                try:
                    returned = session.return_home()
                except BattleError as error:
                    print(f"[Rift] 返回主页失败：{error}")
                if not returned and not context.tasker.stopping:
                    print("[Rift] 收尾时未能确认主页")

        return succeeded and returned and not context.tasker.stopping
