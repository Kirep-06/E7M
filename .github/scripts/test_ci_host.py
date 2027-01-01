"""A cache hit must identify the same host and retain every published file."""

import json
import tempfile
import unittest
from pathlib import Path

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
