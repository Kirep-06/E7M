import sys
import unittest
from dataclasses import replace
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

    def test_shop_purchase_with_insufficient_gold_stops_before_click(self):
        import my_action as action
        shop = action.SecretShopCore()
        state = action._ShopRun(1, (), False, 0, 0)
        shop._read_shop_gold = Mock(return_value=action._SHOP_KINDS["mystic"][2] - 1)
        shop._click_view = Mock()
        with self.assertRaisesRegex(action._ShopStop, "金币不足"):
            shop._start_purchase(self.context, state, object(), 0, "mystic", (1, 2))
        self.assertIsNone(state.pending)
        shop._click_view.assert_not_called()

    def test_shop_sufficient_balance_does_not_hide_early_shortage_notice(self):
        import my_action as action
        shop = action.SecretShopCore()
        state = action._ShopRun(1, (), False, 0, 0)
        view = action._ShopView(np.zeros((1, 1, 3), dtype=np.uint8), None)
        txn = action._ShopTransaction(
            1, "mystic", view, gold_before=action._SHOP_KINDS["mystic"][2],
        )
        state.pending = txn
        shop._observe = Mock(return_value=view)
        shop._distance = Mock(return_value=0)
        shop._gold_shortage = Mock(return_value=True)
        shop._confirm_box = Mock()
        with patch.object(action.time, "monotonic", return_value=0):
            with self.assertRaisesRegex(action._ShopStop, "金币不足"):
                shop._drive(self.context, state, txn, confirm_allowed=True)
        shop._gold_shortage.assert_called_once()
        shop._confirm_box.assert_not_called()
        self.assertIsNone(state.pending)

    def test_shop_waiting_for_refresh_confirmation_skips_rows_and_network(self):
        import my_action as action
        shop = action.SecretShopCore()
        state = action._ShopRun(1, (), False, 0, 0)
        view = action._ShopView(np.zeros((1, 1, 3), dtype=np.uint8), (1, 2, 4, 4))
        txn = action._ShopTransaction(1, "refresh", view, stones=100)
        state.pending = txn
        shop._observe = Mock(return_value=view)
        shop._distance = Mock(return_value=0)
        shop._network = Mock()
        shop._pause = Mock()
        clock = iter((0, 0, 0, 0, 1, 1, 1, 3.2))
        with patch.object(action.time, "monotonic", side_effect=lambda: next(clock)):
            with self.assertRaisesRegex(action._ShopStop, "未取得可绑定的确认弹窗"):
                shop._drive(self.context, state, txn, confirm_allowed=True)
        self.assertEqual(shop._observe.call_count, 2)
        for observed in shop._observe.call_args_list:
            self.assertFalse(observed.kwargs["extract_rows"])
            self.assertTrue(observed.kwargs["skip_bg_when_obscured"])
        shop._network.assert_not_called()
        self.assertIs(state.pending, txn)

    def test_shop_refresh_probes_and_extracts_only_adjacent_clear_frames(self):
        import my_action as action
        for late in (False, True):
            with self.subTest(late=late):
                shop = action.SecretShopCore()
                state = action._ShopRun(1, (), False, 0, 0)
                origin = action._ShopView(np.zeros((1, 1, 3), dtype=np.uint8), None)
                txn = action._ShopTransaction(1, "refresh", origin, stones=100, confirmed=True)
                state.pending = txn
                views = [
                    action._ShopView(object(), None, obscured=True),
                    action._ShopView(object(), (1, 2, 4, 4)),
                    action._ShopView(object(), None, obscured=True),
                    action._ShopView(object(), (1, 2, 4, 4)),
                    action._ShopView(object(), (1, 2, 4, 4)),
                    action._ShopView(object(), (1, 2, 4, 4)),
                    action._ShopView(object(), (1, 2, 4, 4)),
                ]
                shop._observe = Mock(side_effect=views)
                shop._steady = Mock(side_effect=[False, True, True])
                shop._rows = Mock(return_value=(object(),))
                shop._steady_rows = Mock(side_effect=[False, True])
                shop._receipt = Mock(return_value=True)
                shop._network = Mock()
                times = iter((0.0, 0.2, 0.4, 0.75, 0.85, 1.25 if late else 0.95, 1.35 if late else 1.05))
                now = next(times)

                def advance(*_):
                    nonlocal now
                    now = next(times)

                shop._pause = advance
                with patch.object(action.time, "monotonic", side_effect=lambda: now):
                    self.assertIs(shop._drive(self.context, state, txn, confirm_allowed=False), views[-1])
                self.assertEqual(
                    [call.kwargs["skip_bg_when_obscured"] for call in shop._observe.call_args_list],
                    [False, True, True, False, True, True, True],
                )
                self.assertEqual(
                    [call.args for call in shop._steady.call_args_list],
                    [(views[3], views[4])] if late else list(zip(views[3:], views[4:])),
                )
                self.assertEqual([call.args[1] for call in shop._rows.call_args_list],
                                 [view.image for view in views[4:]])
                shop._receipt.assert_called_once_with(
                    self.context, state, txn, views[-1], allow_fast_balance=True, timing=None,
                )
                shop._network.assert_not_called()

    def test_shop_refresh_recovers_dispatch_after_initial_light_probes(self):
        import my_action as action
        shop = action.SecretShopCore()
        state = action._ShopRun(1, (), True, 0, 0)
        image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        state.refresh_box = (20, 20, 32, 32)
        state.chrome = image[28:44:4, 28:44:4].copy()
        state.session = Mock()
        state.session.capture.return_value = Frame(image, 0, 0)
        origin = action._ShopView(image, state.refresh_box)
        txn = action._ShopTransaction(1, "refresh", origin, stones=100)
        state.pending = txn
        confirm_box, dispatch_box = (1, 2, 4, 4), (5, 6, 4, 4)
        shop._confirm_box = Mock(return_value=confirm_box)
        shop._click_view_box = Mock()
        shop._distance = Mock(return_value=10)
        shop._network = Mock()
        times = iter((0.40, 0.71))
        now = 0.0

        def advance(*_):
            nonlocal now
            now = next(times)

        shop._pause = advance
        with (
            patch.object(action.time, "monotonic", side_effect=lambda: now),
            patch.object(action, "_find_box", side_effect=(None, dispatch_box)) as find,
            patch.object(action, "_screencap", return_value=image),
            patch.object(action, "_check_visible", return_value=False),
        ):
            with self.assertRaisesRegex(action._ShopRescan, "派遣弹窗退场"):
                shop._drive(self.context, state, txn, confirm_allowed=True)
        self.assertEqual(state.session.capture.call_count, 4)
        self.assertEqual([call.args[1] for call in find.call_args_list],
                         ["Find_ShopRefreshBtn", "Find_ShopDispatchRestart"])
        self.assertEqual([call.args[-1] for call in shop._click_view_box.call_args_list],
                         [confirm_box, dispatch_box])
        self.assertTrue(txn.confirmed)
        self.assertIs(state.pending, txn)
        shop._network.assert_not_called()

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

    def test_shop_bottom_retries_with_fresh_frame_after_zero_motion(self):
        import my_action as action
        shop = action.SecretShopCore()
        state = action._ShopRun(1, (), False, 0, 0)
        self.controller.post_swipe.return_value.wait.return_value.succeeded = True
        top, still, bottom = (
            action._ShopView(None, None, frame=Frame(None, 0, generation))
            for generation in range(3)
        )
        shop._clear_view = Mock()
        shop._wait_view = Mock(side_effect=((still, 0, 1.0), (bottom, -275, 1.0)))
        shop._cover_bottom = Mock(return_value=True)
        self.assertIs(shop._bottom(self.context, state, top), bottom)
        self.assertIs(shop._wait_view.call_args.kwargs["before"], still)
        self.assertEqual(self.controller.post_swipe.call_count, 2)
        shop._cover_bottom.assert_called_once_with(self.context, top, bottom, -275)

    def test_shop_purchase_binding_checks_shift_and_neighbor_fingerprints(self):
        import my_action as action
        shop = action.SecretShopCore()
        refresh = (1, 2, 4, 4)
        rows = []
        for index, y in enumerate((260, 480, 700)):
            fingerprint = np.full((4, 4), 60 * index, dtype=np.uint8)
            rows.append(action._ShopRow(890, y, fingerprint, fingerprint, fingerprint, fingerprint))
        origin = action._ShopView(None, refresh, rows=tuple(rows), slots=(2, 3, 4))
        for missing in (False, True):
            for offsets, mismatch, expected in (
                ((0, 0, 0), False, True),
                ((-6, 0, 6), False, True),
                ((15, 18, 21), False, True),
                ((25, 25, 25), False, False),
                ((14, 18, 22), False, False),
                ((15, 18, 21), True, False),
            ):
                with self.subTest(missing=missing, offsets=offsets, mismatch=mismatch):
                    first, target, last = (
                        replace(row, y=row.y + offset)
                        for row, offset in zip(rows, offsets)
                    )
                    if mismatch:
                        first = replace(first, icon=last.icon)
                    observed = (first, last) if missing else (first, target, last)
                    view = action._ShopView(None, refresh, rows=observed)
                    with patch.object(shop, "_sample_rows", return_value=(target,)) as sample:
                        shop._bind_purchase_rows(self.context, origin, view, 3)
                    self.assertEqual(view.slots, origin.slots if expected else ())
                    if missing and expected:
                        sample.assert_called_once_with(self.context, view.image, 890, [target.y])
                        self.assertEqual(view.rows, (first, target, last))

        edge = replace(rows[0], y=160)
        origin.rows = (edge, *rows[1:])
        shifted = tuple(replace(row, y=row.y - 18) for row in origin.rows)
        for observed in (shifted, shifted[1:]):
            with self.subTest(observed=len(observed)):
                view = action._ShopView(None, refresh, rows=observed)
                with patch.object(shop, "_sample_rows") as sample:
                    shop._bind_purchase_rows(self.context, origin, view, 2)
                self.assertEqual(view.slots, ())
                sample.assert_not_called()

    def test_shop_registration_counts_negative_correlations_in_repeat_peak(self):
        import my_action as action
        shop = action.SecretShopCore()
        reference = np.tile(np.array([-10, 10], dtype=np.float32), (990, 40))
        shop._registration_image = Mock(return_value=reference)
        for shift, peak_score, repeat_scores, expected_margin, verified in (
            (20, 0.90, (0.99, 0.99, -0.5, -0.8, -1.0), 0.964, True),
            (20, 0.99, (0.985,) * 5, 0.005, False),
            (0, 0.99, (0.985,) * 5, 0.005, True),
        ):
            with self.subTest(shift=shift, repeat_scores=repeat_scores):
                strips = []
                for index, y in enumerate(range(32, 801, 128)):
                    start, end = max(0, y - 650), min(990, y + 650 + 128)
                    corr = np.zeros((end - start - 128 + 1, 1), dtype=np.float32)
                    corr[y - start + shift] = peak_score
                    if index < len(repeat_scores):
                        corr[y - start + 216] = repeat_scores[index]
                    strips.append(corr)
                with patch.object(action.cv2, "matchTemplate", side_effect=strips):
                    dy, confidence, margin, accepted = shop._register(
                        self.context, reference, None, None,
                    )
                self.assertEqual(dy, shift)
                self.assertAlmostEqual(confidence, peak_score, places=6)
                self.assertAlmostEqual(margin, expected_margin, places=6)
                self.assertEqual(accepted, verified)

    def test_shop_network_home_aborts_pending_purchase_without_replay(self):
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

    def test_shop_receipt_requires_consistent_purchase_and_refresh_evidence(self):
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

    def test_shop_failed_confirmation_remains_pending_when_evidence_unresolved(self):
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
