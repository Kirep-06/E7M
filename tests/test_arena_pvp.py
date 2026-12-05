import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))

from arena_pvp_action import ArenaPvpOptions, ArenaPvpSession
from battle_common import BattleError, BattleStopped
from weak_net import OperationStatus, RecoveryStatus


PLAYER_LIST = "ArenaPvpPlayerList"
OPPONENT = "OCR_ArenaPvpOpponentBattle"
CHALLENGE = "OCR_ArenaPvpChallengeBtn"
START = "ArenaPvpStart"
FIELD = "Find_BattleInProgress"
AUTO_OFF = "Find_BattleAutoOff"
OUTCOME = "OCR_ArenaPvpOutcome"
CONFIRM = "ArenaPvpResultConfirm"
FREE = "OCR_ArenaPvpFreeRefresh"
COOLDOWN = "OCR_ArenaPvpRefreshCooldown"
FLAG_OFFER = "ArenaPvpFlagOffer"
FLAG_BUY = "ArenaPvpFlagBuy"
FLAG_CANCEL = "ArenaPvpFlagCancel"
FLAG_LIMIT = "ArenaPvpFlagLimit"
FRIENDSHIP = "OCR_ArenaPvpFriendshipOption"
EQUIP = "ArenaPvpEquipPopup"
EQUIP_CONTINUE = "ArenaPvpEquipContinue"
HOME_ENTRY = "OCR_ArenaPvpHomeEntry"

BUTTONS = (AUTO_OFF, OPPONENT, CHALLENGE, START, CONFIRM, FREE, FLAG_BUY, FLAG_CANCEL, EQUIP_CONTINUE, HOME_ENTRY)
BOXES = {node: (index * 20, 0, 10, 10) for index, node in enumerate(BUTTONS)}
SELECT_OPPONENT = [(PLAYER_LIST, OPPONENT), (PLAYER_LIST, CHALLENGE), (START,)]


class ArenaPvpOptionsTests(unittest.TestCase):
    def test_defaults_and_string_parameters(self):
        self.assertEqual(ArenaPvpOptions.from_param(None), ArenaPvpOptions(5, True, 2, 2))
        options = ArenaPvpOptions.from_param(
            '{"max_runs":"0","buy_flag_with_friendship":"False","max_refreshes":0,"max_losses":"1"}'
        )
        self.assertEqual(options, ArenaPvpOptions(0, False, 0, 1))

    def test_invalid_parameters(self):
        for raw in (
            "[1]", "{", 5, {"unknown": 2}, {"max_runs": -1}, {"max_runs": True},
            {"max_refreshes": -1}, {"max_refreshes": 1.5}, {"max_losses": 0},
            {"buy_flag_with_friendship": 1}, {"buy_flag_with_friendship": "yes"},
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                ArenaPvpOptions.from_param(raw)


class ArenaPvpSessionTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        clock = patch("arena_pvp_action.time.monotonic", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        recovery = patch("battle_common.recover_battle_network", return_value=RecoveryStatus.OK)
        self.recover = recovery.start()
        self.addCleanup(recovery.stop)
        self.controller = Mock()
        self.controller.post_screencap.side_effect = self.capture
        self.controller.post_click.side_effect = self.click
        self.context = SimpleNamespace(
            tasker=SimpleNamespace(controller=self.controller, stopping=False),
            run_recognition=Mock(side_effect=self.recognize),
        )
        self.failed_clicks = set()

    def session(self, scenes, **options):
        self.scenes = iter(scenes)
        session = ArenaPvpSession(self.context, ArenaPvpOptions.from_param(options))
        session.sleep = lambda _seconds: self.advance_clock()
        return session

    def advance_clock(self):
        self.now += 1

    def capture(self):
        scene = next(self.scenes, None)
        self.assertIsNotNone(scene, "竞技场流程未在预期的画面内结束")
        if scene == "stop":
            self.context.tasker.stopping = True
            scene = ()
        self.visible = scene if isinstance(scene, dict) else dict.fromkeys(scene, "")
        self.image = np.zeros((16, 16, 3), dtype=np.uint8)
        job = SimpleNamespace(succeeded=True, get=lambda: self.image)
        return SimpleNamespace(wait=lambda: job)

    def recognize(self, node, image, _override=None):
        self.assertIs(image, self.image)
        if node in self.visible:
            return SimpleNamespace(hit=True, box=BOXES.get(node), best_result=SimpleNamespace(text=self.visible[node]))

    def click(self, x, y):
        succeeded = (x, y) not in self.failed_clicks
        return SimpleNamespace(wait=lambda: SimpleNamespace(succeeded=succeeded))

    def assert_clicks(self, *nodes):
        self.assertEqual(
            self.controller.post_click.call_args_list,
            [call(BOXES[node][0] + 5, 5) for node in nodes],
        )

    def test_select_launch_enable_auto_and_settle_once(self):
        result = {OUTCOME: "Victory", CONFIRM: "", FIELD: "", AUTO_OFF: ""}
        session = self.session(
            [*SELECT_OPPONENT, (FIELD, AUTO_OFF), (FIELD, AUTO_OFF), result, result, (PLAYER_LIST,)],
            max_runs=1,
        )
        with patch.object(session.auto_battle, "step", wraps=session.auto_battle.step) as step, \
                patch.object(session.auto_battle, "reset", wraps=session.auto_battle.reset) as reset, \
                self.assertRaisesRegex(BattleStopped, "已达场次上限"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, AUTO_OFF, CONFIRM)
        self.assertEqual(session.completed, 1)
        self.assertIsNone(session.pending)
        reset.assert_called_once_with()
        self.assertTrue(any(entry.kwargs["battle_ending"] and entry.args[0] is not None for entry in step.call_args_list))
        self.recover.assert_not_called()

    def test_loss_streak_refreshes_once_and_requires_new_list_cooldown(self):
        loss = {OUTCOME: "失败", CONFIRM: ""}
        session = self.session(
            [*SELECT_OPPONENT, loss, *SELECT_OPPONENT, loss, (PLAYER_LIST, OPPONENT, FREE),
             (PLAYER_LIST, FREE), (COOLDOWN,), (PLAYER_LIST, FREE), (PLAYER_LIST, COOLDOWN), "stop"],
            max_runs=3,
        )
        with self.assertRaisesRegex(BattleError, "任务已停止"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, CONFIRM, OPPONENT, CHALLENGE, START, CONFIRM, FREE)
        self.assertEqual((session.completed, session.refreshes, session.losses), (2, 1, 0))
        self.assertFalse(session.loss_refresh_pending)
        self.assertIsNone(session.pending)

    def test_existing_cooldown_prevents_free_refresh(self):
        session = self.session([(PLAYER_LIST, FREE, COOLDOWN)], max_runs=2)
        session.loss_refresh_pending = True
        with self.assertRaisesRegex(BattleStopped, "免费刷新已用尽"):
            session.play()
        self.assert_clicks()
        self.assertEqual(session.refreshes, 0)

    def test_purchase_enters_battle_and_uses_equip_continue_once(self):
        result = {OUTCOME: "胜利", CONFIRM: ""}
        offer = (FLAG_OFFER, FLAG_BUY, FRIENDSHIP)
        equip = (EQUIP, EQUIP_CONTINUE)
        session = self.session(
            [*SELECT_OPPONENT, offer, offer, equip, equip, (FIELD,), result, (PLAYER_LIST,)],
            max_runs=1,
        )
        with self.assertRaisesRegex(BattleStopped, "已达场次上限"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, FLAG_BUY, EQUIP_CONTINUE, CONFIRM)
        self.assertTrue(session.purchase_sent)
        self.assertEqual(session.completed, 1)
        self.assertIsNone(session.pending)
        check = next(entry for entry in self.context.run_recognition.call_args_list if entry.args[0] == FRIENDSHIP)
        self.assertEqual(check.args[2][FRIENDSHIP]["recognition"]["param"]["roi"], list(BOXES[FLAG_BUY]))

    def test_purchase_limit_and_disabled_purchase_stop_without_payment(self):
        for popup, buy_enabled, message in (
            (FLAG_LIMIT, True, "购买次数已达上限"),
            (FLAG_OFFER, False, "挑战旗帜耗尽"),
        ):
            with self.subTest(popup=popup):
                self.controller.post_click.reset_mock()
                session = self.session(
                    [*SELECT_OPPONENT, (popup, FLAG_CANCEL, FLAG_BUY, FRIENDSHIP)],
                    buy_flag_with_friendship=buy_enabled,
                )
                with self.assertRaisesRegex(BattleStopped, message):
                    session.play()
                self.assert_clicks(OPPONENT, CHALLENGE, START, FLAG_CANCEL)
                self.assertFalse(session.purchase_sent)
                self.assertIsNone(session.pending)
                self.assertTrue(session.can_return_home)

    def test_second_flag_offer_stops_after_one_successful_purchase(self):
        offer = (FLAG_OFFER, FLAG_BUY, FRIENDSHIP, FLAG_CANCEL)
        session = self.session(
            [*SELECT_OPPONENT, offer, {OUTCOME: "Win", CONFIRM: ""}, *SELECT_OPPONENT, offer],
            max_runs=2,
        )
        with self.assertRaisesRegex(BattleStopped, "挑战旗帜耗尽"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, FLAG_BUY, CONFIRM, OPPONENT, CHALLENGE, START, FLAG_CANCEL)
        self.assertEqual(session.completed, 1)
        self.assertIsNone(session.pending)

    def test_recovery_home_reserves_unverified_launch_without_replay(self):
        self.recover.return_value = RecoveryStatus.RETURNED_HOME
        self.failed_clicks.add((BOXES[START][0] + 5, 5))
        session = self.session([*SELECT_OPPONENT, (START,), (START,), (START,)], max_runs=1)
        session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START)
        self.recover.assert_called_once()
        self.assertTrue(session.home_confirmed)
        self.assertEqual((session.completed, session.uncertain_runs), (0, 1))
        self.assertIsNone(session.pending)

    def test_recovery_home_reenters_if_run_budget_remains(self):
        self.recover.return_value = RecoveryStatus.RETURNED_HOME
        session = self.session(
            [*SELECT_OPPONENT, (), (), (), ("HomeFlag", HOME_ENTRY), *SELECT_OPPONENT,
             {OUTCOME: "Win", CONFIRM: ""}, (PLAYER_LIST,)],
            max_runs=2,
        )
        with self.assertRaisesRegex(BattleStopped, "已达场次上限"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, HOME_ENTRY, OPPONENT, CHALLENGE, START, CONFIRM)
        self.assertEqual((session.completed, session.uncertain_runs), (1, 1))

    def test_unverified_purchase_blocks_cleanup_even_after_recovery_home(self):
        self.recover.return_value = RecoveryStatus.RETURNED_HOME
        offer = (FLAG_OFFER, FLAG_BUY, FRIENDSHIP)
        session = self.session([*SELECT_OPPONENT, offer, offer, offer, offer], max_runs=2)
        with self.assertRaisesRegex(BattleError, "操作结果未核实"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, FLAG_BUY)
        self.recover.assert_called_once()
        self.assertTrue(session.home_confirmed)
        self.assertEqual(session.uncertain_runs, 1)
        self.assertEqual((session.pending.kind, session.pending.status), ("购旗", OperationStatus.UNCERTAIN))
        self.assertFalse(session.can_return_home)
        self.assertFalse(session.return_home())

    def test_unverified_refresh_preserves_budget_after_recovery_in_place(self):
        self.recover.return_value = RecoveryStatus.RECOVERED_IN_PLACE
        free_list = (PLAYER_LIST, FREE)
        session = self.session([free_list] * 5)
        session.losses = 2
        session.loss_refresh_pending = True
        with self.assertRaisesRegex(BattleStopped, "已保留本次刷新额度"):
            session.play()
        self.assert_clicks(FREE)
        self.recover.assert_called_once()
        self.assertEqual((session.refreshes, session.losses), (1, 2))
        self.assertEqual((session.pending.kind, session.pending.status), ("免费刷新", OperationStatus.UNCERTAIN))
        self.assertFalse(session.can_return_home)


if __name__ == "__main__":
    unittest.main()
