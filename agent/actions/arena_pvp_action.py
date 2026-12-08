from dataclasses import dataclass

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent.core.agent_common import KEY_BACK, parse_strict_param
from agent.actions.auto_battle import AutoBattleGuard
from agent.domains.battle_common import (
    BattleError, BattleReturnedHome, BattleSession, BattleStopped,
    bool_param, int_param, merge_config_attach,
)
from agent.core.weak_net import ActionOutcome, RecoveryStatus


ARENA_PVP_CONFIG_NODES = (
    "ArenaPvpNumericConfig",
    "ArenaPvpBuyFlagConfig",
)


@dataclass(frozen=True)
class ArenaPvpOptions:
    max_runs: int
    buy_flag_with_friendship: bool
    max_refreshes: int
    max_losses: int

    @classmethod
    def from_param(cls, raw_param):
        param = parse_strict_param(raw_param)
        unknown = param.keys() - cls.__dataclass_fields__.keys()
        if unknown:
            raise ValueError(f"不支持的玩家对战参数：{', '.join(sorted(unknown))}")
        return cls(
            int_param(param.get("max_runs", 1), "max_runs", 0),
            bool_param(param.get("buy_flag_with_friendship", True), "buy_flag_with_friendship"),
            int_param(param.get("max_refreshes", 2), "max_refreshes", 0),
            int_param(param.get("max_losses", 2), "max_losses", 1),
        )


class ArenaPvpSession(BattleSession):
    recovery_miss_seconds = 0
    ACTIVE_PHASES = ("launch", "purchase", "equip", "purchase_equip", "field")
    FIELD_NODES = ("Find_BattlePauseIcon", "Find_BattleInProgress", "Find_InBattleIcon")
    FLAG_POPUPS = ("ArenaPvpFlagLimit", "ArenaPvpFlagOffer")
    BATTLE_POPUPS = (*FLAG_POPUPS, "ArenaPvpEquipPopup")
    ARENA_POPUPS = ("ArenaPvpRankPopup", *BATTLE_POPUPS)
    FRIENDSHIP_SHORTAGE = "OCR_ArenaPvpFriendshipShortage"
    INPUT_POPUPS = (*ARENA_POPUPS, FRIENDSHIP_SHORTAGE, "OCR_BattleNetworkPopup")
    SHORTAGE_PHASES = ("launch", "purchase")

    def __init__(self, context, options, *, clock=None):
        super().__init__(context, clock=clock)
        self.options = options
        self.completed = 0
        self.losses = 0
        self.loss_refresh_pending = False
        self.refreshes = 0
        self.uncertain_runs = 0
        self.purchase_sent = False
        self.refresh_pending_until = 0.0
        self.next_click = 0.0
        self.next_field_probe = 0.0
        self.auto_battle = AutoBattleGuard()
        self.home_confirmed = False
        self.result_exit_sent = False
        self.navigation_click = None
        self.opponent_selected = False
        self.ui_clicks = {}
        self.phase = None
        self.list_frames = 0
        self.set_phase("navigate")

    def set_phase(self, phase):
        if self.phase != phase:
            challenge = self.ui_clicks.get("challenge")
            result = self.ui_clicks.get("result")
            self.ui_clicks.clear()
            if phase == "prepare" and challenge is not None:
                self.ui_clicks["challenge"] = challenge
            if phase == "settlement" and result is not None:
                self.ui_clicks["result"] = result
        self.phase = phase
        self.deadline = self.clock() + (300 if phase == "field" else 18)
        self.list_frames = 0

    def expected_nodes(self):
        if self.phase == "navigate":
            return ("HomeFlag", "ArenaPvpPlayerList", "ArenaPvpRankPopup", "OCR_ArenaPvpBattleMenu",
                    "OCR_ArenaPvpArenaTitle", "ArenaPvpNormalEntry")
        if self.phase == "refresh":
            return ("OCR_ArenaPvpRefreshCooldown",)
        if self.phase == "list":
            return ("ArenaPvpPlayerList",)
        if self.phase == "prepare":
            return (*self.BATTLE_POPUPS, "ArenaPvpStart", "ArenaPvpPlayerList", "ArenaPvpRankPopup")
        if self.phase == "settlement":
            returned = ("ArenaPvpRankPopup", "ArenaPvpPlayerList")
            if self.result_exit_sent:
                return (*returned, "OCR_ArenaPvpOutcome", "OCR_ArenaPvpArenaTitle")
            return ("OCR_ArenaPvpOutcome", *returned)
        if self.phase == "field":
            return (*self.FIELD_NODES, *self.BATTLE_POPUPS, "OCR_ArenaPvpOutcome")
        popups = self.FLAG_POPUPS if self.phase in ("equip", "purchase_equip") else self.BATTLE_POPUPS
        shortage = (self.FRIENDSHIP_SHORTAGE,) if self.phase in self.SHORTAGE_PHASES else ()
        if self.phase == "purchase":
            popups = tuple(node for node in popups if node != "ArenaPvpFlagOffer")
        return (*popups, *self.FIELD_NODES, *shortage, "OCR_ArenaPvpOutcome")

    def button_box(self, node, frame):
        result = self.recognize(node, frame)
        return result.box if result is not None else None

    def blocked(self, frame, popups=ARENA_POPUPS):
        return any(self.recognize(node, frame) for node in popups)

    def ui_click_due(self, step, cooldown, frame):
        clicks, last_click = self.ui_clicks.get(step, (0, float("-inf")))
        return clicks < 3 and frame.captured_at - last_click >= cooldown

    def click_ui(self, step, frame, *nodes, cooldown=1.2):
        if (not self.screen.is_current(frame) or not self.ui_click_due(step, cooldown, frame)
                or self.clock() < self.next_click):
            return ActionOutcome.DEFERRED
        for node in nodes:
            box = self.button_box(node, frame)
            if box is None:
                continue
            outcome = self.click_box(frame, box)
            if outcome is ActionOutcome.DISPATCHED:
                clicks, _ = self.ui_clicks.get(step, (0, 0))
                self.ui_clicks[step] = clicks + 1, self.clock()
            return outcome
        return ActionOutcome.DEFERRED

    def click_box(self, frame, box, *, reverify=None):
        self.check_stopping()
        if box is None or self.clock() < self.next_click:
            return ActionOutcome.DEFERRED
        outcome = self.screen.dispatch_box(frame, box, max_age=0.8 if reverify else None, reverify=reverify)
        if outcome is not ActionOutcome.DEFERRED:
            self.next_click = self.clock() + 0.35
        return outcome

    def return_home(self):
        if self.phase in ("launch", "purchase", "equip", "purchase_equip", "refresh"):
            return False
        return super().return_home()

    def _return_home(self):
        close_buttons = dict.fromkeys(self.FLAG_POPUPS, "ArenaPvpFlagCancel")
        close_buttons["ArenaPvpRankPopup"] = "ArenaPvpRankClose"
        if self.phase in self.SHORTAGE_PHASES:
            close_buttons[self.FRIENDSHIP_SHORTAGE] = "ArenaPvpFlagCancel"
        expected = (
            "HomeFlag", *close_buttons, "ArenaPvpStart", "ArenaPvpPlayerList",
            "ArenaPvpNormalEntry", "OCR_ArenaPvpArenaTitle", "OCR_ArenaPvpBattleMenu",
        )
        previous = None
        actions = 0
        for _ in range(8):
            self.check_stopping()
            for frame in self.frames(2, interval=0.15, expected=expected, allow_overrun=True):
                self.check_stopping()
                state = next((node for node in expected if self.recognize(node, frame)), "")
                if state == "HomeFlag":
                    return True
                # 动作发出后等待新层级，避免对过渡帧连续按返回。
                if previous is not None and (not state or state == previous):
                    continue
                if not state and self.recovery_gate.misses < self.recovery_gate.threshold:
                    continue
                if actions == 7:
                    return False
                button = close_buttons.get(state)
                if not state:
                    button = next(
                        (close for node, close in self.EXIT_DIALOGS if self.recognize(node, frame)), None,
                    )
                if button is not None:
                    outcome = self.click_box(frame, self.button_box(button, frame))
                else:
                    outcome = self.screen.dispatch_key(frame, "post_click_key", KEY_BACK)
                if outcome is ActionOutcome.DEFERRED:
                    continue
                actions += 1
                previous = state
                self.sleep(0.15)
                break
            else:
                previous = None
        return False

    def flag_cancel(self, frame):
        return self.click_ui("ArenaPvpFlagCancel", frame, "ArenaPvpFlagCancel", cooldown=0.6)

    def friendship_box(self, frame):
        box = self.button_box("ArenaPvpFlagBuy", frame)
        if box is not None and self.recognize(
            "OCR_ArenaPvpFriendshipOption", frame,
            {"OCR_ArenaPvpFriendshipOption": {
                "recognition": {"type": "OCR", "param": {"roi": list(box)}}
            }},
        ):
            return box
        return None

    def reverify_purchase(self, frame):
        if (self.phase == "launch" and self.options.buy_flag_with_friendship and not self.purchase_sent
                and self.recognize("ArenaPvpFlagOffer", frame) and not self.blocked(
                    frame, ("ArenaPvpFlagLimit", "ArenaPvpEquipPopup", "ArenaPvpRankPopup",
                            self.FRIENDSHIP_SHORTAGE, "OCR_BattleNetworkPopup"),
                )):
            return self.friendship_box(frame)
        return None

    def handle_popup(self, frame):
        if self.phase in ("navigate", "list", "prepare", "settlement") and self.recognize("ArenaPvpRankPopup", frame):
            self.step_auto_battle(frame, battle_ending=True)
            self.click_ui("ArenaPvpRankClose", frame, "ArenaPvpRankClose", cooldown=0.6)
            return True
        if self.phase not in ("prepare", *self.ACTIVE_PHASES):
            return False
        popup = next((node for node in self.BATTLE_POPUPS if self.recognize(node, frame)), None)
        if popup == "ArenaPvpFlagLimit" or (
            self.phase in self.SHORTAGE_PHASES and self.recognize(self.FRIENDSHIP_SHORTAGE, frame)
        ):
            self.step_auto_battle(frame, battle_ending=True)
            if self.flag_cancel(frame) is ActionOutcome.DEFERRED:
                return True
            self.set_phase("list")
            raise BattleStopped("友情点不足或旗帜购买次数已达上限")
        if popup == "ArenaPvpFlagOffer":
            self.step_auto_battle(frame, battle_ending=True)
            if self.phase in ("purchase", "purchase_equip"):
                return True
            if (
                not self.options.buy_flag_with_friendship
                or self.purchase_sent
                or self.phase != "launch"
            ):
                if self.flag_cancel(frame) is ActionOutcome.DEFERRED:
                    return True
                self.set_phase("list")
                raise BattleStopped("挑战旗帜耗尽")
            if self.recognize("ArenaPvpEquipPopup", frame):
                return True
            box = self.reverify_purchase(frame)
            if box is None:
                if self.flag_cancel(frame) is ActionOutcome.DEFERRED:
                    return True
                self.set_phase("list")
                raise BattleStopped("无法确认友情点购买选项")
            outcome = self.click_box(frame, box, reverify=self.reverify_purchase)
            if outcome is not ActionOutcome.DEFERRED:
                self.purchase_sent = True
                self.set_phase("purchase")
            return True
        if popup == "ArenaPvpEquipPopup":
            self.step_auto_battle(frame, battle_ending=True)
            if self.phase in ("launch", "purchase"):
                outcome = self.click_box(frame, self.button_box("ArenaPvpEquipContinue", frame))
                if outcome is not ActionOutcome.DEFERRED:
                    self.set_phase("purchase_equip" if self.phase == "purchase" else "equip")
            return True
        return False

    def settle(self, frame):
        if self.phase not in ("launch", "purchase", "equip", "purchase_equip", "field", "settlement"):
            return False
        if self.result_exit_sent and self.phase == "settlement" and self.player_list(frame):
            return False
        outcome = self.recognize("OCR_ArenaPvpOutcome", frame)
        if outcome is None:
            return False
        self.step_auto_battle(frame, battle_ending=True)
        if not self.ui_click_due("result", 1.2, frame):
            return True
        if self.phase == "settlement" and any(self.recognize(node, frame) for node in self.BATTLE_POPUPS):
            return True
        if self.phase != "settlement":
            title = getattr(outcome.best_result, "text", "").strip().upper()
            win = any(tok in title for tok in ("VICTORY", "WIN", "胜利"))
            lose = any(tok in title for tok in ("DEFEAT", "LOSE", "失败"))
            if not win and not lose:
                return True
        if self.click_ui(
            "result", frame, "ArenaPvpResultConfirm",
        ) is ActionOutcome.DEFERRED:
            return True
        self.result_exit_sent = True
        if self.phase != "settlement":
            self.completed += 1
            self.losses = 0 if win else self.losses + 1
            self.loss_refresh_pending = self.losses >= self.options.max_losses
            self.set_phase("settlement")
            print(f"[ArenaPvp] 已结算 {self.completed} 场，当前连败 {self.losses} 场")
        return True

    def navigate(self, frame):
        def can_switch(new):
            return (self.recognize("OCR_ArenaPvpArenaTitle", new)
                    and not self.recognize("OCR_ArenaPvpPlayerHeading", new)
                    and self.recognize("OCR_ArenaPvpPlayerSwitch", new))

        if self.recognize("HomeFlag", frame):
            if self.navigation_click in (None, "home") and self.click_ui(
                "home", frame, "OCR_ArenaPvpHomeEntry", "OCR_ArenaPvpHomeBattle",
            ) is ActionOutcome.DISPATCHED:
                self.navigation_click = "home"
        elif self.recognize("OCR_ArenaPvpBattleMenu", frame):
            if self.navigation_click in ("tab", "card"):
                if self.click_ui("card", frame, "OCR_ArenaPvpBattleCard") is ActionOutcome.DISPATCHED:
                    self.navigation_click = "card"
                elif self.navigation_click == "tab" and not self.recognize("OCR_ArenaPvpBattleCard", frame):
                    self.click_ui("tab", frame, "OCR_ArenaPvpNormalTab")
            elif self.click_ui("tab", frame, "OCR_ArenaPvpNormalTab") is ActionOutcome.DISPATCHED:
                self.navigation_click = "tab"
        elif can_switch(frame):
            if self.click_ui(
                "switch", frame, "OCR_ArenaPvpPlayerSwitch",
            ) is ActionOutcome.DISPATCHED:
                self.navigation_click = "switch"
        elif self.navigation_click != "switch" and self.click_ui(
            "normal", frame, "ArenaPvpNormalEntry",
        ) is ActionOutcome.DISPATCHED:
            self.navigation_click = "normal"

    def player_list(self, frame):
        return self.recognize("ArenaPvpPlayerList", frame) and not self.recognize("OCR_ArenaPvpNpcHeading", frame)

    def reverify_refresh(self, frame):
        if (self.refreshes < self.options.max_refreshes and self.player_list(frame)
                and not self.blocked(frame, self.INPUT_POPUPS)
                and not self.recognize("OCR_ArenaPvpRefreshCooldown", frame)):
            return self.button_box("OCR_ArenaPvpFreeRefresh", frame)
        return None

    def verify_refresh(self, frame):
        if self.player_list(frame) and self.recognize("OCR_ArenaPvpRefreshCooldown", frame):
            if self.loss_refresh_pending:
                self.losses = 0
            self.loss_refresh_pending = False
            self.set_phase("list")
            print(f"[ArenaPvp] 已确认免费刷新 {self.refreshes} 次")
        elif self.clock() >= self.refresh_pending_until:
            raise BattleStopped("免费刷新结果无法核对，已保留本次刷新额度")

    def play_from_list(self, frame):
        if self.completed + self.uncertain_runs >= self.options.max_runs:
            raise BattleStopped("已达场次上限")
        if self.opponent_selected:
            challenge = self.recognize("OCR_ArenaPvpChallengeBtn", frame)
            if challenge and self.click_ui(
                "challenge", frame, "OCR_ArenaPvpChallengeBtn",
            ) is ActionOutcome.DISPATCHED:
                self.opponent_selected = False
                self.result_exit_sent = False
                self.auto_battle.reset()
                self.set_phase("prepare")
            elif not challenge and "opponent" in self.ui_clicks and self.ui_click_due("opponent", 1.2, frame):
                self.click_ui("opponent", frame, "OCR_ArenaPvpOpponentBattle")
            return
        opponent = None if self.loss_refresh_pending else self.recognize("OCR_ArenaPvpOpponentBattle", frame)
        if opponent:
            if self.click_ui(
                "opponent", frame, "OCR_ArenaPvpOpponentBattle",
            ) is ActionOutcome.DISPATCHED:
                self.list_frames = 0
                self.opponent_selected = True
            return
        self.list_frames += 1
        empty = self.recognize("OCR_ArenaPvpEmpty", frame)
        if not self.loss_refresh_pending and self.list_frames < 3 and not empty:
            return
        if self.clock() < self.next_click:
            return
        cooldown = self.recognize("OCR_ArenaPvpRefreshCooldown", frame)
        free = self.recognize("OCR_ArenaPvpFreeRefresh", frame)
        if not cooldown and self.refreshes < self.options.max_refreshes and free is not None and free.box is not None:
            if self.blocked(frame):
                return
            outcome = self.click_box(frame, free.box, reverify=self.reverify_refresh)
            if outcome is ActionOutcome.DEFERRED:
                return
            self.refreshes += 1
            self.refresh_pending_until = self.clock() + 4
            self.set_phase("refresh")
            return
        if self.loss_refresh_pending or cooldown or empty or free or self.recognize("OCR_ArenaPvpPaidRefresh", frame):
            raise BattleStopped("已达连败上限或没有可挑战对手，可用免费刷新已用尽")

    def step_auto_battle(self, frame=None, *, battle_ready=False, battle_ending=False):
        self.auto_battle.step(
            frame.image if frame is not None else None,
            battle_ready=battle_ready, battle_ending=battle_ending,
            find_off_box=lambda _: self.button_box("Find_BattleAutoOff", frame),
            click_box=lambda box: self.click_box(frame, box),
            is_stopping=lambda: self.context.tasker.stopping,
            captured_at=frame.captured_at if frame is not None else None,
            clock=self.clock,
        )

    def probe_field(self, frame):
        now = self.clock()
        if now < max(self.next_field_probe, self.next_click):
            return
        self.next_field_probe = now + (0.8 if self.auto_battle.confirmed_on else 0.35)
        in_battle = any(self.recognize(node, frame) for node in self.FIELD_NODES)
        if in_battle and self.phase != "field":
            if self.recognize("ArenaPvpStart", frame):
                return
            self.set_phase("field")
        self.step_auto_battle(frame, battle_ready=in_battle)
        if self.auto_battle.confirmed_on:
            self.next_field_probe = now + 0.8

    def returned_home(self):
        self.step_auto_battle(battle_ending=True)
        if self.phase in self.ACTIVE_PHASES:
            self.uncertain_runs += 1
            print("[ArenaPvp] 已回主页，保留一个未核对场次额度")
        if self.phase in ("purchase", "purchase_equip", "refresh"):
            self.home_confirmed = True
            raise BattleError("已回主页，竞技场操作结果未核实，保留本次额度")
        if self.completed + self.uncertain_runs >= self.options.max_runs:
            self.home_confirmed = True
            return True
        self.navigation_click = None
        self.opponent_selected = False
        self.set_phase("navigate")
        return False

    def play(self):
        try:
            if self.options.max_runs:
                self._play()
        finally:
            self.step_auto_battle(battle_ending=True)

    def _play(self):
        next_overlay_check = 0.0
        while True:
            self.check_stopping()
            if self.clock() >= self.deadline:
                raise BattleError(f"等待竞技场界面超时（{self.phase}）")
            stable_phase = self.phase == "field"
            self.sleep(0.6 if stable_phase and self.auto_battle.confirmed_on else 0.2)
            try:
                frame = self.frame(*self.expected_nodes())
            except BattleReturnedHome:
                if self.returned_home():
                    return
                if self.recovery_gate.budget.exhausted:
                    raise BattleError("竞技场网络恢复预算耗尽")
                continue
            if frame is None:
                next_overlay_check = 0.0
                self.list_frames = 0
                self.step_auto_battle(battle_ending=True)
                if self.capture_misses == 0 and self.recovery_status == RecoveryStatus.RECOVERED_IN_PLACE:
                    if self.recovery_gate.budget.exhausted:
                        raise BattleError("竞技场网络恢复预算耗尽")
                    self.set_phase(self.phase)
                continue
            if stable_phase and self.recognize("Find_BattlePauseIcon", frame):
                now = self.clock()
                # 结算层可能保留暂停图标，命中结果后每帧核对确认按钮。
                if now >= next_overlay_check:
                    if self.settle(frame):
                        continue
                    next_overlay_check = now + 2.5
                self.probe_field(frame)
                continue
            next_overlay_check = 0.0
            if self.phase != "navigate" and self.recognize("HomeFlag", frame):
                if self.returned_home():
                    return
            elif self.phase == "refresh":
                self.verify_refresh(frame)
            elif self.handle_popup(frame) or self.settle(frame):
                continue
            elif self.phase != "prepare" and self.player_list(frame):
                if self.phase in self.ACTIVE_PHASES:
                    self.uncertain_runs += 1
                    if self.phase in ("launch", "equip", "field"):
                        self.set_phase("list")
                    raise BattleStopped("本次开战后直接回到玩家列表，保留一个未核对场次额度")
                if self.phase != "list":
                    self.set_phase("list")
                self.play_from_list(frame)
            elif self.phase == "navigate":
                self.navigate(frame)
            elif (self.phase == "settlement" and self.result_exit_sent
                  and self.recognize("OCR_ArenaPvpArenaTitle", frame)
                  and self.recognize("OCR_ArenaPvpPlayerSwitch", frame)):
                self.navigation_click = None
                self.set_phase("navigate")
                self.navigate(frame)
            elif self.phase == "prepare":
                start = self.recognize("ArenaPvpStart", frame)
                if start is not None and self.click_box(frame, start.box) is not ActionOutcome.DEFERRED:
                    self.set_phase("launch")
                    self.next_field_probe = self.clock() + 0.5
                elif (start is None and self.ui_click_due("challenge", 1.2, frame)
                      and self.player_list(frame)):
                    self.click_ui("challenge", frame, "OCR_ArenaPvpChallengeBtn")
            elif self.phase in self.ACTIVE_PHASES:
                self.probe_field(frame)
            else:
                self.list_frames = 0


@AgentServer.custom_action("arena_pvp_core")
class ArenaPvpCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        try:
            param = merge_config_attach(
                context, parse_strict_param(argv.custom_action_param), ARENA_PVP_CONFIG_NODES
            )
            options = ArenaPvpOptions.from_param(param)
        except ValueError as error:
            print(f"[ArenaPvp] {error}")
            return False

        session = ArenaPvpSession(context, options)
        succeeded = False
        returned = False
        try:
            session.play()
            succeeded = True
        except BattleStopped as error:
            print(f"[ArenaPvp] {error}")
            succeeded = True
        except BattleError as error:
            print(f"[ArenaPvp] {error}")
        finally:
            if not context.tasker.stopping:
                try:
                    returned = session.home_confirmed or session.return_home()
                except BattleError as error:
                    print(f"[ArenaPvp] 返回主页失败：{error}")
                if not returned:
                    print("[ArenaPvp] 收尾时未能确认主页")
        return succeeded and returned and not context.tasker.stopping
