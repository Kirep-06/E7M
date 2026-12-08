import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from agent.core import (
    ClickBudget, FrameView, MotionSettler, bool_param, cancel_exit_prompt,
    crop_thumb, int_param, is_at_home, merge_config_attach, validate_keys,
)
from agent.core.weak_net import ActionOutcome, FrameSession
from agent.domains import battle_common


class ConfigTests(unittest.TestCase):
    def test_attach_defaults_and_explicit_values(self):
        config = {"one": {"attach": {"a": 1, "b": 2}}, "two": {"attach": {"a": 3, "b": 4}}}
        context = SimpleNamespace(get_node_data=config.get)
        self.assertEqual(merge_config_attach(context, {"b": False}, ("one", "missing", "two")),
                         {"a": 3, "b": False})
        self.assertEqual(config["one"]["attach"]["b"], 2)
        for helper in (merge_config_attach, int_param, bool_param, validate_keys):
            self.assertIs(getattr(battle_common, helper.__name__), helper)

    def test_validation_modes(self):
        self.assertEqual(int_param(" 02 ", "n", 2), 2)
        for value in (True, 1.5, "-1", 1):
            with self.assertRaises(ValueError):
                int_param(value, "n", 2)
        for value in ("2", 3):
            with self.assertRaises(ValueError):
                int_param(value, "n", 1, allow_string=False, maximum=2)
        self.assertFalse(bool_param(" FALSE ", "flag"))
        for value in ("off", 1, None):
            with self.assertRaises(ValueError):
                bool_param(value, "flag", strict=True)
        for value, expected in (("off", False), (1, True), ("yes", True), ("?", False)):
            self.assertIs(bool_param(value, "flag", strict=False, default=False), expected)
        validate_keys({"n": 2}, {"n"}, "测试")
        with self.assertRaisesRegex(ValueError, "a, z"):
            validate_keys({"z": 1, "a": 2}, {"n"}, "测试")


class PrimitiveTests(unittest.TestCase):
    def test_click_budget_uses_capture_and_dispatch_times(self):
        budget = ClickBudget(2, 1)
        frame = SimpleNamespace(captured_at=0)
        self.assertTrue(budget.ready(frame))
        budget.record_sent(lambda: 10)
        frame.captured_at = 10.99
        self.assertFalse(budget.ready(frame))
        frame.captured_at = 11
        self.assertTrue(budget.ready(frame))
        budget.record_sent(lambda: 12)
        frame.captured_at = 100
        self.assertFalse(budget.ready(frame))

    def test_motion_requires_a_quiet_interval_and_resets(self):
        image = np.arange(16, dtype=np.uint8).reshape(4, 4)
        first = crop_thumb(image, (1, 1, 2, 2), (1, 1))
        self.assertEqual(first.item(), 8)
        settler = MotionSettler(1, 0.5)
        self.assertFalse(settler.observe(first, 0))
        self.assertFalse(settler.observe(first + 1, 0.25))
        self.assertFalse(settler.observe(first + 2, 0.5))
        self.assertTrue(settler.observe(first + 2, 1))
        settler.reset()
        self.assertFalse(settler.observe(first, 10))

    def setUp(self):
        self.now = 0
        controller = Mock()
        controller.post_screencap.return_value.wait.return_value.get.return_value = "page"
        self.context = SimpleNamespace(tasker=SimpleNamespace(stopping=False, controller=controller),
                                       run_recognition=Mock())
        self.screen = FrameSession(self.context, RuntimeError, clock=lambda: self.now)
        self.frame = self.screen.capture()

    def test_views_share_boxes_text_and_invalidation(self):
        match = SimpleNamespace(text=" 1,200 ", box=(2, 4, 6, 8))
        self.context.run_recognition.return_value = SimpleNamespace(
            hit=True, box=None, best_result=match, filtered_results=[match],
        )
        view = self.screen.view(self.frame)
        self.assertEqual(view.box("price"), match.box)
        self.assertEqual(view.boxes("price"), [match.box])
        self.assertEqual(view.text("price"), "1,200")
        self.assertEqual(view.parse_int(self.screen.view(self.frame).words("price")), 1200)
        self.context.run_recognition.assert_called_once()
        self.assertIsNone(FrameView.parse_int(["1", "200"]))
        self.assertIsNone(FrameView.parse_int("价格12"))
        self.assertEqual(FrameView.parse_int("价格12", strict=False), 12)
        self.screen.invalidate()
        self.assertEqual(view.words("price"), [])
        self.context.run_recognition.assert_called_once()

    def test_shop_misses_are_shared_by_views_for_one_frame(self):
        screen = FrameSession(self.context, RuntimeError, cache_misses=True)
        self.context.run_recognition.return_value = None
        frame = screen.capture()
        for _ in range(2):
            self.assertFalse(screen.view(frame).visible("absent"))
        self.context.run_recognition.assert_called_once()
        self.assertFalse(screen.view(screen.capture()).visible("absent"))
        self.assertEqual(self.context.run_recognition.call_count, 2)

    def test_home_fallback_is_lazy_and_checks_exclusions(self):
        visible = {"HomeFlag", "overlay"}
        self.screen.visible = Mock(side_effect=lambda _, node: node in visible)
        self.assertFalse(is_at_home(self.screen, self.frame, exclude_nodes=("overlay",), text_fallback=True))
        self.assertEqual(self.screen.visible.call_count, 2)
        visible.clear()
        visible.add("OCR_DailyHomeMenu")
        self.assertTrue(is_at_home(self.screen, self.frame, text_fallback=True))
        visible.clear()
        fallback = ("OCR_SanctuaryLobbyEntry", "OCR_SanctuaryLobbyEpisode", "OCR_SanctuaryLobbyArena")
        visible.update(("OCR_SanctuaryLobbyEntry", "OCR_SanctuaryLobbyEpisode"))
        self.assertFalse(is_at_home(self.screen, self.frame, text_fallback=fallback))
        visible.add("OCR_SanctuaryLobbyArena")
        self.assertFalse(is_at_home(self.screen, self.frame))
        self.assertTrue(is_at_home(self.screen, self.frame, text_fallback=fallback))

    def test_cancel_requires_prompt_on_fresh_frame(self):
        prompt = "OCR_ExitGamePrompt"
        def recognize(node, image):
            return SimpleNamespace(hit=node != prompt or image == "page", box=(1, 2, 4, 4))
        self.context.run_recognition.side_effect = recognize
        controller = self.context.tasker.controller
        controller.post_screencap.return_value.wait.return_value.get.return_value = "next"
        self.now = 1
        self.assertIs(cancel_exit_prompt(self.screen, self.frame), ActionOutcome.DEFERRED)
        controller.post_click.assert_not_called()
        self.assertIsNone(cancel_exit_prompt(self.screen, self.screen.capture()))
        controller.post_screencap.return_value.wait.return_value.get.return_value = "page"
        self.assertIs(cancel_exit_prompt(self.screen, self.screen.capture()), ActionOutcome.DISPATCHED)
        controller.post_click.assert_called_once_with(3, 4)
