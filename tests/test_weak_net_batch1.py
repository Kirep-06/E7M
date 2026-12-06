import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
import network_recovery
from agent_common import _ControllerActionFailed, _find_and_click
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
        self.context.run_recognition = Mock(side_effect=lambda node, image: SimpleNamespace(
            hit=node == "OCR_NetSystemErrorPopup", box=None,
        ))
        with patch.object(network_recovery, "_screencap", return_value=None), patch.object(network_recovery.time, "sleep"):
            self.assertEqual(network_recovery._recover_network(self.context, object()), network_recovery.NET_FAILED)
        self.assertEqual(self.context.run_recognition.call_count, 2)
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
            self.assertTrue(network_recovery._relogin_to_home(self.context, max_retries=1))
        self.assertEqual(capture.call_count, len(screens))
        self.assertEqual([c.args for c in self.controller.post_click.call_args_list], [(960, 540), (5, 5)])

    def test_common_click_failure_is_not_absence(self):
        self.context.run_recognition = Mock(return_value=SimpleNamespace(hit=True, box=(0, 0, 10, 10)))
        self.controller.post_click.return_value.wait.return_value.succeeded = False
        with self.assertRaises(_ControllerActionFailed):
            _find_and_click(self.context, "node", None)


if __name__ == "__main__":
    unittest.main()
