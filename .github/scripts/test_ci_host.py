"""A cache hit must identify the same host and retain every published file."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ci_host


class HostCacheTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name)
        self.publish = self.cache / "output" / "publish"
        self.files = self.cache / "publish"
        self.files.mkdir()
        for name in ("MFAAvalonia.exe", "MFAAvalonia.dll", "MFAAvalonia.runtimeconfig.json", "extra.dll"):
            (self.files / name).write_text(name)
        manifest = ci_host.record(self.files, "current")
        (self.cache / "manifest.json").write_text(json.dumps(manifest))

    def test_inputs(self):
        with self.assertRaises(ValueError):
            ci_host.key(["sdk", ""])
        self.assertNotEqual(ci_host.key(["sdk", "host"]), ci_host.key(["sdk", "updated"]))

    def test_restore(self):
        ci_host.restore(self.cache, self.publish, "current")
        self.assertTrue((self.publish / "extra.dll").is_file())

    def test_different_host(self):
        with self.assertRaises(ValueError):
            ci_host.restore(self.cache, self.publish, "other")
        self.assertFalse(self.publish.exists())

    def test_corrupt(self):
        (self.files / "extra.dll").write_text("modified")
        with self.assertRaises(ValueError):
            ci_host.restore(self.cache, self.publish, "current")
        self.assertFalse(self.publish.exists())

    def test_incomplete(self):
        (self.files / "MFAAvalonia.exe").unlink()
        with self.assertRaises(ValueError):
            ci_host.record(self.files, "current")


class AgentBuildTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "requires a Windows x64 Python executable")
    def test_windows_pe(self):
        ci_host.check_pe(Path(sys.executable))

    def test_client_cache(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, RUNNER_TEMP=directory, CLIENT_KEY="A"):
            dll = Path(directory, "agent-client/bin/RelWithDebInfo/MaaAgentClient.dll")
            dll.parent.mkdir(parents=True)
            # The real PE parser is covered separately on Windows.
            with patch.object(ci_host, "check_pe"), patch.object(sys, "argv", ["ci_host", "client-save"]):
                dll.write_bytes(b"client")
                ci_host.main()
                dll.unlink()
                sys.argv[1] = "client-restore"
                with patch.dict(os.environ, CLIENT_KEY="B"), self.assertRaises(ValueError):
                    ci_host.main()
                self.assertFalse(dll.exists())
                ci_host.main()
                self.assertEqual(dll.read_bytes(), b"client")
                Path(directory, "windows-client/MaaAgentClient.dll").write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    ci_host.main()

    def test_missing_architecture(self):
        with self.assertRaises(ValueError):
            ci_host.check_pe(Path(__file__))

    def test_wrong_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "interface.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "Wrong packaged interface"):
                ci_host.check_agents(Path(__file__).resolve().parents[2] / "assets", root)
