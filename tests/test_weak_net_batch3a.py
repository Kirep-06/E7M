import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import jsonc
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.core import ClickBudget
from agent.core.agent_common import KEY_BACK, SafeReturnHome
from agent.actions import world_boss_action
from agent.domains.battle import session as battle_session
from agent.domains.battle import (
    BattleError,
    BattleOptions,
    BattleReturnedHome,
    BattleSession,
    BattleStopped,
    RepeatedBattle,
)
from agent.actions.hunt_action import HuntCore, HuntPreparation
from agent.actions.rift_action import RiftCore, RiftPowerWarningError, RiftRepeatedBattle, RiftSession
from agent.actions.side_story_action import SideStoryCore, SideStoryPreparation, SideStorySession
from agent.core.weak_net import ActionOutcome, FrameSession, OperationStatus, PendingOperation, RecoveryStatus


class BattleWeakNetworkTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.image = {}
        self.transitions = {}
        self.controller = Mock()
        self.context = SimpleNamespace(
            tasker=SimpleNamespace(controller=self.controller, stopping=False),
            run_recognition=Mock(side_effect=self.recognize),
        )
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = lambda: self.image
        self.controller.post_click.side_effect = self.click
        for name, callback in (("monotonic", lambda: self.now), ("sleep", self.advance)):
            patcher = patch.object(battle_session.time, name, side_effect=callback)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.probe = Mock(return_value=RecoveryStatus.OK)
        patcher = patch.object(battle_session, "recover_battle_network", self.probe)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ui = BattleSession(self.context)

    def advance(self, seconds):
        self.now += seconds

    @staticmethod
    def recognize(node, image, override=None):
        if override is None:
            value = image.get(node)
        else:
            expected = override[node]["recognition"]["param"]["expected"]
            value = next((label for label in image.get("readings", ()) if re.fullmatch(expected, label)), None)
        if value is None:
            return None
        box = value if isinstance(value, tuple) else (0, 0, 10, 10)
        return SimpleNamespace(hit=True, box=box, best_result=SimpleNamespace(text=value if isinstance(value, str) else ""))

    def click(self, x, y):
        image, succeeded = self.transitions[(x, y)]
        self.image = image
        return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=succeeded)))

    def test_network_probe_requires_misses_and_cooldown(self):
        self.image = {"Find_BattlePauseIcon": True}
        for _ in range(12):
            self.ui.frame("Find_BattlePauseIcon")
        self.probe.assert_not_called()

        self.image = {}
        self.ui.frame("Find_BattlePauseIcon")
        self.ui.frame("Find_BattlePauseIcon")
        self.probe.assert_not_called()
        self.ui.frame("Find_BattlePauseIcon")
        self.probe.assert_not_called()
        self.now += 1.2
        self.ui.frame("Find_BattlePauseIcon")
        self.assertEqual(self.probe.call_count, 1)
        self.now += 2
        self.ui.frame("Find_BattlePauseIcon")
        self.assertEqual(self.probe.call_count, 1)
        self.now += 1
        generation = self.ui.screen.generation
        self.probe.return_value = RecoveryStatus.RECOVERED_IN_PLACE
        self.assertIsNone(self.ui.frame("Find_BattlePauseIcon"))
        self.assertEqual(self.ui.recovery_status, RecoveryStatus.RECOVERED_IN_PLACE)
        self.assertGreater(self.ui.screen.generation, generation)

    def test_recovery_to_home_interrupts_battle(self):
        self.probe.return_value = RecoveryStatus.RETURNED_HOME
        stale = self.ui.frame("Find_BattlePauseIcon")
        self.ui.frame("Find_BattlePauseIcon")
        self.now += 1.2
        with self.assertRaises(BattleReturnedHome):
            self.ui.frame("Find_BattlePauseIcon")
        with self.assertRaises(BattleError):
            self.ui.screen.click_at(stale, 5, 5)
        self.assertEqual(self.ui.recovery_status, RecoveryStatus.RETURNED_HOME)
        self.assertFalse(self.ui.can_return_home)
        self.controller.post_click.assert_not_called()

    def test_return_home_backs_immediately_through_three_menus_without_network_probe(self):
        started = self.now
        pages = iter(({}, {}, {"HomeFlag": True}))

        def press_back(key):
            if self.controller.post_click_key.call_count == 1:
                self.assertEqual(self.now, started)
            self.image = next(pages)
            return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

        self.controller.post_click_key.side_effect = press_back
        self.assertTrue(self.ui.return_home())
        self.assertEqual(self.controller.post_click_key.call_args_list, [call(KEY_BACK)] * 3)
        self.assertLess(self.now - started, 5)
        self.probe.assert_not_called()

    def test_return_home_dismisses_popup_before_back(self):
        self.image = {"OCR_BattleStaminaPopup": True, "OCR_BattlePopupCancel": True}
        self.transitions[(5, 5)] = ({"HomeFlag": True}, True)
        self.assertTrue(self.ui.return_home())
        self.controller.post_click.assert_called_once_with(5, 5)
        self.controller.post_click_key.assert_not_called()
        self.probe.assert_not_called()

    def test_return_home_closes_popup_without_extra_capture(self):
        self.image = {"OCR_BattleStaminaPopup": True, "OCR_BattlePopupCancel": True}

        def recognize(node, image, override=None):
            if node == "OCR_BattlePopupCancel":
                self.advance(0.81)
            return self.recognize(node, image, override)

        self.context.run_recognition.side_effect = recognize
        self.transitions[(5, 5)] = ({"HomeFlag": True}, True)
        self.assertTrue(self.ui.return_home())
        self.assertEqual(self.controller.post_screencap.call_count, 2)
        self.controller.post_click.assert_called_once_with(5, 5)
        self.controller.post_click_key.assert_not_called()

    def test_button_dispatch_uses_current_frame_after_delay(self):
        self.image = {"Button": (0, 0, 10, 10)}
        frame = self.ui.frame("Button")
        self.advance(0.81)
        self.transitions[(5, 5)] = ({}, True)
        self.assertTrue(self.ui.click("Button", frame))
        self.controller.post_screencap.assert_called_once()
        self.controller.post_click.assert_called_once_with(5, 5)

    def test_uncertain_clicks_trip_after_three_and_reset_on_progress_or_success(self):
        screen = self.ui.screen
        self.image = {"Button": True}

        def send(succeeded):
            self.transitions[(5, 5)] = (self.image, succeeded)
            return self.ui.click("Button", self.ui.frame("Button"))

        self.assertFalse(send(False))
        self.assertFalse(send(False))
        screen.net.mark_progress()
        self.assertFalse(send(False))
        self.assertFalse(send(False))
        self.assertTrue(send(True))
        self.assertFalse(send(False))
        self.assertFalse(send(False))
        with self.assertRaisesRegex(BattleError, "连续三次"):
            send(False)
        self.context.tasker.stopping = True
        with self.assertRaisesRegex(BattleError, "任务已停止"):
            send(False)
        self.assertEqual(self.controller.post_click.call_count, 8)

    def test_retry_intent_rechecks_aged_settlement_on_next_round(self):
        start = "Start"
        retry = "OCR_BattleRetry"
        self.image = {start: True}
        self.transitions[(5, 5)] = ({retry: (10, 0, 10, 10)}, True)
        self.transitions[(25, 5)] = ({"Returned": True}, True)
        battle = RepeatedBattle(self.ui, BattleOptions(2, "none", True))
        wait_calls = 0

        def settle(*_):
            nonlocal wait_calls
            wait_calls += 1
            result = self.ui.frame(retry, "Returned")
            if wait_calls == 1:
                self.advance(0.81)
                self.image = {retry: (20, 0, 10, 10)}
            else:
                self.assertEqual(self.ui.pending.target, retry)
            battle._resolve_pending(OperationStatus.CONFIRMED, "已结算")
            return 1, result

        with patch.object(battle, "_wait_round", side_effect=settle):
            battle.run(lambda: self.ui.frame(start), start, "Returned")
        self.assertEqual(battle.completed, 2)
        self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5), call(25, 5)])

    def test_superseded_retry_launch_rechecks_page_without_pending_operation(self):
        retry = "OCR_BattleRetry"
        self.image = {retry: True}
        original = self.ui.frame(retry)
        self.advance(0.2)
        self.image = {"HomeFlag": True}
        self.ui.frame("HomeFlag")
        battle = RepeatedBattle(self.ui, BattleOptions(2, "none", True))
        self.assertIs(battle._launch(retry, original), ActionOutcome.DEFERRED)
        self.assertIsNone(self.ui.pending)
        self.assertEqual(self.controller.post_screencap.call_count, 3)
        self.controller.post_click.assert_not_called()

    def test_round_prompt_deferred_recheck_keeps_click_budget(self):
        scene, button = "OCR_BattlePetFinished", "OCR_BattlePetFinishConfirm"
        battle = RepeatedBattle(self.ui, BattleOptions(2, "none", True))
        self.image = {scene: True, button: True}
        frame = self.ui.frame(scene)
        budget = ClickBudget(3, 0.6)
        for _ in range(2):
            budget.record_sent(lambda: self.now - 1)
        clicks = {button: budget}
        self.advance(0.81)
        self.image = {button: (20, 0, 10, 10)}

        self.assertFalse(battle._click_round_prompt(frame, button, clicks, scene=scene))
        self.assertEqual((budget.count, budget.last_sent), (2, frame.captured_at - 1))
        self.controller.post_click.assert_not_called()

    def test_hunt_selection_cooldown_uses_capture_time(self):
        entry = "OCR_HuntTypeEntry"
        self.image = {"OCR_HuntHeader": True, entry: True}
        self.transitions[(5, 5)] = (self.image, True)
        preparation = HuntPreparation(self.ui, "双足飞龙", "讨伐地狱级")

        def frames(*args, **kwargs):
            yield self.ui.frame("OCR_HuntHeader")
            self.advance(0.2)
            early = self.ui.frame("OCR_HuntHeader")
            self.advance(1.0)
            yield early
            self.image = {"OCR_HuntPrepTitle": True, "OCR_HuntPrepType": True,
                          "OCR_HuntPrepDifficulty": True, "OCR_HuntStartButton": True}
            yield self.ui.frame("OCR_HuntPrepTitle")

        with (
            patch.object(self.ui, "frames", side_effect=frames),
            patch.object(preparation, "_match", side_effect=self.ui.recognize),
        ):
            self.assertIs(preparation.prepare().image, self.image)
        self.controller.post_click.assert_called_once_with(5, 5)
        self.assertEqual(self.controller.post_screencap.call_count, 3)

    def test_world_boss_cooldown_and_click_use_captured_frame(self):
        node = "OCR_WorldBossSkip"
        self.image = {node: True}
        self.transitions[(5, 5)] = (self.image, True)
        screen = FrameSession(self.context, BattleError)
        clicks = {}
        self.assertTrue(world_boss_action._Frame(screen, screen.capture(), clicks).click(node))
        self.advance(0.2)
        early = world_boss_action._Frame(screen, screen.capture(), clicks)
        self.advance(1.0)
        self.assertFalse(early.click(node))
        self.assertEqual(self.controller.post_screencap.call_count, 2)
        stale = world_boss_action._Frame(screen, screen.capture(), clicks)
        self.advance(0.81)
        self.image = {node: (20, 0, 10, 10)}
        self.assertTrue(stale.click(node))
        self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5)] * 2)
        self.assertEqual(self.controller.post_screencap.call_count, 3)
        self.assertEqual(clicks[node], self.now)

    def test_world_boss_locked_entry_skips_and_returns_home(self):
        entry = {"Find_WorldBossGuildEntry": (10, 20, 68, 68)}
        notice = {"OCR_WorldBossEntryBlocked": True, "OCR_GuildPopupConfirm": (10, 0, 10, 10)}
        self.image = entry
        self.transitions.update({(44, 54): (notice, True), (15, 5): ({"HomeFlag": True}, True)})
        with patch.object(world_boss_action._WorldBossRun, "_run_daily") as challenge:
            self.assertTrue(world_boss_action.WorldBossCore().run(
                self.context, SimpleNamespace(custom_action_param={"from_guild": True}),
            ))
        challenge.assert_not_called()
        self.assertEqual(self.controller.post_click.call_args_list, [call(44, 54), call(15, 5)])

    def test_world_boss_level_one_retries_entry_before_skipping(self):
        self.image = {
            "Find_WorldBossGuildEntry": (10, 20, 68, 68), "OCR_WorldBossGuildLevelOne": "Lv.1",
        }
        run = world_boss_action._WorldBossRun()
        self.assertEqual(run._enter_from_guild(self.context, world_boss_action._NetGuard()), "skip")
        self.assertEqual(self.controller.post_click.call_args_list, [call(44, 54), call(44, 54)])

    def test_world_boss_home_stops_scene_recognition_after_popup_checks(self):
        self.image = {"HomeFlag": True}
        self.assertTrue(world_boss_action._WorldBossRun()._back_to_home(self.context))
        self.assertEqual([entry.args[0] for entry in self.context.run_recognition.call_args_list], [
            "OCR_WorldBossExitGamePopup", "OCR_WorldBossStaminaBlocked", "OCR_AccountRankUp", "HomeFlag",
        ])
        self.controller.post_click.assert_not_called()
        self.controller.post_click_key.assert_not_called()

    def test_world_boss_checks_stamina_before_support_entry_in_lobby(self):
        self.image = {"OCR_WorldBossLobbyTitle": True, "OCR_WorldBossRemainingRatio": "1/2",
                      "OCR_WorldBossStaminaBlocked": True}
        self.assertTrue(world_boss_action._WorldBossRun()._run_daily(self.context, max_battles=1))
        nodes = [c.args[0] for c in self.context.run_recognition.call_args_list]
        self.assertLess(nodes.index("OCR_WorldBossStaminaBlocked"), nodes.index("OCR_WorldBossSupportEntry"))
        self.controller.post_click.assert_not_called()

    def test_world_boss_return_closes_purchase_popup_without_sending_back(self):
        self.image = {"OCR_WorldBossStaminaBlocked": True, "OCR_WorldBossPurchaseCancel": True}
        self.transitions[(5, 5)] = ({"HomeFlag": True}, True)
        self.assertTrue(world_boss_action._WorldBossRun()._back_to_home(self.context))
        self.controller.post_click.assert_called_once_with(5, 5)
        self.controller.post_click_key.assert_not_called()

    def test_return_home_recovers_when_back_does_not_reach_home(self):
        self.image = {"OCR_NetInGameDisconnect": True}
        self.probe.return_value = RecoveryStatus.RETURNED_HOME

        self.assertTrue(self.ui.return_home())
        self.probe.assert_called_once_with(self.context, self.image, self.ui.screen.net, blocked=False, expected_node="HomeFlag")
        self.assertGreaterEqual(self.controller.post_click_key.call_count, 3)
        self.assertIs(self.ui.recovery_status, RecoveryStatus.RETURNED_HOME)

    def test_pending_battle_launch_only_observes_and_keeps_evidence(self):
        self.image = {"Start": True}
        self.transitions[(5, 5)] = ({}, True)
        battle = RepeatedBattle(self.ui, BattleOptions(1, "none", True))
        battle._launch("Start", self.ui.frame("Start"))
        pending = self.ui.pending
        for _ in range(5):
            self.advance(1)
            self.assertIsNotNone(self.ui.frame("Find_BattlePauseIcon"))
        self.assertIs(self.ui.pending, pending)
        self.assertFalse(self.ui.can_return_home)
        self.probe.assert_not_called()
        self.controller.post_click.assert_called_once_with(5, 5)

    def setup_refill(self, confirmation_succeeds, after, *, mode="leif", readings=("4/344", "8/4", "持有：165")):
        card_node = "Find_BattleRefillLeif" if mode == "leif" else "Find_BattleRefillSkystone"
        self.image = {
            "OCR_BattleStaminaPopup": True,
            card_node: (10, 0, 10, 10),
            "OCR_BattleRefillBuy": (20, 0, 10, 10),
            "OCR_BattlePopupCancel": (30, 0, 10, 10),
            "readings": readings,
        }
        selected = {
            "OCR_BattleStaminaPopup": True,
            card_node: (10, 0, 10, 10),
            "OCR_BattleRefillBuy": (20, 0, 10, 10),
            "readings": readings,
        }
        self.transitions[(15, 5)] = (selected, True)
        self.transitions[(25, 5)] = (after, confirmation_succeeds)
        return RepeatedBattle(self.ui, BattleOptions(1, mode, True))

    def test_refill_confirmation_failure_is_uncertain(self):
        battle = self.setup_refill(False, {})
        with self.assertRaisesRegex(BattleError, "缺少可核实"):
            battle._refill(self.ui.frame(), "Start")
        self.assertEqual(self.ui.pending.status, OperationStatus.UNCERTAIN)
        self.assertEqual(self.ui.pending.currency, "leif")
        self.assertIn("发送失败", self.ui.pending.evidence)
        self.assertFalse(self.ui.return_home())
        self.assertEqual(self.controller.post_click.call_count, 2)
        self.controller.post_click_key.assert_not_called()

    def test_refill_popup_disappearance_without_resource_change_is_uncertain(self):
        battle = self.setup_refill(True, {"Start": True, "readings": ("4/344", "8/4")})
        with self.assertRaisesRegex(BattleError, "缺少可核实"):
            battle._refill(self.ui.frame(), "Start")
        self.assertEqual(self.ui.pending.status, OperationStatus.UNCERTAIN)
        self.assertFalse(self.ui.can_return_home)
        self.assertEqual(self.controller.post_click.call_count, 2)

    def test_refill_verifies_changed_stamina_on_returned_entry(self):
        battle = self.setup_refill(True, {"Start": True, "readings": ("84/344",)})
        self.assertFalse(battle._refill(self.ui.frame(), "Start"))
        self.assertIsNone(self.ui.pending)
        self.assertEqual(self.controller.post_click.call_count, 2)

    def test_refill_verifies_changed_rift_core_resource_on_returned_entry(self):
        battle = self.setup_refill(
            True,
            {"Start": True, "readings": ("1/1",)},
            readings=("1/0", "持有：165"),
        )
        self.assertFalse(battle._refill(self.ui.frame(), "Start"))
        self.assertIsNone(self.ui.pending)
        self.assertEqual(self.controller.post_click.call_count, 2)

    def test_refill_mode_none_closes_popup_and_stops_cleanly(self):
        self.image = {"OCR_HuntStartButton": (5, 0, 10, 10)}
        popup = {
            "OCR_BattleStaminaPopup": True,
            "OCR_BattlePopupCancel": (30, 0, 10, 10),
        }
        self.transitions[(10, 5)] = (popup, True)
        self.transitions[(35, 5)] = ({"OCR_HuntStartButton": (5, 0, 10, 10)}, True)
        battle = RepeatedBattle(self.ui, BattleOptions(1, "none", True))
        with self.assertRaisesRegex(BattleStopped, "不足"):
            battle.run(lambda: self.ui.frame("OCR_HuntStartButton"), "OCR_HuntStartButton", "OCR_HuntReady")
        self.assertIsNone(self.ui.pending)
        self.assertTrue(self.ui.can_return_home)
        self.assertEqual([call.args for call in self.controller.post_click.call_args_list], [(10, 5), (35, 5)])

    def test_refill_stops_and_cancels_when_currency_balance_insufficient(self):
        battle = self.setup_refill(True, {}, readings=("4/344", "8/4", "持有：0"))
        self.transitions[(35, 5)] = ({"Start": True}, True)
        with self.assertRaisesRegex(BattleStopped, "余额不足"):
            battle._refill(self.ui.frame(), "Start")
        self.assertIsNone(self.ui.pending)
        self.controller.post_click.assert_called_once_with(35, 5)

    def test_slow_refill_rechecks_latest_prompt_and_uses_its_button(self):
        after = {"Start": True, "readings": ("84/344",)}
        battle = self.setup_refill(False, after)
        original = self.transitions[(15, 5)][0]
        latest = original | {"OCR_BattleRefillBuy": (40, 0, 10, 10)}
        self.transitions[(45, 5)] = (after, False)
        recognize = self.context.run_recognition.side_effect

        def slow_recognition(node, image, override=None):
            if image is original and node == "OCR_BattleRefillBuy":
                self.advance(1.0)
                self.image = latest
            return recognize(node, image, override)

        self.context.run_recognition.side_effect = slow_recognition
        self.assertIs(battle._refill(self.ui.frame(), "Start"), False)
        self.assertEqual(self.controller.post_click.call_args_list, [call(15, 5), call(45, 5)])
        self.assertIsNone(self.ui.pending)

    def test_stale_refill_rejects_disappeared_or_changed_card_prompt(self):
        for missing_card in (False, True):
            with self.subTest(missing_card=missing_card):
                self.controller.post_click.reset_mock()
                self.context.run_recognition.side_effect = self.recognize
                battle = self.setup_refill(True, {})
                original = self.transitions[(15, 5)][0]
                latest = (
                    {"OCR_BattleStaminaPopup": True, "OCR_BattleRefillBuy": (40, 0, 10, 10)}
                    if missing_card
                    else {"OCR_BattleRefillBuy": (40, 0, 10, 10)}
                )
                recognize = self.context.run_recognition.side_effect

                def stale_recognition(node, image, override=None):
                    if image is original and node == "OCR_BattleRefillBuy":
                        self.advance(1.0)
                        self.image = latest
                    return recognize(node, image, override)

                self.context.run_recognition.side_effect = stale_recognition
                self.assertIsNone(battle._refill(self.ui.frame(), "Start"))
                self.assertIsNone(self.ui.pending)
                self.controller.post_click.assert_called_once_with(15, 5)

    def test_launch_with_debit_but_no_battle_cannot_be_replayed(self):
        start = "OCR_HuntStartButton"
        self.image = {start: True, "readings": ("60/150",)}
        self.transitions[(5, 5)] = ({start: True, "readings": ("40/150",)}, False)
        battle = RepeatedBattle(self.ui, BattleOptions(2, "none", True))
        with self.assertRaisesRegex(BattleError, "未看到新战斗"):
            battle.run(lambda: self.ui.frame(start), start, "Returned")
        self.assertEqual(self.ui.pending.evidence["扣体后"], (40, 150))
        with self.assertRaisesRegex(BattleError, "上一次开战结果未核实"):
            battle._launch(start, self.ui.frame(start))
        self.controller.post_click.assert_called_once_with(5, 5)

    def setup_hunt_retry(self, max_runs, after_retry, *, succeeds=True):
        start = "OCR_HuntStartButton"
        retry = "OCR_BattleRetry"
        self.image = {start: True, "readings": ("60/150",)}
        field = {"Find_BattlePauseIcon": True}
        self.transitions[(5, 5)] = (field, True)
        self.transitions[(15, 5)] = (after_retry, succeeds)
        self.transitions[(25, 5)] = ({"Returned": True}, True)
        battle = RepeatedBattle(self.ui, BattleOptions(max_runs, "none", True))
        prepare = Mock(side_effect=lambda: self.ui.frame(start))
        frames = self.ui.frames

        def observe(*args, **kwargs):
            for frame in frames(*args, **kwargs):
                yield frame
                if frame.image is field:
                    self.image = {
                        retry: (10, 0, 10, 10), "OCR_BattleGoLobby": (20, 0, 10, 10),
                        "OCR_BattleSettlement": True, "readings": ("60/150",),
                    }

        patcher = patch.object(self.ui, "frames", side_effect=observe)
        patcher.start()
        self.addCleanup(patcher.stop)
        return battle, prepare, start

    def test_hunt_retry_return_reprepares_without_counting_a_round(self):
        ready = {"OCR_HuntStartButton": True, "readings": ("60/150",)}
        battle, prepare, start = self.setup_hunt_retry(2, ready)
        retry_frames = 0

        def capture():
            nonlocal retry_frames
            if self.image is ready:
                retry_frames += 1
                if retry_frames == 2:
                    return {}
            return self.image

        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = capture
        resolve = battle._resolve_pending

        def check_resolution(status, evidence):
            resolve(status, evidence)
            if status == OperationStatus.NOT_EXECUTED:
                self.assertIsNone(self.ui.pending)
                self.assertEqual(evidence, "重新进行返回准备页")
                self.assertEqual(retry_frames, 4)
                self.assertEqual(battle.completed, 1)

        with patch.object(battle, "_resolve_pending", side_effect=check_resolution) as resolved:
            battle.run(prepare, start, "Returned")
        self.assertIn((OperationStatus.NOT_EXECUTED, "重新进行返回准备页"),
                      [call.args for call in resolved.call_args_list])
        self.assertIsNone(self.ui.pending)
        self.assertEqual(prepare.call_count, 2)
        self.assertEqual(battle.completed, 2)
        self.assertEqual([call.args for call in self.controller.post_click.call_args_list],
                         [(5, 5), (15, 5), (5, 5), (25, 5)])

    def test_hunt_retry_return_with_debit_keeps_pending_launch(self):
        ready = {"OCR_HuntStartButton": True, "readings": ("40/150",)}
        battle, prepare, start = self.setup_hunt_retry(2, ready)
        with self.assertRaisesRegex(BattleError, "重新进行返回准备页，开战结果无法核实"):
            battle.run(prepare, start, "Returned")
        self.assertEqual(self.ui.pending.evidence["扣体后"], (40, 150))
        self.assertFalse(self.ui.can_return_home)
        prepare.assert_called_once()
        self.assertEqual(self.controller.post_click.call_count, 2)

    def test_hunt_retry_return_with_failed_send_keeps_pending_launch(self):
        ready = {"OCR_HuntStartButton": True, "readings": ("60/150",)}
        battle, prepare, start = self.setup_hunt_retry(2, ready, succeeds=False)
        with self.assertRaisesRegex(BattleError, "重新进行返回准备页，开战结果无法核实"):
            battle.run(prepare, start, "Returned")
        self.assertFalse(self.ui.pending.evidence["发送成功"])
        prepare.assert_called_once()

    def test_hunt_stops_after_three_retry_returns_to_prepare(self):
        ready = {"OCR_HuntStartButton": True, "readings": ("60/150",)}
        battle, prepare, start = self.setup_hunt_retry(5, ready)
        with self.assertRaisesRegex(BattleError, "连续多次点击重新进行后均返回准备战斗页，停止连刷"):
            battle.run(prepare, start, "Returned")
        self.assertIsNone(self.ui.pending)
        self.assertEqual(prepare.call_count, 3)
        self.assertEqual(battle.completed, 3)
        self.assertEqual([call.args for call in self.controller.post_click.call_args_list],
                         [(5, 5), (15, 5)] * 3)

    def test_retry_return_to_quick_battle_prepare_reprepares_and_continues(self):
        quick_ready = {"OCR_HuntQuickBattleButton": True, "readings": ("60/150",)}
        battle, _, start = self.setup_hunt_retry(2, quick_ready)
        prepare_calls = 0

        def prepare():
            nonlocal prepare_calls
            prepare_calls += 1
            if self.image is quick_ready:
                self.image = {start: True, "readings": ("60/150",)}
            return self.ui.frame(start)

        battle.run(prepare, start, "Returned", retry_prepare_nodes=("OCR_HuntQuickBattleButton",))
        self.assertIsNone(self.ui.pending)
        self.assertEqual(prepare_calls, 2)
        self.assertEqual(battle.completed, 2)
        self.assertEqual([call.args for call in self.controller.post_click.call_args_list],
                         [(5, 5), (15, 5), (5, 5), (25, 5)])

    def test_retry_return_to_quick_battle_with_debit_keeps_pending_launch(self):
        quick_ready = {"OCR_HuntQuickBattleButton": True, "readings": ("40/150",)}
        battle, prepare, start = self.setup_hunt_retry(2, quick_ready)
        with self.assertRaisesRegex(BattleError, "重新进行返回准备页，开战结果无法核实"):
            battle.run(prepare, start, "Returned", retry_prepare_nodes=("OCR_HuntQuickBattleButton",))
        self.assertEqual(self.ui.pending.evidence["扣体后"], (40, 150))
        self.assertFalse(self.ui.can_return_home)
        prepare.assert_called_once()

    def test_side_story_current_opens_map_and_waits_for_preparation(self):
        self.image = {"OCR_SideStoryEpilogueTitle": "Episode 1", "OCR_SideStoryPrepareButton": True}
        prompt = {"OCR_SideStoryPreparePrompt": True, "OCR_SideStoryPrepareContinue": (10, 0, 10, 10)}
        ready = {
            "OCR_SideStoryPrepTitle": True, "OCR_SideStoryTeamTab": "Episode 1队",
            "OCR_SideStoryStageTitle": "2-1. 测试关卡", "OCR_SideStoryStart": True,
        }
        self.transitions[(5, 5)] = (prompt, True)
        self.transitions[(15, 5)] = (ready, True)
        started = self.now
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            lambda: {} if self.image is prompt and self.now - started < 0.8 else self.image
        )
        preparation = SideStoryPreparation(
            SideStorySession(self.context), "current", BattleOptions(1, "none", True),
        )
        self.assertIs(preparation.prepare().image, ready)
        self.assertEqual(preparation.stage, "2-1. 测试关卡")
        self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5), call(15, 5)])

    def test_side_story_current_rejects_home_even_with_map_recognition(self):
        self.image = {"HomeFlag": True, "OCR_SideStoryEpilogueTitle": "Episode 1",
                      "OCR_SideStoryPrepareButton": True}
        preparation = SideStoryPreparation(
            SideStorySession(self.context), "current", BattleOptions(1, "none", True),
        )
        with self.assertRaisesRegex(BattleError, "current 模式要求先打开可识别的支线或冒险准备战斗页"):
            preparation.prepare()
        self.controller.post_click.assert_not_called()

    def test_side_story_current_times_out_without_clicking_map_again(self):
        self.image = {"OCR_SideStoryAdventureHeader": True, "OCR_SideStoryPrepareButton": True}
        self.transitions[(5, 5)] = (self.image, True)
        preparation = SideStoryPreparation(
            SideStorySession(self.context), "current", BattleOptions(1, "none", True),
        )
        started = self.now
        with self.assertRaisesRegex(BattleError, "点击准备战斗后未能确认已进入准备战斗页"):
            preparation.prepare()
        self.assertLess(self.now - started, 8)
        self.controller.post_click.assert_called_once_with(5, 5)

    def test_side_story_reopens_only_matching_returned_map(self):
        epilogue = "OCR_SideStoryEpilogueTitle"
        adventure = "OCR_SideStoryAdventureHeader"
        side_story = "OCR_SideStoryHeader"
        cases = (
            (epilogue, "后记", "", True), (epilogue, "未记载的故事", "", True),
            (epilogue, "Episode", "", True), (adventure, "Episode", "", True),
            (adventure, "冒险", "", True), (side_story, "支线故事", "", True),
            (side_story, "冒险", "", False), (adventure, "Episode", "支线故事", False),
            ("OCR_SideStoryStagePanel", "Episode", "", False),
        )
        session = SideStorySession(self.context)
        preparation = SideStoryPreparation(session, "current", BattleOptions(2, "none", True))
        self.transitions[(5, 5)] = ({}, True)
        for header, locked, actual, allowed in cases:
            with self.subTest(header=header, locked=locked, actual=actual):
                self.controller.post_click.reset_mock()
                self.image = {header: True, "OCR_SideStoryPrepareButton": True}
                if actual:
                    self.image["OCR_SideStoryIdentity"] = actual
                preparation.identity = locked
                frame = session.frame(header)
                epilogue_map = session.recognize(epilogue, frame)
                if allowed:
                    self.assertTrue(preparation._open_map_stage(frame, epilogue_map))
                    self.controller.post_click.assert_called_once_with(5, 5)
                else:
                    with self.assertRaisesRegex(BattleError, "结算后无法确认原支线或冒险地图"):
                        preparation._open_map_stage(frame, epilogue_map)
                    self.controller.post_click.assert_not_called()

    def test_side_story_map_cooldown_and_transition_frames_preserve_action_budget(self):
        map_page = {"OCR_SideStoryEpilogueTitle": "Episode 1", "OCR_SideStoryPrepareButton": True}
        ready = {
            "OCR_SideStoryPrepTitle": True, "OCR_SideStoryTeamTab": "Episode 1队",
            "OCR_SideStoryStageTitle": "2-1. 测试关卡", "OCR_SideStoryStart": True,
        }
        self.transitions[(5, 5)] = (ready, True)
        for locked in (False, True):
            with self.subTest(locked=locked):
                self.controller.post_click.reset_mock()
                self.image = map_page
                started = self.now

                def capture():
                    if self.image is ready and self.now - started < 4.8:
                        return map_page if self.now - started < 1.1 else {}
                    return self.image

                self.controller.post_screencap.return_value.wait.return_value.get.side_effect = capture
                preparation = SideStoryPreparation(
                    SideStorySession(self.context), "epilogue", BattleOptions(2, "none", True),
                )
                if locked:
                    preparation.stage = ready["OCR_SideStoryStageTitle"]
                    preparation.identity = "Episode"
                self.assertIs(preparation.prepare().image, ready)
                self.controller.post_click.assert_called_once_with(5, 5)

    def test_side_story_stage_normalizes_ocr_punctuation_without_accepting_other_stages(self):
        preparation = SideStoryPreparation(self.ui, "current", BattleOptions(2, "none", True))
        preparation.stage = "2-1. 萨波瓦拉, 前哨:东-门"
        for stage in ("2 – 1、 萨波瓦拉，前哨：东－门", "2－1．萨波瓦拉、前哨:东–门",
                      "2-1：萨波瓦拉,前哨:东-门"):
            with self.subTest(stage=stage):
                preparation._check_stage(stage)
        for stage in ("2-11. 萨波瓦拉, 前哨:东-门", "21. 萨波瓦拉, 前哨:东-门",
                      "2-1. 萨波瓦拉, 前哨:西-门"):
            with self.subTest(stage=stage), self.assertRaisesRegex(BattleError, "与已锁定关卡不一致"):
                preparation._check_stage(stage)

    def test_side_story_counts_map_return_and_prepares_next_battle(self):
        returned = "OCR_SideStoryReturned"
        ready = {
            "OCR_SideStoryPrepTitle": True, "OCR_SideStoryTeamTab": "Episode 1队",
            "OCR_SideStoryStageTitle": "1. 兽人的故乡，萨波瓦拉", "OCR_SideStoryStart": (10, 0, 10, 10),
        }
        field = {"Find_BattlePauseIcon": True, "Find_SideStoryBattleStarted": True}
        banner = {"OCR_SideStoryClearBanner": "CLEAR"}
        reward = {"OCR_BattleResultTitle": True, "OCR_BattleResultConfirm": (20, 0, 10, 10)}
        map_page = {returned: True, "OCR_SideStoryEpilogueTitle": "Episode 1", "OCR_SideStoryPrepareButton": True}
        premature_return = {returned: True}
        field_with_return = {**field, returned: True}
        settlement_with_return = {returned: True, "OCR_BattleSettlement": True}
        self.image = ready
        self.transitions.update({
            (5, 5): (ready, True), (15, 5): (field, True), (25, 5): (field_with_return, True),
        })
        session = SideStorySession(self.context)
        options = BattleOptions(2, "none", True)
        preparation = SideStoryPreparation(session, "current", options)
        session.preparation = preparation
        battle = RepeatedBattle(session, options)
        frames = session.frames

        def observe(*args, **kwargs):
            for frame in frames(*args, **kwargs):
                yield frame
                if frame.image is field:
                    self.image = premature_return
                elif frame.image is premature_return:
                    self.image = banner if battle.completed == 0 else reward
                    self.transitions[(5, 5)] = (reward, True)
                elif frame.image is field_with_return:
                    self.image = settlement_with_return
                elif frame.image is settlement_with_return:
                    self.image = map_page
                    self.transitions[(5, 5)] = (ready, True)

        with (patch.object(session, "frames", side_effect=observe),
              patch.object(battle, "_finish_settlement", wraps=battle._finish_settlement) as finish):
            battle.run(preparation.prepare, "OCR_SideStoryStart", returned)
        self.assertEqual(battle.completed, 2)
        self.assertIsNone(session.pending)
        finish.assert_not_called()
        self.probe.assert_not_called()
        self.assertEqual(self.controller.post_click.call_args_list,
                         [call(15, 5), call(5, 5), call(25, 5), call(5, 5), call(15, 5), call(25, 5)])
        checked_return = [args[1] for args, _ in self.context.run_recognition.call_args_list
                          if args[0] == returned]
        self.assertEqual(sum(image is map_page for image in checked_return), 2)
        self.assertNotIn(premature_return, checked_return)
        self.assertNotIn(field, checked_return)

    def test_side_story_restarts_only_if_home_frame_was_transient(self):
        home = {"HomeFlag": True}
        ready = {
            "OCR_SideStoryPrepTitle": True, "OCR_SideStoryTeamTab": "冒险队",
            "OCR_SideStoryStageTitle": "2-1. 测试关卡", "OCR_SideStoryStart": True,
        }
        session = SideStorySession(self.context)
        preparation = SideStoryPreparation(session, "current", BattleOptions(2, "none", True))
        preparation.stage = "2-1. 测试关卡"
        capture = self.controller.post_screencap.return_value.wait.return_value.get
        capture.side_effect = [home, ready, home, home]
        self.assertIs(preparation.prepare(after_round=True).image, ready)
        with self.assertRaisesRegex(BattleStopped, "结算后已返回大厅"):
            preparation.prepare(after_round=True)
        self.controller.post_click.assert_not_called()

    def test_side_story_retry_handles_team_selection_direct_start_and_resource_popups(self):
        ready = {
            "OCR_SideStoryPrepTitle": True, "OCR_SideStoryTeamTab": "冒险队",
            "OCR_SideStoryStageTitle": "2-1. 测试关卡", "OCR_SideStoryStart": (10, 0, 10, 10),
        }
        team = {"OCR_SideStoryPrepTitle": True, "OCR_SideStorySelectTeam": (30, 0, 10, 10)}
        settlement = {"OCR_BattleRetry": (20, 0, 10, 10), "OCR_BattleSettlement": True}
        home = {"HomeFlag": True}
        for destination, buttons in (
            ("team", [(35, 5), (15, 5), (45, 5)]),
            ("start", [(15, 5), (45, 5)]),
            ("battle", [(45, 5)]),
            ("stamina", [(55, 5)]),
            ("bag", [(55, 5)]),
            ("dismiss_bag", [(55, 5), (35, 5), (15, 5), (45, 5)]),
            ("refill", [(65, 5), (75, 5), (35, 5), (15, 5), (45, 5)]),
        ):
            with self.subTest(destination=destination):
                first_field = {"Find_BattlePauseIcon": True}
                next_field = {"Find_BattlePauseIcon": True}
                bag = {**team, "OCR_BattleBagFull": True, "OCR_BattleBagDismiss": (50, 0, 10, 10)}
                refill = {"OCR_BattleStaminaPopup": True, "Find_BattleRefillLeif": (60, 0, 10, 10),
                          "readings": ("4/344", "持有：165")}
                after_retry = {
                    "team": team, "start": ready, "battle": next_field,
                    "stamina": {**team, "OCR_BattleStaminaPopup": True,
                                "OCR_BattlePopupCancel": (50, 0, 10, 10)},
                    "bag": bag, "dismiss_bag": bag, "refill": refill,
                }[destination]
                self.image = ready
                self.transitions = {
                    (15, 5): (first_field, True), (25, 5): (after_retry, True), (35, 5): (ready, True),
                    (45, 5): (home, True), (55, 5): (team if destination == "dismiss_bag" else home, True),
                    (65, 5): ({**refill, "OCR_BattleRefillBuy": (70, 0, 10, 10)}, True),
                    (75, 5): ({**team, "readings": ("84/344",)}, True),
                }
                self.controller.reset_mock()
                stale = {**team, **settlement}
                last_capture = None
                team_frames = 0

                def capture():
                    nonlocal last_capture, team_frames
                    if self.image is team:
                        team_frames += 1
                        last_capture = stale if team_frames == 1 else team if team_frames != 3 else {}
                    else:
                        last_capture = self.image
                    return last_capture

                def click(x, y):
                    if (x, y) == (35, 5) and destination == "team":
                        self.assertIs(last_capture, team)
                        self.assertGreaterEqual(team_frames, 5)
                    return self.click(x, y)

                self.controller.post_screencap.return_value.wait.return_value.get.side_effect = capture
                self.controller.post_click.side_effect = click
                frames = SideStorySession.frames

                def observe(session, *args, **kwargs):
                    for frame in frames(session, *args, **kwargs):
                        yield frame
                        if frame.image is first_field:
                            self.image = settlement
                            self.transitions[(15, 5)] = (next_field, True)
                        elif frame.image is next_field:
                            self.image = {"OCR_BattleGoLobby": (40, 0, 10, 10)}

                argv = SimpleNamespace(custom_action_param={
                    "mode": "current", "max_runs": 2, "stop_on_full_bag": destination != "dismiss_bag",
                    "refill_mode": "leif" if destination == "refill" else "none",
                })
                with patch.object(SideStorySession, "frames", observe), patch("builtins.print") as log:
                    self.assertTrue(SideStoryCore().run(self.context, argv))
                self.assertEqual(self.controller.post_click.call_args_list,
                                 [call(*xy) for xy in [(15, 5), (25, 5), *buttons]])
                count = 1 if destination in ("bag", "stamina") else 2
                self.assertIn(call(f"[Battle] 已确认结算 {count}/2 场"), log.call_args_list)
                self.controller.post_click_key.assert_not_called()

    def test_side_story_quick_progress_preserves_current_screen(self):
        self.image = {
            "OCR_SideStoryPrepTitle": True, "OCR_SideStoryTeamTab": "冒险队",
            "OCR_SideStoryQuickBattleRunning": "快速战斗进行中：0/10（0胜/0败）",
        }
        argv = SimpleNamespace(custom_action_param={"mode": "current"})
        with (
            patch.object(SideStorySession, "return_home") as return_home,
            patch("builtins.print") as log,
        ):
            self.assertFalse(SideStoryCore().run(self.context, argv))
        log.assert_called_once_with("[SideStory] 当前正在进行快速战斗，请等待完成或关闭后再运行")
        return_home.assert_not_called()

        path = Path(__file__).resolve().parents[1] / "assets/resource/pipeline/side_story.json"
        with path.open(encoding="utf-8-sig") as source:
            nodes = jsonc.load(source)
        for entry in ("SideStoryRun", "SideStoryDaily"):
            (failure_node,) = nodes[entry]["on_error"]
            failure = nodes[failure_node]
            self.assertIn("color:crimson", failure["focus"]["Node.Action.Starting"])
            action = failure["action"]
            self.assertEqual(action["type"], "Custom")
            self.assertEqual(action["param"]["custom_action"], "safe_return_home")
            error_argv = SimpleNamespace(custom_action_param=action["param"]["custom_action_param"])
            self.assertFalse(SafeReturnHome().run(self.context, error_argv))

        self.controller.post_click.assert_not_called()
        self.controller.post_click_key.assert_not_called()

    def test_side_story_quick_mode_stops_without_clicking(self):
        self.image = {
            "OCR_SideStoryPrepTitle": True, "OCR_SideStoryTeamTab": "冒险队",
            "OCR_SideStoryStageTitle": "1. 测试关卡", "OCR_SideStoryQuickBattle": True,
        }
        session = SideStorySession(self.context)
        preparation = SideStoryPreparation(
            session, "current", BattleOptions(1, "none", True),
        )
        with self.assertRaisesRegex(BattleError, "当前处于快速战斗模式，请先手动切换为普通战斗后再运行"):
            preparation.prepare()
        self.assertFalse(session.can_return_home)
        self.controller.post_click.assert_not_called()
        self.controller.post_click_key.assert_not_called()

    def test_side_story_epilogue_waits_for_home_transition_frame(self):
        home = {"HomeFlag": True, "OCR_SideStoryHomeAdventure": (10, 0, 10, 10)}
        ready = {
            "OCR_SideStoryPrepTitle": True, "OCR_SideStoryTeamTab": "Episode 1队",
            "OCR_SideStoryStageTitle": "2-1. 测试关卡", "OCR_SideStoryStart": True,
        }
        self.image = home
        self.transitions[(15, 5)] = (ready, True)
        started = self.now
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            lambda: home if self.image is ready and self.now - started < 0.8 else self.image
        )
        preparation = SideStoryPreparation(
            SideStorySession(self.context), "epilogue", BattleOptions(1, "none", True),
        )
        self.assertIs(preparation.prepare().image, ready)
        self.assertEqual(self.controller.post_click.call_args_list, [call(15, 5)])

    def test_side_story_epilogue_still_rejects_returning_home_after_leaving(self):
        home = {"HomeFlag": True, "OCR_SideStoryHomeAdventure": (10, 0, 10, 10)}
        map_page = {"OCR_SideStoryEpilogueTitle": "Episode 1"}
        self.image = home
        self.transitions[(15, 5)] = (map_page, True)
        after_click = iter([map_page, home])
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            lambda: next(after_click, home) if self.image is map_page else self.image
        )
        preparation = SideStoryPreparation(
            SideStorySession(self.context), "epilogue", BattleOptions(1, "none", True),
        )
        with self.assertRaisesRegex(BattleError, "已返回主页，无法确认仍在原关卡"):
            preparation.prepare()
        self.assertEqual(self.controller.post_click.call_args_list, [call(15, 5)])

    def test_side_story_reuses_validated_launch_frame_and_rechecks_new_stage(self):
        session = SideStorySession(self.context)
        preparation = SideStoryPreparation(session, "current", BattleOptions(1, "none", True))
        self.image = {
            "OCR_SideStoryPrepTitle": True, "OCR_SideStoryTeamTab": "Episode 1队",
            "OCR_SideStoryStageTitle": "2-1. 测试关卡", "OCR_SideStoryStart": True,
        }
        with patch.object(preparation, "_preparation_target", wraps=preparation._preparation_target) as target:
            frame = preparation.prepare()
            self.assertIsNotNone(preparation.validate_launch(frame))
            target.assert_called_once_with(frame)
        self.image = dict(self.image, OCR_SideStoryStageTitle="2-2. 另一个关卡")
        with self.assertRaisesRegex(BattleError, "与已锁定关卡不一致"):
            preparation.validate_launch(session.frame())

    def test_side_story_skips_mid_and_post_battle_story_without_hot_path_ocr(self):
        ready = {
            "OCR_SideStoryPrepTitle": True, "OCR_SideStoryTeamTab": "Episode 1队",
            "OCR_SideStoryStageTitle": "2-1. 测试关卡", "OCR_SideStoryStart": (10, 0, 10, 10),
        }
        battle_frame = {"Find_BattlePauseIcon": True, "Find_SideStoryBattleStarted": True}
        story_frame = {"OCR_SideStorySkip": (20, 0, 10, 10)}
        skip_prompt = {"OCR_SideStorySkipPrompt": True, "OCR_SideStorySkipConfirm": (30, 0, 10, 10)}
        settled = {"OCR_BattleGoLobby": True, "OCR_BattleResultTitle": True}
        self.image = ready
        self.transitions[(15, 5)] = (battle_frame, True)
        self.transitions[(25, 5)] = (skip_prompt, True)
        self.transitions[(35, 5)] = (settled, True)

        session = SideStorySession(self.context)
        preparation = SideStoryPreparation(session, "current", BattleOptions(1, "none", True))
        session.preparation = preparation
        battle = RepeatedBattle(session, BattleOptions(1, "none", True))

        checked_during_battle = []
        orig_recognize = self.context.run_recognition.side_effect

        def spy_recognize(node, img, override=None):
            if img is battle_frame and session.pending is None:
                checked_during_battle.append(node)
            return orig_recognize(node, img, override)

        self.context.run_recognition.side_effect = spy_recognize
        battle_frames_seen = 0
        orig_frames = session.frames

        def observe(*args, **kwargs):
            nonlocal battle_frames_seen
            for frame in orig_frames(*args, **kwargs):
                yield frame
                if frame.image is battle_frame:
                    battle_frames_seen += 1
                    if battle_frames_seen == 2:
                        self.image = story_frame

        prep_frame = preparation.prepare()
        battle._launch("OCR_SideStoryStart", prep_frame)
        with patch.object(session, "frames", side_effect=observe):
            count, _ = battle._wait_round("OCR_SideStoryStart", "OCR_SideStoryReturned")
        self.assertEqual(count, 1)
        self.assertNotIn("OCR_SideStorySkipPrompt", checked_during_battle)
        self.assertNotIn("OCR_SideStorySkip", checked_during_battle)
        self.assertEqual(
            [c.args for c in self.controller.post_click.call_args_list],
            [(15, 5), (25, 5), (35, 5)],
        )

    def test_side_story_return_home_dismisses_story_skip(self):
        story_frame = {"OCR_SideStorySkip": (20, 0, 10, 10)}
        skip_prompt = {"OCR_SideStorySkipPrompt": True, "OCR_SideStorySkipConfirm": (30, 0, 10, 10)}
        home = {"HomeFlag": True}
        self.image = story_frame
        self.transitions[(25, 5)] = (skip_prompt, True)
        self.transitions[(35, 5)] = (home, True)
        session = SideStorySession(self.context)
        self.assertTrue(session.return_home())
        self.assertEqual(
            [c.args for c in self.controller.post_click.call_args_list],
            [(25, 5), (35, 5)],
        )
        self.controller.post_click_key.assert_not_called()

    def test_side_story_battle_skip_confirm_blocks_right_corner_for_1_8_seconds(self):
        session = SideStorySession(self.context)
        prompt = {"OCR_SideStorySkipPrompt": True, "OCR_SideStorySkipConfirm": (30, 0, 10, 10)}
        skip = {"OCR_SideStorySkip": (20, 0, 10, 10)}
        self.image = prompt
        self.transitions[(35, 5)] = (skip, True)
        self.transitions[(25, 5)] = (skip, True)
        session.advance_transition(session.frame(), "OCR_SideStorySkipConfirm")

        self.advance(1.7)
        frame = session.frame()
        self.assertIsNone(session.transition_button(frame, launched=True, allow_prepare=True))
        session.advance_transition(frame, "OCR_SideStorySkip")
        self.controller.post_click.assert_called_once_with(35, 5)

        self.advance(0.11)
        frame = session.frame()
        self.assertEqual(session.transition_button(frame, launched=True, allow_prepare=True), "OCR_SideStorySkip")
        session.advance_transition(frame, "OCR_SideStorySkip")
        self.assertEqual(self.controller.post_click.call_args_list, [call(35, 5), call(25, 5)])

    def test_side_story_skips_multiple_consecutive_story_segments(self):
        ready = {
            "OCR_SideStoryPrepTitle": True, "OCR_SideStoryTeamTab": "Episode 1队",
            "OCR_SideStoryStageTitle": "2-1. 测试关卡", "OCR_SideStoryStart": (10, 0, 10, 10),
        }
        battle_frame = {"Find_BattlePauseIcon": True, "Find_SideStoryBattleStarted": True}
        story_frame = {"OCR_SideStorySkip": (20, 0, 10, 10)}
        skip_prompt = {"OCR_SideStorySkipPrompt": True, "OCR_SideStorySkipConfirm": (30, 0, 10, 10)}
        settled = {"OCR_BattleGoLobby": True, "OCR_BattleResultTitle": True}
        self.image = ready
        self.transitions[(15, 5)] = (battle_frame, True)
        self.transitions[(25, 5)] = (skip_prompt, True)

        remaining_stories = [5]
        orig_click = self.controller.post_click.side_effect

        def click_handler(x, y):
            if (x, y) == (35, 5):
                remaining_stories[0] -= 1
                self.transitions[(35, 5)] = (
                    story_frame if remaining_stories[0] > 0 else settled,
                    True,
                )
            return orig_click(x, y)

        self.controller.post_click.side_effect = click_handler

        session = SideStorySession(self.context)
        preparation = SideStoryPreparation(session, "current", BattleOptions(1, "none", True))
        session.preparation = preparation
        battle = RepeatedBattle(session, BattleOptions(1, "none", True))

        switched = False
        orig_frames = session.frames

        def observe(*args, **kwargs):
            nonlocal switched
            for frame in orig_frames(*args, **kwargs):
                yield frame
                if frame.image is battle_frame and not switched:
                    switched = True
                    self.image = story_frame

        prep_frame = preparation.prepare()
        battle._launch("OCR_SideStoryStart", prep_frame)
        with patch.object(session, "frames", side_effect=observe):
            count, _ = battle._wait_round("OCR_SideStoryStart", "OCR_SideStoryReturned")
        self.assertEqual(count, 1)
        self.assertEqual(remaining_stories[0], 0)
        self.assertEqual(
            [c.args for c in self.controller.post_click.call_args_list],
            [(15, 5)] + [(25, 5), (35, 5)] * 5,
        )

    def test_side_story_stuck_same_skip_button_fails_fast(self):
        story_frame = {"OCR_SideStorySkip": (20, 0, 10, 10)}
        self.image = story_frame
        self.transitions[(25, 5)] = (story_frame, True)
        session = SideStorySession(self.context)
        session.battle_active = True
        with self.assertRaisesRegex(BattleError, "剧情或准备战斗确认反复出现"):
            for _ in range(10):
                self.now += 1.0
                session.frame("Find_BattlePauseIcon")
        self.assertEqual(self.controller.post_click.call_count, 6)

    def test_hunt_failed_launch_never_runs_cleanup(self):
        self.image = {"OCR_HuntStartButton": True}
        self.transitions[(5, 5)] = (self.image, False)
        with patch("agent.actions.hunt_action.HuntPreparation.prepare", autospec=True,
                   side_effect=lambda preparation: preparation.ui.frame("OCR_HuntStartButton")):
            self.assertFalse(HuntCore().run(self.context, SimpleNamespace(custom_action_param={"max_runs": 1})))
        self.controller.post_click.assert_called_once_with(5, 5)
        self.controller.post_click_key.assert_not_called()

    def test_hunt_preparation_waits_for_diff_transition_before_reclicking(self):
        hunt_list = {
            "OCR_HuntHeader": True,
            "readings": ("讨伐阿吉玛纳克", "讨伐地狱级"),
        }
        prep_screen = {
            "OCR_HuntPrepTitle": True,
            "OCR_HuntStartButton": (1620, 965, 140, 50),
            "readings": ("讨伐阿吉玛纳克", "讨伐地狱级"),
        }
        self.image = hunt_list
        diff_clicked_at = None

        def click(x, y):
            nonlocal diff_clicked_at
            if self.controller.post_click.call_count == 2:
                diff_clicked_at = self.now
            return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

        self.controller.post_click.side_effect = click
        frames = self.ui.frames

        def observe(*args, **kwargs):
            for frame in frames(*args, **kwargs):
                yield frame
                if diff_clicked_at is not None and self.now - diff_clicked_at >= 2.0:
                    self.image = prep_screen

        preparation = HuntPreparation(self.ui, "阿吉玛纳克", "讨伐地狱级")
        with patch.object(self.ui, "frames", side_effect=observe):
            result = preparation.prepare()
        self.assertIs(result.image, prep_screen)
        self.assertEqual(self.controller.post_click.call_count, 2)

    def test_rift_failed_retry_does_not_click_ready(self):
        ui = RiftSession(self.context)
        battle = RiftRepeatedBattle(ui, BattleOptions(1, "none", True))
        retry = "OCR_BattleRetry"
        self.image = {retry: True, "OCR_BattleResultTitle": True}
        self.transitions[(5, 5)] = ({"OCR_RiftReady": (10, 0, 10, 10)}, False)
        battle._launch(retry, ui.frame(retry))
        with self.assertRaisesRegex(BattleError, "未看到新战斗"):
            battle._wait_round(retry, "OCR_RiftReady")
        self.assertFalse(ui.pending.evidence['发送成功'])
        self.controller.post_click.assert_called_once_with(5, 5)

    def test_rift_acknowledged_retry_can_open_verified_ready_page(self):
        ui = RiftSession(self.context)
        battle = RiftRepeatedBattle(ui, BattleOptions(1, "none", True))
        self.image = {"OCR_BattleRetry": True, "OCR_BattleResultTitle": True}
        self.transitions[(5, 5)] = ({"OCR_RiftReady": (10, 0, 10, 10)}, True)
        self.transitions[(15, 5)] = ({"Find_BattlePauseIcon": True}, True)
        battle._launch("OCR_BattleRetry", ui.frame("OCR_BattleRetry"))
        frames = ui.frames

        def observe(*args, **kwargs):
            for frame in frames(*args, **kwargs):
                yield frame
                if frame.image == {"Find_BattlePauseIcon": True}:
                    self.image = {"OCR_BattleGoLobby": True, "OCR_BattleResultTitle": True}

        with patch.object(ui, "frames", side_effect=observe):
            count, _ = battle._wait_round("OCR_BattleRetry", "OCR_RiftReady")
        self.assertEqual(count, 1)
        self.assertIsNone(ui.pending)
        self.assertEqual([call.args for call in self.controller.post_click.call_args_list], [(5, 5), (15, 5)])

    def test_rift_complete_overlay_settles_while_pause_icon_remains_visible(self):
        ui = RiftSession(self.context)
        battle = RiftRepeatedBattle(ui, BattleOptions(2, "none", True))
        self.image = {"OCR_RiftTeamStart": (5, 0, 10, 10)}
        battle_frame = {"Find_BattlePauseIcon": True}
        complete_overlay = {
            "Find_BattlePauseIcon": True,
            "OCR_RiftCompleteTitle": True,
            "OCR_BattleRetry": (1700, 970, 120, 40),
            "OCR_BattleGoLobby": (360, 965, 80, 50),
        }
        self.transitions[(10, 5)] = (battle_frame, True)
        battle._launch("OCR_RiftTeamStart", ui.frame("OCR_RiftTeamStart"))
        frames = ui.frames
        seen = 0

        def observe(*args, **kwargs):
            nonlocal seen
            for frame in frames(*args, **kwargs):
                yield frame
                seen += 1
                if seen == 1:
                    self.image = complete_overlay

        with patch.object(ui, "frames", side_effect=observe):
            count, result_frame = battle._wait_round("OCR_RiftTeamStart", "OCR_RiftReturned")
        self.assertEqual(count, 1)
        self.assertIs(result_frame.image, complete_overlay)
        self.assertIsNone(ui.pending)
        self.assertIsNotNone(ui.recognize("OCR_BattleRetry", result_frame))

    def test_rift_wait_round_allows_ten_minute_battle_and_times_out_after_base_window(self):
        ui = RiftSession(self.context)
        battle = RiftRepeatedBattle(ui, BattleOptions(1, "none", True))
        self.image = {"OCR_RiftTeamStart": (5, 0, 10, 10)}
        battle_frame = {"Find_BattlePauseIcon": True}
        settlement = {"OCR_BattleGoLobby": (360, 965, 80, 50), "OCR_RiftCompleteTitle": True}
        self.transitions[(10, 5)] = (battle_frame, True)
        battle._launch("OCR_RiftTeamStart", ui.frame("OCR_RiftTeamStart"))
        frames = ui.frames
        start_now = self.now

        def observe(*args, **kwargs):
            for frame in frames(*args, **kwargs):
                yield frame
                if self.now - start_now >= 400:
                    self.image = settlement

        with patch.object(ui, "frames", side_effect=observe):
            count, result_frame = battle._wait_round("OCR_RiftTeamStart", "OCR_RiftReturned")
        self.assertEqual(count, 1)
        self.assertIs(result_frame.image, settlement)

        # 未触发续打且持续超过基础 645s 上限时应超时退出
        self.image = {"OCR_RiftTeamStart": (5, 0, 10, 10)}
        battle._launch("OCR_RiftTeamStart", ui.frame("OCR_RiftTeamStart"))
        with self.assertRaisesRegex(BattleError, "等待龟裂战斗结算超时"):
            battle._wait_round("OCR_RiftTeamStart", "OCR_RiftReturned")

    def test_rift_resume_extends_round_timeout_with_hard_cap(self):
        ui = RiftSession(self.context)
        battle = RiftRepeatedBattle(ui, BattleOptions(1, "none", True))
        self.image = {"OCR_RiftTeamStart": (5, 0, 10, 10)}
        battle_frame = {"Find_BattlePauseIcon": True}
        resume_frame = {"OCR_RiftResume": (30, 0, 10, 10)}
        settlement = {"OCR_BattleGoLobby": (360, 965, 80, 50), "OCR_RiftCompleteTitle": True}
        self.transitions[(10, 5)] = (battle_frame, True)
        self.transitions[(35, 5)] = (battle_frame, True)
        battle._launch("OCR_RiftTeamStart", ui.frame("OCR_RiftTeamStart"))
        frames = ui.frames
        start_now = self.now
        resumed = False

        def observe(*args, **kwargs):
            nonlocal resumed
            for frame in frames(*args, **kwargs):
                yield frame
                elapsed = self.now - start_now
                if not resumed and elapsed >= 500:
                    resumed = True
                    self.image = resume_frame
                elif resumed and elapsed >= 900:
                    self.image = settlement

        with patch.object(ui, "frames", side_effect=observe):
            count, result_frame = battle._wait_round("OCR_RiftTeamStart", "OCR_RiftReturned")
        self.assertEqual(count, 1)
        self.assertIs(result_frame.image, settlement)
        self.assertIn((35, 5), [c.args for c in self.controller.post_click.call_args_list])

    def test_round_transition_backoff_resets_on_change_pending_and_non_array(self):
        dark = np.zeros((64, 64, 3), dtype=np.uint8)
        light = np.full_like(dark, 255)
        images = [light, light, light, dark, dark, dark, dark, dark, {}, {}, {}]
        intervals = []
        battle = RepeatedBattle(self.ui, BattleOptions(1, "none", True))
        self.context.run_recognition.side_effect = None
        self.context.run_recognition.return_value = None

        def frames(seconds, interval, **kwargs):
            for i, pixels in enumerate(images):
                self.image = pixels
                if i == 6:
                    self.ui.pending = PendingOperation("开战")
                if i == 8:
                    self.ui.pending = None
                yield self.ui.screen.capture()
                intervals.append(interval())

        with patch.object(self.ui, "frames", side_effect=frames), self.assertRaisesRegex(BattleError, "结算超时"):
            battle._wait_round("OCR_HuntStartButton", "OCR_HuntReady")
        self.assertEqual(intervals, [0.35, 0.35, 0.7, 0.35, 0.35, 0.7, 0.35, 0.35, 0.35, 0.35, 0.35])

    def test_pause_on_first_battle_frame_checks_blockers_only_while_pending(self):
        blockers = ["OCR_BattleBagFull", "OCR_BattleStaminaPopup"]
        for kind in (None, "开战", "补体"):
            with self.subTest(kind=kind):
                self.ui.pending = PendingOperation(kind) if kind else None
                battle = RepeatedBattle(self.ui, BattleOptions(1, "none", True))
                opening = {"Find_BattlePauseIcon": True}
                result = {"OCR_BattleGoLobby": True, "OCR_BattleClearBanner": "CLEAR"}
                self.controller.post_screencap.return_value.wait.return_value.get.side_effect = iter([opening, {}, result])
                self.context.run_recognition.reset_mock()
                count, frame = battle._wait_round("OCR_HuntStartButton", "OCR_HuntReady")
                self.assertEqual(count, 1)
                self.assertIs(frame.image, result)
                checks = self.context.run_recognition.call_args_list
                self.assertEqual([c.args[0] for c in checks if c.args[1] is opening and c.args[0] in blockers],
                                 blockers if kind else [])
                self.assertNotIn("OCR_BattleClearBanner", [c.args[0] for c in checks if c.args[1] is result])
                self.controller.post_click.assert_not_called()

    def test_retry_button_preserves_clear_evidence_after_retry_return(self):
        for returns, banner_checks in ((0, 0), (1, 1)):
            with self.subTest(returns=returns):
                battle = RepeatedBattle(self.ui, BattleOptions(1, "none", True))
                battle._retry_returns = returns
                result = {"OCR_BattleRetry": True, "OCR_BattleClearBanner": "VICTORY"}
                self.controller.post_screencap.return_value.wait.return_value.get.side_effect = iter([
                    {"Find_BattlePauseIcon": True}, {}, result,
                ])
                self.context.run_recognition.reset_mock()
                count, frame = battle._wait_round("OCR_HuntStartButton", "OCR_HuntReady")
                self.assertEqual(count, 1)
                self.assertIs(frame.image, result)
                self.assertEqual(battle._round_won, bool(returns))
                self.assertEqual(sum(c.args[0] == "OCR_BattleClearBanner" and c.args[1] is result
                                     for c in self.context.run_recognition.call_args_list), banner_checks)

    def test_repeated_battle_skips_hot_path_ocr_and_detects_settlement(self):
        for pause_on_result in (False, True):
            with self.subTest(pause_on_result=pause_on_result):
                battle = RepeatedBattle(BattleSession(self.context), BattleOptions(1, "none", True))
                opening = {"Find_BattlePauseIcon": True}
                hot_frame = opening.copy()
                result = {"OCR_BattleGoLobby": True}
                scenes = iter((opening, hot_frame))
                self.image = result
                if pause_on_result:
                    banner = {**opening, "OCR_BattleClearBanner": "CLEAR"}
                    result.update(opening)
                    self.image = banner
                    self.transitions[(5, 5)] = (result, True)
                self.controller.post_screencap.return_value.wait.return_value.get.side_effect = lambda: next(scenes, self.image)
                self.context.run_recognition.reset_mock()
                self.controller.post_click.reset_mock()

                count, frame = battle._wait_round("OCR_HuntStartButton", "OCR_HuntReady")

                self.assertEqual(count, 1)
                self.assertIs(frame.image, result)
                checked = self.context.run_recognition.call_args_list
                self.assertEqual(
                    [entry.args[0] for entry in checked if entry.args[1] is hot_frame],
                    ["Find_BattlePauseIcon", "Find_BattleAutoOff"],
                )
                self.assertEqual("HomeFlag" in {entry.args[0] for entry in checked if entry.args[1] is result},
                                 not pause_on_result)
                if pause_on_result:
                    banner_nodes = [entry.args[0] for entry in checked if entry.args[1] is banner]
                    self.assertEqual(banner_nodes.count("OCR_BattleClearBanner"), 1)
                    self.controller.post_click.assert_called_once_with(5, 5)
                else:
                    self.controller.post_click.assert_not_called()

    def test_repeated_battle_dismisses_account_rank_up_before_settlement(self):
        battle = RepeatedBattle(self.ui, BattleOptions(1, "none", True))
        self.image = {"OCR_HuntStartButton": (5, 0, 10, 10)}
        rank_up = {"OCR_AccountRankUp": (800, 930, 320, 40)}
        settlement = {"OCR_BattleGoLobby": (360, 965, 80, 50), "OCR_BattleResultTitle": True}
        self.transitions[(10, 5)] = ({"Find_BattlePauseIcon": True}, True)
        self.transitions[(960, 950)] = (settlement, True)
        battle._launch("OCR_HuntStartButton", self.ui.frame("OCR_HuntStartButton"))
        frames = self.ui.frames

        def observe(*args, **kwargs):
            for frame in frames(*args, **kwargs):
                yield frame
                if frame.image == {"Find_BattlePauseIcon": True}:
                    self.image = rank_up

        with patch.object(self.ui, "frames", side_effect=observe):
            count, result_frame = battle._wait_round("OCR_HuntStartButton", "OCR_HuntReady")
        self.assertEqual(count, 1)
        self.assertIs(result_frame.image, settlement)
        self.assertEqual([call.args for call in self.controller.post_click.call_args_list], [(10, 5), (960, 950)])

    def test_repeated_battle_allows_ten_minute_round_and_extends_on_settlement(self):
        battle = RepeatedBattle(self.ui, BattleOptions(1, "none", True))
        self.image = {"OCR_HuntStartButton": (5, 0, 10, 10)}
        battle_frame = {"Find_BattlePauseIcon": True}
        clear_banner = {"OCR_BattleClearBanner": (800, 300, 200, 60)}
        settlement = {"OCR_BattleGoLobby": (360, 965, 80, 50), "OCR_BattleResultTitle": True}
        self.transitions[(10, 5)] = (battle_frame, True)
        self.transitions[(900, 330)] = (clear_banner, True)
        battle._launch("OCR_HuntStartButton", self.ui.frame("OCR_HuntStartButton"))
        frames = self.ui.frames
        start_now = self.now

        def observe(*args, **kwargs):
            for frame in frames(*args, **kwargs):
                yield frame
                elapsed = self.now - start_now
                if elapsed >= 640 and elapsed < 660:
                    self.image = clear_banner
                elif elapsed >= 660:
                    self.image = settlement

        with patch.object(self.ui, "frames", side_effect=observe):
            count, result_frame = battle._wait_round("OCR_HuntStartButton", "OCR_HuntReady")
        self.assertEqual(count, 1)
        self.assertIs(result_frame.image, settlement)

        # 无顺延且超过 645s 基础窗口应超时
        self.image = {"OCR_HuntStartButton": (5, 0, 10, 10)}
        battle._launch("OCR_HuntStartButton", self.ui.frame("OCR_HuntStartButton"))
        with self.assertRaisesRegex(BattleError, "等待战斗结算超时"):
            battle._wait_round("OCR_HuntStartButton", "OCR_HuntReady")

    def test_rift_dismisses_account_rank_up_before_settlement(self):
        ui = RiftSession(self.context)
        battle = RiftRepeatedBattle(ui, BattleOptions(1, "none", True))
        self.image = {"OCR_RiftTeamStart": (5, 0, 10, 10)}
        rank_up = {"OCR_AccountRankUp": (800, 930, 320, 40)}
        settlement = {"OCR_BattleGoLobby": (360, 965, 80, 50), "OCR_BattleResultTitle": True}
        self.transitions[(10, 5)] = ({"Find_BattlePauseIcon": True}, True)
        self.transitions[(960, 950)] = (settlement, True)
        battle._launch("OCR_RiftTeamStart", ui.frame("OCR_RiftTeamStart"))
        frames = ui.frames

        def observe(*args, **kwargs):
            for frame in frames(*args, **kwargs):
                yield frame
                if frame.image == {"Find_BattlePauseIcon": True}:
                    self.image = rank_up

        with patch.object(ui, "frames", side_effect=observe):
            count, result_frame = battle._wait_round("OCR_RiftTeamStart", "OCR_RiftReturned")
        self.assertEqual(count, 1)
        self.assertIs(result_frame.image, settlement)
        self.assertEqual([call.args for call in self.controller.post_click.call_args_list], [(10, 5), (960, 950)])

    def test_rift_power_warning_fails_fast_and_sets_error_node(self):
        self.context.override_pipeline = Mock()
        self.image = {"OCR_RiftReady": True, "OCR_RiftTeamStart": (5, 0, 10, 10)}
        warning_screen = {
            "OCR_RiftReady": True,
            "OCR_BattlePowerWarning": True,
            "OCR_BattlePopupCancel": (20, 0, 10, 10),
        }
        self.transitions[(10, 5)] = (warning_screen, True)
        self.transitions[(25, 5)] = ({"HomeFlag": True}, True)
        with patch("agent.actions.rift_action.RiftPreparation.prepare", autospec=True,
                   side_effect=lambda preparation: preparation.ui.frame("OCR_RiftReady")):
            ok = RiftCore().run(self.context, SimpleNamespace(custom_action_param={"max_runs": 1}))
        self.assertFalse(ok)
        self.context.override_pipeline.assert_called_once_with(
            {"RiftRun": {"on_error": ["RiftPowerInsufficientFailed"]}}
        )
        self.assertEqual([call.args for call in self.controller.post_click.call_args_list], [(10, 5), (25, 5)])

    def test_rift_card_and_power_warning_regex(self):
        import jsonc

        root = Path(__file__).resolve().parents[1] / "assets" / "resource" / "pipeline"
        rift_data = jsonc.loads((root / "rift.json").read_text(encoding="utf-8"))
        battle_data = jsonc.loads((root / "common_battle.json").read_text(encoding="utf-8"))

        card_expected = rift_data["OCR_RiftCard"]["recognition"]["param"]["expected"]
        self.assertNotIn("\\u", card_expected)
        card_pat = re.compile(card_expected)
        for text in ("异界之隙", "2异界之隙", "·异界之隙"):
            self.assertIsNotNone(card_pat.search(text), text)
        for text in ("异界之隙装备额外获得几率增", "进入异界之隙"):
            self.assertIsNone(card_pat.search(text), text)
        self.assertGreaterEqual(rift_data["RiftSwipeLeft"]["post_delay"], 500)
        self.assertGreaterEqual(rift_data["RiftSwipeRight"]["post_delay"], 500)

        warn_pat = re.compile(battle_data["OCR_BattlePowerWarning"]["recognition"]["param"]["expected"])
        self.assertIsNotNone(warn_pat.search("登场的敌方战斗力比我方队伍高出许多。"))
        self.assertIsNotNone(warn_pat.search("比我方队伍高出许多。"))
        self.assertIsNone(warn_pat.search("准备战斗"))

        for path in sorted(root.glob("*.json")):
            data = jsonc.loads(path.read_text(encoding="utf-8"))
            stack = [data]
            while stack:
                item = stack.pop()
                if isinstance(item, dict):
                    expected = item.get("expected")
                    if isinstance(expected, str):
                        self.assertNotIn("\\u", expected, f"{path.name}: {expected}")
                    elif isinstance(expected, list):
                        for entry in expected:
                            if isinstance(entry, str):
                                self.assertNotIn("\\u", entry, f"{path.name}: {entry}")
                    stack.extend(item.values())
                elif isinstance(item, list):
                    stack.extend(item)

        daily_data = jsonc.loads((root / "daily_collect.json").read_text(encoding="utf-8"))
        other_tab = re.compile(daily_data["OCR_DailyOtherSummonTab"]["recognition"]["param"]["expected"])
        for text in ("神秘召唤", "月光召唤", "友情召唤"):
            self.assertIsNotNone(other_tab.search(text), text)
        free_quota = re.compile(daily_data["OCR_DailyFreeQuota"]["recognition"]["param"]["expected"])
        for text in ("可免费召唤 1/1!", "可免费召唤１／１！"):
            self.assertIsNotNone(free_quota.search(text), text)

        pvp_data = jsonc.loads((root / "arena_pvp.json").read_text(encoding="utf-8"))
        pvp_free = re.compile(pvp_data["OCR_ArenaPvpFreeRefresh"]["recognition"]["param"]["expected"])
        for text in ("免费刷新", "刷新(免费)", "刷新（免费）"):
            self.assertIsNotNone(pvp_free.search(text), text)
        pvp_cd = re.compile(pvp_data["OCR_ArenaPvpRefreshCooldown"]["recognition"]["param"]["expected"])
        for text in ("05:30", "5：30"):
            self.assertIsNotNone(pvp_cd.search(text), text)

    def test_world_boss_rechecks_count_without_repeating_start(self):
        lobby = {"OCR_WorldBossLobby": True, "OCR_WorldBossLobbyTitle": True}
        team = {"OCR_WorldBossStart": (20, 0, 10, 10), "OCR_WorldBossTeamsReady": True}
        for remaining, succeeds in (("剩余次数 1", True), ("剩余次数 2", False), ("剩余次数 0", False), ("", False)):
            with self.subTest(remaining=remaining):
                self.controller.reset_mock()
                self.image = {**lobby, "OCR_WorldBossRemaining": "剩余次数 2",
                              "OCR_WorldBossSupportEntry": (10, 0, 10, 10)}
                self.transitions.update({(15, 5): (team, True), (25, 5): ({"disconnected": True}, True),
                                         (55, 50): ({"HomeFlag": True}, True)})

                missed = 0

                def get_frame():
                    nonlocal missed
                    if self.image.get("disconnected"):
                        missed += 1
                        if missed == 10:
                            self.image = {**lobby, "OCR_WorldBossRemaining": remaining}
                    return self.image

                self.controller.post_screencap.return_value.wait.return_value.get.side_effect = get_frame
                def back_home(_key):
                    self.image = {"HomeFlag": True}
                    return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

                with (
                    patch.object(world_boss_action, "recover_battle_network") as probe,
                    patch.object(self.controller, "post_click_key", side_effect=back_home) as back,
                ):
                    self.assertEqual(world_boss_action.WorldBossCore().run(
                        self.context, SimpleNamespace(custom_action_param={"max_battles": 1}),
                    ), succeeds)
                probe.assert_not_called()
                positions = [call.args for call in self.controller.post_click.call_args_list]
                self.assertEqual(positions, [(15, 5), (25, 5), (55, 50)] if succeeds else [(15, 5), (25, 5)])
                self.assertEqual(back.call_args_list, [] if succeeds else [call(KEY_BACK)])
                self.assertTrue(self.image.get("HomeFlag"))

    def test_world_boss_retries_swallowed_challenge_after_returning_to_lobby(self):
        lobby = {
            "OCR_WorldBossLobbyTitle": True,
            "OCR_WorldBossRemainingRatio": "1/2",
            "OCR_WorldBossChallenge": (1690, 960, 150, 40),
        }
        support = {
            "OCR_WorldBossLobbyTitle": True,
            "OCR_WorldBossSupportTitle": True,
            "OCR_WorldBossSupportApply": (1610, 970, 60, 30),
        }
        configure = {"OCR_WorldBossLobbyTitle": True, "OCR_WorldBossAutoConfigure": (160, 970, 60, 30)}
        team = {"OCR_WorldBossStart": (1300, 970, 60, 30), "OCR_WorldBossTeamsReady": True}
        full_lobby = {**lobby, "OCR_WorldBossRemainingRatio": "2/2"}
        empty_lobby = {**lobby, "OCR_WorldBossRemainingRatio": "0/2"}
        result = {"OCR_WorldBossResult": True, "OCR_WorldBossResultReturn": (1710, 970, 60, 30)}
        self.image = full_lobby
        self.transitions.update({
            (1640, 985): (configure, True),
            (190, 985): (team, True),
            (1330, 985): (result, True),
        })
        challenge_times = []
        returns = iter((lobby, empty_lobby))

        def click(x, y):
            if (x, y) == (1765, 980):
                challenge_times.append(self.now)
                if len(challenge_times) != 2:
                    self.image = support
            elif (x, y) == (1740, 985):
                self.image = next(returns)
            else:
                return self.click(x, y)
            return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

        self.controller.post_click.side_effect = click
        with patch.object(world_boss_action, "recover_battle_network") as probe:
            self.assertTrue(world_boss_action._WorldBossRun()._run_daily(self.context, max_battles=2))
        probe.assert_not_called()
        self.assertEqual(len(challenge_times), 3)
        self.assertGreaterEqual(challenge_times[2] - challenge_times[1], 1.0)
        self.assertEqual(self.controller.post_click.call_args_list.count(call(1330, 985)), 2)
        forbidden = {"OCR_WorldBossRemaining", "OCR_WorldBossClosed", "OCR_WorldBossExhausted", "OCR_WorldBossSupportEntry"}
        for (node, image), _ in self.context.run_recognition.call_args_list:
            self.assertNotIn(node, forbidden)
            if image is support or image is configure:
                self.assertNotIn(node, {"OCR_WorldBossLobbyTitle", "OCR_WorldBossRemainingRatio", "OCR_WorldBossStaminaBlocked"})


if __name__ == "__main__":
    unittest.main()
