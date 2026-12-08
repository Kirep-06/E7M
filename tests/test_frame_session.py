import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.core.weak_net import FrameSession


class FrameSessionPollTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.controller = Mock()
        self.job = self.controller.post_screencap.return_value.wait.return_value
        self.job.succeeded = True
        self.job.get.return_value = "hit"
        self.tasker = SimpleNamespace(controller=self.controller, stopping=False)
        self.screen = FrameSession(SimpleNamespace(tasker=self.tasker), RuntimeError, clock=lambda: self.now)
        sleep = patch("agent.core.weak_net.time.sleep", side_effect=self.advance)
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

    def test_recognition_cache_uses_frame_node_and_normalized_override(self):
        detail = SimpleNamespace(hit=True, box=(1, 2, 3, 4), all_results=[1],
                                 filtered_results=[2], best_result=2)
        recognize = self.screen.context.run_recognition = Mock(return_value=detail)
        frame = self.screen.capture()
        node = "Find_NpcSwitch"
        self.assertIs(self.screen.recognize(frame, node, {"a": 1, "b": 2}), detail)
        self.assertIs(self.screen.recognize(frame, node, {"b": 2, "a": 1}), detail)
        self.screen.recognize(frame, node, {"a": 2})
        self.screen.recognize(frame, node)
        self.screen.recognize(frame, "other")
        self.tasker.stopping = True
        self.assertIsNone(self.screen.recognize(frame, node))
        self.tasker.stopping = False
        new = self.screen.capture()
        self.assertIsNone(self.screen.recognize(frame, node))
        self.screen.recognize(new, node)
        self.assertEqual(recognize.call_count, 5)

    def test_exceptions_and_failed_captures_do_not_poison_cache(self):
        miss = SimpleNamespace(hit=False)
        recognize = self.screen.context.run_recognition = Mock(side_effect=[RuntimeError(), None, miss])
        self.job.succeeded = False
        self.assertIsNone(self.screen.recognize(self.screen.capture(), "node"))
        self.job.succeeded = True
        frame = self.screen.capture()
        with self.assertRaises(RuntimeError):
            self.screen.recognize(frame, "node")
        self.assertIsNone(self.screen.recognize(frame, "node"))
        for _ in range(2):
            self.assertIs(self.screen.recognize(frame, "node"), miss)
        self.assertEqual(recognize.call_count, 3)

    def test_action_invalidation_clear_and_recovery_drop_results(self):
        recognize = self.screen.context.run_recognition = Mock()
        for discard in (lambda f: self.screen.click(f, 1, 2), lambda f: self.screen.invalidate(),
                        lambda f: self.screen.clear(), lambda f: self.screen.recover(f, lambda *_: True)):
            frame = self.screen.capture()
            self.screen.recognize(frame, "node")
            discard(frame)
            self.assertIsNone(self.screen.recognize(frame, "node"))
        frame = self.screen.capture()
        self.screen.recognize(frame, "node")
        self.screen.recover(frame, lambda *_: False)
        self.screen.recognize(frame, "node")
        self.assertEqual(recognize.call_count, 6)

    def test_single_roi_nodes_crop_image_and_map_boxes_back(self):
        import numpy as np

        full = np.zeros((1080, 1920, 3), dtype=np.uint8)
        self.job.get.return_value = full
        self.screen.context.get_node_data = Mock(side_effect=lambda name: {
            "OCR_Small": {"recognition": {"type": "OCR", "param": {"roi": [40, 20, 240, 110]}}},
            "OCR_Large": {"recognition": {"type": "OCR", "param": {"roi": [40, 0, 1727, 1080]}}},
            "OCR_Limit": {"recognition": {"type": "OCR", "param": {"roi": [40, 0, 1728, 1080]}}},
            "And_Node": {"recognition": {"type": "And", "param": {"all_of": ["OCR_Small"]}}},
        }.get(name))

        def fake_reco(name, img, override=None):
            item = SimpleNamespace(box=[10, 15, 50, 20], text="ok")
            return SimpleNamespace(hit=True, box=(10, 15, 50, 20), best_result=item,
                                   all_results=[item], filtered_results=[item])

        recognize = self.screen.context.run_recognition = Mock(side_effect=fake_reco)
        frame = self.screen.capture()

        # 小单 ROI 节点自动裁图并映回全图坐标
        res = self.screen.recognize(frame, "OCR_Small")
        self.assertEqual(res.box, (50, 35, 50, 20))
        self.assertEqual(res.best_result.box, [50, 35, 50, 20])
        self.assertEqual(res.filtered_results[0].box, [50, 35, 50, 20])
        self.assertEqual(recognize.call_args_list[0].args[1].shape, (110, 240, 3))
        self.assertEqual(
            recognize.call_args_list[0].args[2],
            {"OCR_Small": {"recognition": {"param": {"roi": [0, 0, 240, 110]}}}},
        )

        res_large = self.screen.recognize(frame, "OCR_Large")
        self.assertEqual(res_large.box, (50, 15, 50, 20))
        self.assertEqual(recognize.call_args.args[1].shape, (1080, 1727, 3))
        for node in ("OCR_Limit", "And_Node"):
            self.screen.recognize(frame, node)
            self.assertIs(recognize.call_args.args[1], full)
