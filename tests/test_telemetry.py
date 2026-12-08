import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.core import telemetry


class TelemetryTests(unittest.TestCase):
    def test_detect_platform_android_env(self):
        with mock.patch.dict(os.environ, {"ANDROID_ROOT": "/system"}, clear=False):
            self.assertEqual(telemetry.detect_platform(), "android")

    def test_detect_version_json_and_jsonc(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "interface.json").write_text(
                '{\n  // comment\n  "version": "v2.3.4"\n}\n',
                encoding="utf-8",
            )
            self.assertEqual(telemetry.detect_version(root), "v2.3.4")

    def test_report_daily_active_dedupes_same_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "telemetry.json"
            calls: list[tuple[str, dict, float]] = []

            def fake_send(endpoint: str, payload: dict, timeout: float) -> bool:
                calls.append((endpoint, payload, timeout))
                return True

            env = {
                "E7M_TELEMETRY_STATE_FILE": str(state_file),
                "E7M_NO_TELEMETRY": "",
            }
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch.object(telemetry, "_send_ping", side_effect=fake_send),
                mock.patch.object(telemetry, "_today_shanghai", return_value="2026-12-07"),
            ):
                self.assertTrue(
                    telemetry.report_daily_active(
                        endpoint="https://e7m.kirep.top/ping",
                        async_mode=False,
                    )
                )
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0][0], "https://e7m.kirep.top/ping")
                self.assertTrue(calls[0][1]["uid"])

                # Second call on the same day must be skipped.
                self.assertFalse(
                    telemetry.report_daily_active(
                        endpoint="https://e7m.kirep.top/ping",
                        async_mode=False,
                    )
                )
                self.assertEqual(len(calls), 1)

                saved = json.loads(state_file.read_text(encoding="utf-8"))
                self.assertEqual(saved["last_date"], "2026-12-07")
                self.assertEqual(saved["uid"], calls[0][1]["uid"])

    def test_report_daily_active_respects_opt_out_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "telemetry.json"
            env = {
                "E7M_TELEMETRY_STATE_FILE": str(state_file),
                "E7M_NO_TELEMETRY": "1",
            }
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch.object(telemetry, "_send_ping") as send_mock,
            ):
                self.assertFalse(telemetry.report_daily_active(async_mode=False))
                send_mock.assert_not_called()

    def test_report_daily_active_retries_after_network_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "telemetry.json"
            env = {
                "E7M_TELEMETRY_STATE_FILE": str(state_file),
                "E7M_NO_TELEMETRY": "",
            }
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch.object(telemetry, "_today_shanghai", return_value="2026-12-07"),
                mock.patch.object(telemetry, "_send_ping", side_effect=OSError("offline")),
            ):
                self.assertFalse(telemetry.report_daily_active(async_mode=False))
                saved = json.loads(state_file.read_text(encoding="utf-8"))
                self.assertTrue(saved.get("uid"))
                self.assertNotIn("last_date", saved)


if __name__ == "__main__":
    unittest.main()
