import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from android.slim_agent import slim_bundle
from tools.repack_android_apk import build_pi_archive, repack_apk
from tools.verify_android_apk import verify_apk_archive


class AndroidPackagingTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_slim_only_matching_libraries_and_test_modules(self):
        bundle = self.root / "arm64-v8a/bundle"
        lib = bundle / "prefix/lib"
        dynload = lib / "python3.13/lib-dynload"
        dynload.mkdir(parents=True)
        (bundle / "agent-core.json").write_text('{"python":"3.13.15","abi":"arm64-v8a"}')
        for name in ("libcrypto.so", "libcrypto_python.so", "libssl.so",
                     "libsqlite3.so", "libsqlite3.so.0", "unrelated.so"):
            (lib / name).write_bytes(b"same")
        (lib / "libssl_python.so").write_bytes(b"diff")
        for name in ("_testcapi", "_ctypes_test", "_ssl", "_sqlite3"):
            (dynload / (name + ".so")).touch()
        slim_bundle(bundle)
        slim_bundle(bundle)
        mapping = json.loads((bundle / "library-aliases.json").read_text())
        self.assertEqual(mapping, {
            "prefix/lib/libcrypto_python.so": "prefix/lib/libcrypto.so",
            "prefix/lib/libsqlite3.so.0": "prefix/lib/libsqlite3.so",
        })
        for alias, source in mapping.items():
            self.assertFalse((bundle / alias).exists())
            self.assertEqual((bundle / source).read_bytes(), b"same")
        self.assertEqual({p.name for p in dynload.iterdir()}, {"_ssl.so", "_sqlite3.so"})
        self.assertEqual((lib / "libssl_python.so").read_bytes(), b"diff")
        self.assertTrue((lib / "unrelated.so").is_file())
        (lib / "libcrypto_python.so").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Stale"):
            slim_bundle(bundle)
        self.assertEqual((lib / "libcrypto_python.so").read_bytes(), b"changed")

    def make_apk(self, shell_abis, agent_abis):
        apk = self.root / "base.apk"
        with ZipFile(apk, "w") as archive:
            for entry in ("AndroidManifest.xml", "classes.dex", "assets/interface.json", "assets/agent/main.py"):
                archive.writestr(entry, b"")
            for abi in shell_abis:
                archive.writestr(f"lib/{abi}/libmaa.so", abi.encode())
            if agent_abis:
                data = io.BytesIO()
                with ZipFile(data, "w") as runtime:
                    for abi in agent_abis:
                        runtime.writestr(f"{abi}/bin/python3", b"python")
                archive.writestr("assets/agent/bundle.zip", data.getvalue())
        return apk

    def test_repack_release_and_default(self):
        arm = {"arm64-v8a"}
        base = self.make_apk(arm | {"x86_64"}, arm)
        with self.assertRaisesRegex(ValueError, "native ABIs"):
            verify_apk_archive(base, None, arm)
        assets = self.root / "assets"
        (assets / "agent").mkdir(parents=True)
        (assets / "interface.json").write_text("{}")
        (assets / "agent/main.py").touch()
        pi = self.root / "pi.zip"
        build_pi_archive(assets, pi)
        out = self.root / "out.apk"
        repack_apk(base, pi, out)
        with ZipFile(out) as archive:
            self.assertIn("lib/x86_64/libmaa.so", archive.namelist())
        repack_apk(base, pi, out, arm)
        verify_apk_archive(out, None, arm)
        with ZipFile(out) as archive:
            self.assertEqual(archive.read("assets/pi.zip"), pi.read_bytes())
            self.assertEqual(archive.read("lib/arm64-v8a/libmaa.so"), b"arm64-v8a")

    def test_exact_verification_requires_matching_agent_archive(self):
        arm = {"arm64-v8a"}
        for abis in (None, {"x86_64"}, arm | {"x86_64"}):
            with self.subTest(abis=abis):
                apk = self.make_apk(arm, abis)
                verify_apk_archive(apk, None)
                with self.assertRaises(ValueError):
                    verify_apk_archive(apk, None, arm)

    def test_update_config_dex_check(self):
        apk_ok = self.root / "ok.apk"
        with ZipFile(apk_ok, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"")
            archive.writestr("classes.dex", b"https://mirrorchyan.com/zh/projects?rid=E7M&source=e7m_android")
            archive.writestr("assets/interface.json", b"{}")
            archive.writestr("assets/agent/main.py", b"")
            archive.writestr("lib/arm64-v8a/libmaa.so", b"arm64-v8a")
        verify_apk_archive(apk_ok, None, check_update_config=True)

        apk_bad = self.root / "bad.apk"
        with ZipFile(apk_bad, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"")
            archive.writestr(
                "classes.dex",
                b"https://mirrorchyan.com/zh/projects?rid=E7M&source=e7m_android https://mirrorchyan.com/?source=MaaFwApp",
            )
            archive.writestr("assets/interface.json", b"{}")
            archive.writestr("assets/agent/main.py", b"")
            archive.writestr("lib/arm64-v8a/libmaa.so", b"arm64-v8a")
        with self.assertRaisesRegex(ValueError, "legacy update URL"):
            verify_apk_archive(apk_bad, None, check_update_config=True)
