import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.core import network_recovery
from agent.core.weak_net import Frame, OperationStatus, PendingOperation, RecoveryGate, RecoveryStatus, Session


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

    def test_login_detection_stops_after_first_matching_node(self):
        nodes = ["Find_NetAgreement", "Find_NetLoginAnnouncement", "OCR_NetTitleScreen", "WaitAnnouncement"]
        image = object()
        for hit in [*nodes, None]:
            with self.subTest(hit=hit):
                check = Mock(side_effect=lambda node, img: SimpleNamespace(hit=node == hit))
                self.context.run_recognition = check
                self.assertEqual(network_recovery._is_login_or_title_state(self.context, image), hit is not None)
                expected = nodes[:nodes.index(hit) + 1] if hit else nodes
                self.assertEqual([c.args for c in check.call_args_list], [(n, image) for n in expected])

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
        gate = RecoveryGate(threshold=1, cooldown=0)
        recover = Mock(side_effect=(RecoveryStatus.OK,) + (RecoveryStatus.RECOVERED_IN_PLACE,) * 2)
        for expected in (RecoveryStatus.OK,) + (RecoveryStatus.RECOVERED_IN_PLACE,) * 2:
            self.assertEqual(gate.check(self.context, False, recover), expected)
        self.assertEqual(gate.check(self.context, True, recover), RecoveryStatus.OK)
        gate.budget.failures = 3
        self.assertEqual(gate.check(self.context, False, recover), RecoveryStatus.FAILED)
        self.context.tasker.stopping = True
        self.assertEqual(gate.check(self.context, False, recover), RecoveryStatus.STOPPED)
        self.assertEqual(recover.call_count, 3)

    def test_recovery_ignores_failed_screenshots_after_unpaired_popup(self):
        self.context.run_recognition = Mock(side_effect=lambda node, image: SimpleNamespace(
            hit=node == "OCR_NetSystemErrorPopup", box=None,
        ))
        now = [0.0]
        with patch.object(network_recovery, "_screencap", return_value=None), patch.object(
            network_recovery.time, "monotonic", side_effect=lambda: now[0]
        ), patch.object(network_recovery.time, "sleep", side_effect=lambda dt: now.__setitem__(0, now[0] + dt)):
            result = network_recovery.recover_episode(self.context, object(), full_body=True)
            self.assertEqual(result.status, RecoveryStatus.FAILED)
        self.assertEqual([item.args[0] for item in self.context.run_recognition.call_args_list], [
            "OCR_NetSystemConfirmBtn", "OCR_ExitGamePrompt", "OCR_NetSystemErrorPopup",
        ])
        self.controller.post_click.assert_not_called()

    def test_relogin_waits_for_title_prompt_and_two_uncovered_home_frames(self):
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
        with patch.object(network_recovery, "_screencap", side_effect=screens) as capture, patch.object(network_recovery.time, "sleep"):
            self.assertEqual(network_recovery.recover_episode(self.context, capture(), retry_kind="title").status,
                             RecoveryStatus.RETURNED_HOME)
        self.assertEqual(capture.call_count, len(screens))
        self.assertEqual([c.args for c in self.controller.post_click.call_args_list], [(960, 540), (5, 5)])

    def test_slow_negative_probe_cools_down_from_completion(self):
        now = [0.0]

        def probe(*args, **kwargs):
            now[0] += 14.5
            return network_recovery.RecoveryResult(RecoveryStatus.OK, False, "none", 14.5)

        with patch.object(network_recovery.time, "monotonic", side_effect=lambda: now[0]), patch.object(
            network_recovery, "recover_episode", side_effect=probe,
        ) as recover:
            guard = network_recovery._NetGuard()
            for start in (0, 14.5, 16.9, 17.0):
                now[0] = start
                guard.check(self.context, object())
            self.assertEqual(recover.call_count, 2)

    def test_title_requires_sustained_miss_and_has_independent_cooldown(self):
        image = object()
        now = [0]
        self.context.run_recognition = Mock(return_value=None)
        with patch.object(network_recovery.time, "monotonic", side_effect=lambda: now[0]), patch.object(
            network_recovery, "_is_login_or_title_state", return_value=False,
        ) as title:
            guard = network_recovery._NetGuard(min_interval=0)
            for now[0], count in ((0, 0), (3.9, 0), (4, 1), (7, 1), (9, 2)):
                guard.check(self.context, image)
                self.assertEqual(title.call_count, count)
            guard.check(self.context, image, force=True)
            self.assertEqual(title.call_count, 3)
            title.assert_called_with(self.context, image)

    def test_sparse_probes_keep_miss_until_business_progress(self):
        now = [0]
        self.context.run_recognition = Mock(side_effect=lambda node, image: SimpleNamespace(
            hit=node == "OCR_NetTitleScreen", box=(0, 0, 10, 10),
        ))
        with patch.object(network_recovery.time, "monotonic", side_effect=lambda: now[0]), patch.object(
            network_recovery, "_screencap", return_value={"HomeFlag"},
        ) as capture, patch.object(network_recovery.time, "sleep", side_effect=lambda dt: now.__setitem__(0, now[0] + dt)):
            def recognize(node, image):
                hit = node == ("HomeFlag" if isinstance(image, set) else "OCR_NetTitleScreen")
                return SimpleNamespace(hit=hit, box=(0, 0, 10, 10))
            self.context.run_recognition.side_effect = recognize
            guard = network_recovery._NetGuard()
            for start, reconnect in ((0, False), (6, True), (9, False), (16, False), (22, True)):
                now[0] = start
                if start == 16:
                    guard.mark_progress()
                expected = RecoveryStatus.RETURNED_HOME if reconnect else RecoveryStatus.OK
                self.assertEqual(guard.check(self.context, object()), expected)
            self.assertEqual(capture.call_count, 4)

    def test_failed_or_empty_capture_cools_down_from_completion(self):
        for fails in (True, False):
            with self.subTest(fails=fails):
                now = [0]

                def capture(_):
                    now[0] += 6
                    if fails:
                        raise RuntimeError("截屏失败")

                with patch.object(network_recovery.time, "monotonic", side_effect=lambda: now[0]), patch.object(
                    network_recovery, "_screencap", side_effect=capture,
                ) as screenshot:
                    guard = network_recovery._NetGuard()
                    if fails:
                        with self.assertRaises(RuntimeError):
                            guard.check(self.context)
                    else:
                        guard.check(self.context)
                    now[0] += 2.4
                    self.assertEqual(guard.check(self.context), RecoveryStatus.OK)
                    screenshot.assert_called_once()

    def test_body_evidence_finds_late_button_and_verifies_two_home_frames(self):
        now = [0]
        body, button = "OCR_NetSystemErrorPopup", "OCR_NetSystemConfirmBtn"
        initial, late, post = {body}, {body, button}, {"HomeFlag"}
        self.context.run_recognition = Mock(side_effect=lambda n, img: SimpleNamespace(
            hit=n in img, box=(0, 0, 10, 10),
        ))
        with patch.object(network_recovery.time, "monotonic", side_effect=lambda: now[0]), patch.object(
            network_recovery.time, "sleep",
        ), patch.object(network_recovery, "_screencap", side_effect=[late, post, post]):
            guard = network_recovery._NetGuard(min_interval=0)
            now[0] = 9.99
            self.assertEqual(guard.check(self.context, initial), RecoveryStatus.OK)
            self.assertNotIn(body, [c.args[0] for c in self.context.run_recognition.call_args_list])
            now[0] = 10
            self.assertEqual(guard.check(self.context, initial, evidence=network_recovery._PopupEvidence(initial, "system", None)),
                             RecoveryStatus.RETURNED_HOME)
        checked = [c.args[0] for c in self.context.run_recognition.call_args_list if c.args[1] is post]
        self.assertNotIn("OCR_NetInGameDisconnect", checked)
        self.assertIn("OCR_NetTitleScreen", checked)
        self.controller.post_click.assert_called_once_with(5, 5)


if __name__ == "__main__":
    unittest.main()
