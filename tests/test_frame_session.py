import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))

from weak_net import FrameSession


class FrameSessionPollTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.controller = Mock()
        self.job = self.controller.post_screencap.return_value.wait.return_value
        self.job.succeeded = True
        self.job.get.return_value = "hit"
        self.tasker = SimpleNamespace(controller=self.controller, stopping=False)
        self.screen = FrameSession(SimpleNamespace(tasker=self.tasker), RuntimeError, clock=lambda: self.now)
        sleep = patch("weak_net.time.sleep", side_effect=self.advance)
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def advance(self, seconds):
        self.now += seconds

    def test_returns_first_matching_frame_without_sleeping_after_hit(self):
        self.job.get.side_effect = ("miss", "hit")
        frames = self.screen.poll_frames(1.0, 0.25, accept=lambda frame: frame.image == "hit")
        frame = next(frames, None)
        self.assertEqual(frame.image, "hit")
        self.assertTrue(self.screen.is_current(frame))
        self.assertEqual(self.controller.post_screencap.call_count, 2)
        self.sleep.assert_called_once_with(0.25)

    def test_timeout_clips_last_sleep_and_does_not_capture_at_deadline(self):
        frames = self.screen.poll_frames(0.375, 0.25, accept=lambda frame: False, clip_interval=True)
        self.assertIsNone(next(frames, None))
        self.assertEqual(self.controller.post_screencap.call_count, 2)
        self.assertEqual(self.sleep.call_args_list, [call(0.25), call(0.125)])

    def test_zero_timeout_skips_capture_even_when_stop_would_raise(self):
        self.tasker.stopping = True
        self.assertIsNone(next(self.screen.poll_frames(0, 0.25, stop_error=RuntimeError), None))
        self.controller.post_screencap.assert_not_called()
        self.sleep.assert_not_called()

    def test_finishes_in_flight_capture_and_keeps_interval_on_stop_by_default(self):
        def capture_image():
            self.advance(0.5)
            self.tasker.stopping = True
            return "hit"

        self.job.get.side_effect = capture_image
        interval = Mock(return_value=0.25)
        frames = self.screen.poll_frames(0.375, interval)
        self.assertEqual(next(frames).captured_at, 0.5)
        interval.assert_not_called()
        self.assertIsNone(next(frames, None))
        interval.assert_called_once_with()
        self.sleep.assert_called_once_with(0.25)
        self.controller.post_screencap.assert_called_once_with()

    def test_stop_after_capture_can_discard_frame_and_skip_sleep(self):
        def capture_image():
            self.tasker.stopping = True
            return "hit"

        self.job.get.side_effect = capture_image
        frames = self.screen.poll_frames(1.0, 0.25, check_stop_after_capture=True)
        self.assertIsNone(next(frames, None))
        self.controller.post_screencap.assert_called_once_with()
        self.sleep.assert_not_called()

    def test_capture_runtime_error_is_skipped_and_other_errors_propagate(self):
        self.job.get.side_effect = (RuntimeError("capture failed"), ValueError("invalid image"))
        with self.assertRaisesRegex(ValueError, "invalid image"):
            next(self.screen.poll_frames(1.0, 0.25))
        self.assertEqual(self.controller.post_screencap.call_count, 2)
        self.sleep.assert_called_once_with(0.25)
