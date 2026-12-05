import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))

import battle_common
import world_boss_action
from battle_common import BattleError, BattleOptions, BattleReturnedHome, BattleSession, RepeatedBattle
from hunt_action import HuntCore
from rift_action import RiftRepeatedBattle, RiftSession
from weak_net import OperationStatus, RecoveryStatus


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
            patcher = patch.object(battle_common.time, name, side_effect=callback)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.probe = Mock(return_value=RecoveryStatus.OK)
        patcher = patch.object(battle_common, "recover_battle_network", self.probe)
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

    def test_pending_battle_launch_only_observes_and_keeps_evidence(self):
        self.image = {"Start": True}
        self.transitions[(5, 5)] = ({}, True)
        battle = RepeatedBattle(self.ui, BattleOptions(1, "none", True, False))
        battle._launch("Start", self.ui.frame("Start"))
        pending = self.ui.pending
        for _ in range(5):
            self.advance(1)
            self.assertIsNotNone(self.ui.frame("Find_BattlePauseIcon"))
        self.assertIs(self.ui.pending, pending)
        self.assertFalse(self.ui.can_return_home)
        self.probe.assert_not_called()
        self.controller.post_click.assert_called_once_with(5, 5)

    def setup_refill(self, confirmation_succeeds, after):
        self.image = {"OCR_BattleStaminaPopup": True, "OCR_BattleRefillLeif": (10, 0, 10, 10), "readings": ("5/150",)}
        confirmation = {
            "OCR_BattleSpendDialog": True,
            "OCR_BattleSpendLeif": True,
            "OCR_BattlePopupConfirm": (20, 0, 10, 10),
            "readings": ("5/150", "持有生命之叶 10"),
        }
        self.transitions[(15, 5)] = (confirmation, True)
        self.transitions[(25, 5)] = (after, confirmation_succeeds)
        return RepeatedBattle(self.ui, BattleOptions(1, "leif", True, False))

    def test_refill_confirmation_failure_is_uncertain(self):
        battle = self.setup_refill(False, {})
        with self.assertRaisesRegex(BattleError, "发送失败"):
            battle._refill(self.ui.frame(), "Start")
        self.assertEqual(self.ui.pending.status, OperationStatus.UNCERTAIN)
        self.assertEqual(self.ui.pending.currency, "leif")
        self.assertFalse(self.ui.return_home())
        self.assertEqual(self.controller.post_click.call_count, 2)
        self.controller.post_click_key.assert_not_called()

    def test_refill_popup_disappearance_without_resource_change_is_uncertain(self):
        battle = self.setup_refill(True, {"Start": True, "readings": ("5/150", "持有生命之叶 10")})
        with self.assertRaisesRegex(BattleError, "缺少可核实"):
            battle._refill(self.ui.frame(), "Start")
        self.assertEqual(self.ui.pending.status, OperationStatus.UNCERTAIN)
        self.assertFalse(self.ui.can_return_home)
        self.assertEqual(self.controller.post_click.call_count, 2)

    def test_refill_verifies_changed_stamina_on_returned_entry(self):
        battle = self.setup_refill(True, {"Start": True, "readings": ("85/150",)})
        self.assertFalse(battle._refill(self.ui.frame(), "Start"))
        self.assertIsNone(self.ui.pending)
        self.assertEqual(self.controller.post_click.call_count, 2)

    def test_refill_confirmation_rejects_a_different_currency_on_same_frame(self):
        battle = self.setup_refill(True, {})
        self.transitions[(15, 5)][0]["OCR_BattleMentionSkystone"] = True
        with self.assertRaisesRegex(BattleError, "其他货币"):
            battle._refill(self.ui.frame(), "Start")
        self.controller.post_click.assert_called_once_with(15, 5)

    def test_launch_with_debit_but_no_battle_cannot_be_replayed(self):
        start = "OCR_HuntStartButton"
        self.image = {start: True, "readings": ("60/150",)}
        self.transitions[(5, 5)] = ({start: True, "readings": ("40/150",)}, False)
        battle = RepeatedBattle(self.ui, BattleOptions(2, "none", True, False))
        with self.assertRaisesRegex(BattleError, "未看到新战斗"):
            battle.run(lambda: self.ui.frame(start), start, "Returned")
        self.assertEqual(self.ui.pending.status, OperationStatus.UNCERTAIN)
        self.assertEqual(self.ui.pending.evidence["扣体后"], (40, 150))
        with self.assertRaisesRegex(BattleError, "上一次开战结果未核实"):
            battle._launch(start, self.ui.frame(start))
        self.controller.post_click.assert_called_once_with(5, 5)

    def test_hunt_failed_launch_never_runs_cleanup(self):
        self.image = {"OCR_HuntStartButton": True}
        self.transitions[(5, 5)] = (self.image, False)
        with patch("hunt_action.HuntPreparation.prepare", autospec=True,
                   side_effect=lambda preparation: preparation.ui.frame("OCR_HuntStartButton")):
            self.assertFalse(HuntCore().run(self.context, SimpleNamespace(custom_action_param={"max_runs": 1})))
        self.controller.post_click.assert_called_once_with(5, 5)
        self.controller.post_click_key.assert_not_called()

    def test_rift_failed_retry_does_not_click_ready(self):
        ui = RiftSession(self.context)
        battle = RiftRepeatedBattle(ui, BattleOptions(1, "none", True, False))
        retry = "OCR_BattleRetry"
        self.image = {retry: True, "OCR_BattleResultTitle": True}
        self.transitions[(5, 5)] = ({"OCR_RiftReady": (10, 0, 10, 10)}, False)
        battle._launch(retry, ui.frame(retry))
        with self.assertRaisesRegex(BattleError, "未看到新战斗"):
            battle._wait_round(retry, 0)
        self.assertEqual(ui.pending.status, OperationStatus.UNCERTAIN)
        self.controller.post_click.assert_called_once_with(5, 5)

    def test_rift_acknowledged_retry_can_open_verified_ready_page(self):
        ui = RiftSession(self.context)
        battle = RiftRepeatedBattle(ui, BattleOptions(1, "none", True, False))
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
            count, _ = battle._wait_round("OCR_BattleRetry", 0)
        self.assertEqual(count, 1)
        self.assertIsNone(ui.pending)
        self.assertEqual([call.args for call in self.controller.post_click.call_args_list], [(5, 5), (15, 5)])

    def test_world_boss_rechecks_count_without_retrying_pending_start(self):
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
                with patch.object(world_boss_action, "recover_battle_network") as probe:
                    self.assertEqual(world_boss_action.WorldBossCore().run(
                        self.context, SimpleNamespace(custom_action_param={"max_battles": 1}),
                    ), succeeds)
                probe.assert_not_called()
                positions = [call.args for call in self.controller.post_click.call_args_list]
                self.assertEqual(positions, [(15, 5), (25, 5), (55, 50)] if succeeds else [(15, 5), (25, 5)])
                self.controller.post_click_key.assert_not_called()


if __name__ == "__main__":
    unittest.main()
