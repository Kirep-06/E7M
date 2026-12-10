import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.core.agent_common import KEY_BACK, SafeReturnHome, _parse_param, parse_strict_param, safe_return_home


class ParseParamTests(unittest.TestCase):
    def test_both_modes_pass_through_dicts_and_decode_json_objects(self):
        param = {"count": 0, "enabled": False, "label": "奖励"}
        for parse in (_parse_param, parse_strict_param):
            with self.subTest(parse=parse.__name__):
                self.assertIs(parse(param), param)
                self.assertEqual(parse(' \t{"count": 0, "enabled": false, "label": "奖励"}\n'), param)

    def test_both_modes_default_empty_inputs_and_json_null(self):
        for parse in (_parse_param, parse_strict_param):
            for raw in (None, "", " \t\n", " null "):
                with self.subTest(parse=parse.__name__, raw=raw):
                    self.assertEqual(parse(raw), {})

    def test_lenient_mode_defaults_malformed_json_and_non_objects(self):
        for raw in ("{", "[]", "0", "true", '"text"', 0, [], b"{}"):
            with self.subTest(raw=raw):
                self.assertEqual(_parse_param(raw), {})

    def test_strict_mode_rejects_malformed_json_and_preserves_cause(self):
        with self.assertRaisesRegex(ValueError, "custom_action_param 不是合法 JSON") as error:
            parse_strict_param("{")
        self.assertIsInstance(error.exception.__cause__, json.JSONDecodeError)

    def test_strict_mode_rejects_non_objects(self):
        for raw in ("[]", "0", "true", '"text"', 0, [], b"{}"):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, "custom_action_param 必须为 JSON 对象"):
                    parse_strict_param(raw)

    def test_only_strict_mode_strips_whitespace_outside_json_whitespace(self):
        raw = '\u00a0{"count": 1}\u00a0'
        self.assertEqual(parse_strict_param(raw), {"count": 1})
        self.assertEqual(_parse_param(raw), {})


class SafeReturnHomeTests(unittest.TestCase):
    def setUp(self):
        self.controller = Mock()
        self.tasker = SimpleNamespace(stopping=False, controller=self.controller)
        self.context = SimpleNamespace(tasker=self.tasker, run_recognition=Mock(return_value=None))
        self.frame = object()
        self.capture = self.controller.post_screencap.return_value.wait.return_value
        self.capture.succeeded = True
        self.capture.get.return_value = self.frame
        self.key = self.controller.post_click_key.return_value.wait.return_value
        self.key.succeeded = True

    def test_stopping_skips_screenshot(self):
        self.tasker.stopping = True
        self.assertFalse(safe_return_home(self.context))
        self.assertEqual(self.controller.mock_calls, [])

    def test_home_is_checked_before_blockers_and_keys(self):
        self.context.run_recognition.return_value = SimpleNamespace(hit=True)
        self.assertTrue(safe_return_home(self.context, blocked_nodes=("Find_InBattleIcon",)))
        self.context.run_recognition.assert_called_once_with("HomeFlag", self.frame)
        self.controller.post_click_key.assert_not_called()

    def test_blocked_node_stops_without_back(self):
        self.context.run_recognition.side_effect = [None, SimpleNamespace(hit=True)]
        self.assertFalse(safe_return_home(self.context, blocked_nodes=("Find_InBattleIcon",)))
        self.assertEqual(self.context.run_recognition.call_args_list, [
            call("HomeFlag", self.frame), call("Find_InBattleIcon", self.frame),
        ])
        self.controller.post_click_key.assert_not_called()

    def test_confirms_home_with_a_new_frame_after_the_last_back(self):
        home_frame = object()
        self.capture.get.side_effect = [self.frame, home_frame]
        self.context.run_recognition.side_effect = lambda node, image: SimpleNamespace(
            hit=node == "HomeFlag" and image is home_frame,
        )
        self.assertTrue(safe_return_home(self.context, max_steps=1, step_wait=0))
        self.controller.post_click_key.assert_called_once_with(KEY_BACK)
        self.assertEqual(self.context.run_recognition.call_args, call("HomeFlag", home_frame))

    def test_cancels_exit_game_prompt_instead_of_pressing_back(self):
        home_frame = object()
        self.capture.get.side_effect = [self.frame, self.frame, home_frame, home_frame]
        def recognize(node, image):
            if image is home_frame:
                return SimpleNamespace(hit=node == "HomeFlag", box=None)
            boxes = {"OCR_ExitGamePrompt": (800, 450, 320, 35), "OCR_NetSystemConfirmBtn": (1150, 650, 80, 40),
                     "OCR_ExitGameCancel": (760, 668, 72, 42)}
            return SimpleNamespace(hit=node in boxes, box=boxes.get(node))
        self.context.run_recognition.side_effect = recognize
        click = self.controller.post_click.return_value.wait.return_value
        click.succeeded = True
        with patch("agent.core.network_recovery.time.sleep"):
            self.assertTrue(safe_return_home(self.context, max_steps=1, step_wait=0))
        self.controller.post_click.assert_called_once_with(796, 689)
        self.controller.post_click_key.assert_not_called()

    def test_stopping_during_exit_dialog_recognition_skips_click_and_back(self):
        for hit in (True, False):
            with self.subTest(hit=hit):
                self.tasker.stopping = False

                def recognize(node, image):
                    if node == "Find_ExitGameCancel":
                        self.tasker.stopping = True
                        return SimpleNamespace(hit=hit, box=(760, 668, 72, 42))
                    return None

                self.context.run_recognition.side_effect = recognize
                self.assertFalse(safe_return_home(self.context, max_steps=1, step_wait=0))
                self.assertTrue(self.tasker.stopping)
                self.controller.post_click.assert_not_called()
                self.controller.post_click_key.assert_not_called()

    def test_back_steps_are_bounded(self):
        self.assertFalse(safe_return_home(self.context, max_steps=2, step_wait=0))
        self.assertEqual(self.controller.post_click_key.call_args_list, [call(KEY_BACK), call(KEY_BACK)])
        self.assertEqual(self.controller.post_screencap.call_count, 3)

    def test_screenshot_and_key_failures_abort(self):
        self.capture.succeeded = False
        self.assertFalse(safe_return_home(self.context))
        self.capture.get.assert_not_called()
        self.controller.post_click_key.assert_not_called()

        self.capture.succeeded = True
        self.key.succeeded = False
        self.assertFalse(safe_return_home(self.context))
        self.controller.post_click_key.assert_called_once_with(KEY_BACK)
        self.assertEqual(self.controller.post_screencap.call_count, 2)

    def test_stopping_interrupts_the_wait(self):
        def stop(_seconds):
            self.tasker.stopping = True

        with (
            patch("agent.core.agent_common.time.monotonic", return_value=100.0),
            patch("agent.core.agent_common.time.sleep", side_effect=stop) as sleep,
        ):
            self.assertFalse(safe_return_home(self.context))
        sleep.assert_called_once_with(0.05)
        self.controller.post_screencap.assert_called_once_with()
        self.controller.post_click_key.assert_called_once_with(KEY_BACK)

    def test_swallows_recovery_exceptions(self):
        self.context.run_recognition.side_effect = RuntimeError("recognition unavailable")
        self.assertFalse(safe_return_home(self.context))
        self.controller.post_click_key.assert_not_called()

    def test_custom_action_preserves_failure_by_default(self):
        action = SafeReturnHome()
        self.context.run_recognition.return_value = SimpleNamespace(hit=True)
        for param, expected in (
            ("{}", False),
            ('{"fail_after_return": true}', False),
            ('{"fail_after_return": false}', True),
        ):
            with self.subTest(param=param):
                self.assertIs(action.run(self.context, SimpleNamespace(custom_action_param=param)), expected)
        self.assertEqual(self.context.run_recognition.call_count, 3)
