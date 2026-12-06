import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
from agent_common import _parse_param, parse_strict_param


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
