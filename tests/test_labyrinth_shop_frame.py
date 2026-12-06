import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
from labyrinth_shop_action import Frame
from weak_net import ActionOutcome, FrameSession


class LabyrinthShopFrameTests(unittest.TestCase):
    def test_row_recognition_shares_session_cache_until_capture_input_or_recovery(self):
        image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        controller = Mock()
        controller.post_screencap.return_value.wait.return_value.get.return_value = image
        recognize = Mock(return_value=SimpleNamespace(hit=True, box=(1, 2, 3, 4)))
        context = SimpleNamespace(tasker=SimpleNamespace(stopping=False, controller=controller),
                                  run_recognition=recognize)
        screen = FrameSession(context, RuntimeError, clock=lambda: 0)
        frame = Frame(screen, screen.capture())
        row = (300, 200, 60, 30)
        self.assertEqual(frame.box("Price", row), (301, 202, 3, 4))
        Frame(screen, frame.frame).result("Price", row)
        recognize.assert_called_once()
        self.assertEqual(recognize.call_args.args[1].nbytes, 5400)
        frame.result("Price", (300, 250, 60, 30))
        frame.result("Price", row, "TemplateMatch")
        frame.result("Title")
        self.assertEqual(len(recognize.call_args.args), 2)
        self.assertEqual(recognize.call_count, 4)

        fresh = Frame(screen, screen.capture())
        self.assertIsNone(frame.result("Price", row))
        self.assertEqual(fresh.box("Price", row), (301, 202, 3, 4))
        self.assertFalse(screen.recover(fresh.frame, lambda *_: False))
        box = fresh.box("Price", row)
        self.assertEqual(recognize.call_count, 6)
        reverify = Mock()
        self.assertIs(fresh.dispatch_box(box, reverify), ActionOutcome.DISPATCHED)
        self.assertIsNone(fresh.result("Price", row))
        self.assertIs(fresh.dispatch_box(box, reverify), ActionOutcome.DEFERRED)
        reverify.assert_not_called()
        controller.post_click.assert_called_once_with(302, 204)
        self.assertEqual(recognize.call_count, 6)
