import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
from weak_net import Frame, OperationStatus, PendingOperation, RecoveryGate, RecoveryStatus, Session


class WeakNetTests(unittest.TestCase):
    def setUp(self):
        self.controller = Mock()
        self.context = SimpleNamespace(tasker=SimpleNamespace(controller=self.controller, stopping=False))
        self.controller.post_click.return_value.wait.return_value.succeeded = True
        self.controller.post_swipe.return_value.wait.return_value.succeeded = False

    def test_action_invalidates_frame_and_checks_result(self):
        session = Session(self.context)
        frame = Frame(None, 1, 0)
        self.assertTrue(session.click(frame, 1, 2))
        self.assertFalse(session.click(frame, 1, 2))
        self.assertFalse(session.swipe(Frame(None, 2, 1), 1, 2, 3, 4, 5))
        self.assertEqual(session.generation, 2)

    def test_stop_prevents_action(self):
        self.context.tasker.stopping = True
        self.assertFalse(Session(self.context).click(Frame(None, 0, 0), 1, 2))
        self.controller.post_click.assert_not_called()

    def test_capture_does_not_return_cached_image_on_failure(self):
        job = self.controller.post_screencap.return_value.wait.return_value
        job.succeeded = False
        self.assertIsNone(Session(self.context).capture().image)
        job.get.assert_not_called()

    def test_gate_threshold_cooldown_and_reset(self):
        now = [10.0]
        gate = RecoveryGate(2, 5, lambda: now[0])
        recover = Mock(return_value=RecoveryStatus.OK)
        gate.check(self.context, False, recover)
        recover.assert_not_called()
        gate.check(self.context, False, recover)
        gate.check(self.context, False, recover)
        self.assertEqual(recover.call_count, 1)
        gate.check(self.context, True, recover)
        now[0] = 16
        gate.check(self.context, False, recover)
        self.assertEqual(recover.call_count, 1)
        gate.check(self.context, False, recover)
        self.assertEqual(recover.call_count, 2)

    def test_pending_defaults_uncertain(self):
        pending = PendingOperation("purchase", 2, "金币", 5, 100, 300)
        self.assertEqual(pending.status, OperationStatus.UNCERTAIN)
        self.assertIn("[待核查未决交易]", pending.log())

    def test_gate_limits_recoveries_and_does_not_probe_on_matches_or_stop(self):
        gate = RecoveryGate(threshold=1, cooldown=0, max_recoveries=2)
        recover = Mock(side_effect=(RecoveryStatus.OK,) + (RecoveryStatus.RECOVERED_IN_PLACE,) * 2)
        for expected in (RecoveryStatus.OK,) + (RecoveryStatus.RECOVERED_IN_PLACE,) * 2:
            self.assertEqual(gate.check(self.context, False, recover), expected)
        self.assertEqual(gate.check(self.context, True, recover), RecoveryStatus.OK)
        self.assertEqual(gate.check(self.context, False, recover), RecoveryStatus.FAILED)
        self.context.tasker.stopping = True
        self.assertEqual(gate.check(self.context, False, recover), RecoveryStatus.STOPPED)
        self.assertEqual(recover.call_count, 3)

    def test_recovery_ignores_failed_screenshots_after_unpaired_popup(self):
        import my_action as action
        self.context.run_recognition = Mock(side_effect=lambda node, image: SimpleNamespace(
            hit=node == "OCR_NetSystemErrorPopup", box=None,
        ))
        with patch.object(action, "_screencap", return_value=None), patch.object(action.time, "sleep"):
            self.assertEqual(action._recover_network(self.context, object()), action.NET_FAILED)
        self.assertEqual(self.context.run_recognition.call_count, 2)
        self.controller.post_click.assert_not_called()

    def test_relogin_waits_for_title_prompt_and_two_uncovered_home_frames(self):
        import my_action as action
        screens = [
            {"OCR_NetTitleScreen"},
            {"OCR_NetTitleTapToStart", "Find_StartupLobbyUncovered"},
            {"HomeFlag"},
            {"CloseLobbyClickClose"},
            {"HomeFlag"},
            {"HomeFlag"},
        ]
        self.context.run_recognition = Mock(side_effect=lambda node, image: SimpleNamespace(
            hit=node in image, box=(0, 0, 10, 10),
        ))
        with patch.object(action, "_screencap", side_effect=screens) as capture, patch.object(action.time, "sleep"):
            self.assertTrue(action._relogin_to_home(self.context, max_retries=1))
        self.assertEqual(capture.call_count, len(screens))
        self.assertEqual([c.args for c in self.controller.post_click.call_args_list], [(960, 540), (5, 5)])

    def test_shop_confirmation_failure_keeps_pending(self):
        import my_action as action
        state = action._ShopRun(1, (), False, 0, 0)
        origin = SimpleNamespace()
        self.controller.post_click.return_value.wait.return_value.succeeded = False
        shop = action.SecretShopCore()
        shop._read_shop_gold = Mock(return_value=1000000)
        with self.assertRaises(action._ShopStop):
            shop._start_purchase(self.context, state, origin, 0, "mystic", (1, 2))
        self.assertIsNotNone(state.pending)


    def test_shop_old_frame_rejected_after_scroll_and_recovery(self):
        import my_action as action
        shop = action.SecretShopCore()
        state = action._ShopRun(1, (), False, 0, 0)
        session = shop._session(self.context, state)
        view = action._ShopView(None, None, frame=Frame(None, 0, 0))
        self.controller.post_swipe.return_value.wait.return_value.succeeded = True
        shop._swipe(self.context, state, view, -1)
        with self.assertRaises(action._ShopStop):
            shop._click_view(self.context, state, view, (1, 2))
        view.frame = Frame(None, 0, session.generation)
        state.net_misses = 2
        state.net.check_or_raise = Mock(return_value=True)
        with self.assertRaises(action._ShopRescan):
            shop._network(self.context, state, None)
        with self.assertRaises(action._ShopStop):
            shop._click_view(self.context, state, view, (1, 2))
        self.controller.post_click.assert_not_called()

    def test_network_home_aborts_pending_purchase_without_replay(self):
        import my_action as action
        shop = action.SecretShopCore()
        state = action._ShopRun(1, (), False, 0, 0)
        state.pending = action._ShopTransaction(1, "mystic", None)
        state.net.check_or_raise = Mock(side_effect=action._NeedReenterHome())
        with self.assertRaises(action._ShopStop):
            shop._network(self.context, state, None, force=True)
        self.assertIsNotNone(state.pending)
        state.net.check_or_raise.assert_not_called()
        self.controller.post_click.assert_not_called()

    def test_receipt_requires_consistent_purchase_and_refresh_evidence(self):
        import my_action as action
        shop = action.SecretShopCore()
        shop._clear_view = Mock()
        shop._notify = Mock()
        view = action._ShopView(None, None, rows=(object(),))
        price = action._SHOP_KINDS["mystic"][2]
        for sold, balance, expected in ((True, 1000000-price, True),
                                        (False, 1000000, False),
                                        (True, 1000000, False),
                                        (False, 1000000-price, False)):
            with self.subTest(sold=sold, balance=balance):
                state = action._ShopRun(1, (), False, 0, 0)
                txn = action._ShopTransaction(1, "mystic", view, slot=0, gold_before=1000000, confirmed=True)
                state.pending = txn
                shop._purchase_row = Mock(return_value=object() if sold else None)
                shop._read_shop_gold = Mock(return_value=balance)
                self.assertEqual(shop._receipt(self.context, state, txn, view), expected)
                self.assertEqual(state.pending is None, expected)
        for new, balance, expected in ((True, 97, True), (False, 97, False),
                                       (True, 100, False), (True, None, False),
                                       (True, 96, False)):
            with self.subTest(new=new, balance=balance):
                state = action._ShopRun(1, (), False, 0, 0)
                txn = action._ShopTransaction(1, "refresh", view, stones=100, confirmed=True)
                state.pending = txn
                shop._new_shelf = Mock(return_value=new)
                shop._read_shop_skystones = Mock(return_value=balance)
                self.assertEqual(shop._receipt(self.context, state, txn, view), expected)
                self.assertEqual(state.pending is None, expected)

    def test_failed_confirmation_remains_pending_when_evidence_unresolved(self):
        import my_action as action
        for kind in ("mystic", "refresh"):
            with self.subTest(kind=kind):
                shop = action.SecretShopCore()
                state = action._ShopRun(1, (), False, 0, 0)
                origin = action._ShopView(np.zeros((1080, 1920, 3), dtype=np.uint8), None)
                view = action._ShopView(np.full((1080, 1920, 3), 255, dtype=np.uint8), None,
                                        frame=Frame(None, 0, 0))
                txn = action._ShopTransaction(1, kind, origin, slot=0, stones=100)
                state.pending = txn
                shop._observe = Mock(return_value=view)
                shop._confirm_box = Mock(return_value=(1, 2, 4, 4))
                shop._gold_shortage = Mock(return_value=False)
                shop._pause = Mock()
                self.controller.post_click.return_value.wait.return_value.succeeded = False
                clock = iter(range(100))
                with patch.object(action.time, "monotonic", side_effect=lambda: next(clock)):
                    with self.assertRaises(action._ShopStop):
                        shop._drive(self.context, state, txn, confirm_allowed=True)
                self.assertTrue(txn.confirmed)
                self.assertIs(state.pending, txn)
                self.assertEqual(self.controller.post_click.call_count, 1)
                self.controller.post_click.reset_mock()

    def test_common_click_failure_is_not_absence(self):
        import my_action as action
        self.context.run_recognition = Mock(return_value=SimpleNamespace(hit=True, box=(0, 0, 10, 10)))
        self.controller.post_click.return_value.wait.return_value.succeeded = False
        with self.assertRaises(action._ControllerActionFailed):
            action._find_and_click(self.context, "node", None)


if __name__ == "__main__":
    unittest.main()
