"""Verify built Android APKs (structure, manifest flags, native ABIs, and optional ADB boot smoke)."""

import argparse
import io
from pathlib import Path
import re
import subprocess
import time
import zipfile


REQUIRED_ABIS = ("arm64-v8a",)
EXPECTED_UPDATE_URL = b"https://mirrorchyan.com/zh/projects?rid=E7M&source=e7m_android"
LEGACY_UPDATE_URLS = (
    b"https://mirrorchyan.com/?source=MaaFwApp",
    b"https://mirrorchyan.com?rid=MFAAvalonia",
)
FATAL_LOGCAT_MARKERS = ("FATAL EXCEPTION", "Permission Denial", "UnsatisfiedLinkError")
LEGACY_STORAGE_TRUE_RE = re.compile(
    r"requestLegacyExternalStorage[^=\n]*=(?:\(type\s+0x[0-9a-fA-F]+\))?(0xffffffff|0x1|true)\b",
    re.IGNORECASE,
)


def verify_agent_archive(archive: zipfile.ZipFile, expected: set[str]) -> None:
    bundle = "assets/agent/bundle.zip"
    if bundle not in archive.namelist():
        raise ValueError(f"APK is missing {bundle}")
    with archive.open(bundle) as stream, zipfile.ZipFile(stream) as runtime:
        abis = {entry.filename.split("/", 1)[0] for entry in runtime.infolist() if not entry.is_dir()}
        if abis != expected:
            raise ValueError(f"{bundle} Agent ABIs {sorted(abis)}, expected {sorted(expected)}")


def verify_apk_archive(
    apk_path: Path,
    aapt2: str | None,
    exact_abis: set[str] | None = None,
    check_update_config: bool = False,
) -> None:
    if not apk_path.is_file():
        raise FileNotFoundError(f"APK not found: {apk_path}")

    with zipfile.ZipFile(apk_path) as archive:
        names = archive.namelist()
        expected = exact_abis or set(REQUIRED_ABIS)
        if exact_abis is not None:
            verify_agent_archive(archive, exact_abis)
        pi_names: list[str] | None = None
        if "assets/pi.zip" in names:
            with zipfile.ZipFile(io.BytesIO(archive.read("assets/pi.zip"))) as pi_archive:
                pi_names = pi_archive.namelist()
        dex_entries = [name for name in names if name.startswith("classes") and name.endswith(".dex")]
        if check_update_config:
            dex_blobs = [archive.read(name) for name in dex_entries]
            if not any(EXPECTED_UPDATE_URL in blob for blob in dex_blobs):
                raise ValueError(f"{apk_path.name} DEX is missing expected update URL")
            for legacy in LEGACY_UPDATE_URLS:
                if any(legacy in blob for blob in dex_blobs):
                    raise ValueError(
                        f"{apk_path.name} DEX still contains legacy update URL: {legacy.decode()}"
                    )

    if "AndroidManifest.xml" not in names:
        raise ValueError(f"{apk_path.name} is missing AndroidManifest.xml")
    if not any(name.startswith("classes") and name.endswith(".dex") for name in names):
        raise ValueError(f"{apk_path.name} is missing DEX bytecode")

    native_abis = {name.split("/")[1] for name in names if re.fullmatch(r"lib/[^/]+/.+", name)}
    if exact_abis is not None and native_abis != exact_abis:
        raise ValueError(f"{apk_path.name} native ABIs {sorted(native_abis)}, expected {sorted(exact_abis)}")
    for abi in expected:
        prefix = f"lib/{abi}/"
        if not any(name.startswith(prefix) and name.endswith(".so") for name in names):
            raise ValueError(f"{apk_path.name} is missing native .so libraries for {abi}")

    if pi_names is not None:
        if "interface.json" not in pi_names:
            raise ValueError(f"{apk_path.name} is missing interface.json inside assets/pi.zip")
        if "agent/main.py" not in pi_names:
            raise ValueError(f"{apk_path.name} is missing agent/main.py inside assets/pi.zip")
    else:
        if not any(
            (name.startswith("assets/") and name.endswith("/interface.json")) or name == "assets/interface.json"
            for name in names
        ):
            raise ValueError(f"{apk_path.name} is missing bundled interface.json under assets/")
        if not any(
            (name.startswith("assets/") and name.endswith("/agent/main.py")) or name == "assets/agent/main.py"
            for name in names
        ):
            raise ValueError(f"{apk_path.name} is missing bundled agent/main.py under assets/")

    if aapt2:
        result = subprocess.run(
            [aapt2, "dump", "xmltree", str(apk_path), "--file", "AndroidManifest.xml"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        if not LEGACY_STORAGE_TRUE_RE.search(result.stdout):
            raise ValueError(f"{apk_path.name} must enable requestLegacyExternalStorage=true in AndroidManifest.xml")

    print(f"[OK] Verified APK structure: {apk_path.name} ({apk_path.stat().st_size} bytes)", flush=True)


def run_adb_smoke(apk_path: Path, adb: str, serial: str, package_name: str, wait_seconds: int) -> None:
    base = [adb, "-s", serial]
    subprocess.run([*base, "install", "-r", "-d", str(apk_path)], check=True)
    subprocess.run([*base, "logcat", "-c"], check=True)
    subprocess.run(
        [*base, "shell", "monkey", "-p", package_name, "-c", "android.intent.category.LAUNCHER", "1"],
        check=True,
    )
    time.sleep(wait_seconds)

    pid_check = subprocess.run(
        [*base, "shell", "pidof", package_name],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if pid_check.returncode != 0 or not pid_check.stdout.strip():
        raise RuntimeError(f"App process {package_name} is not running after {wait_seconds}s")

    pids = pid_check.stdout.strip().split()
    logs = subprocess.run(
        [*base, "logcat", "-d", "-v", "time"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    lines = logs.stdout.splitlines()
    for idx, line in enumerate(lines):
        if not any(marker in line for marker in FATAL_LOGCAT_MARKERS):
            continue
        context_block = "\n".join(lines[idx : idx + 6])
        if package_name in context_block or any(f"({pid})" in line or f" {pid} " in line for pid in pids):
            raise RuntimeError(f"Detected fatal logcat error for {package_name}:\n{context_block}")

    print(f"[OK] ADB boot smoke passed for {apk_path.name} ({package_name})", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apks", nargs="+", type=Path, help="APK paths to verify")
    parser.add_argument("--aapt2", help="path to aapt2 binary for AndroidManifest inspection")
    parser.add_argument("--adb", default="adb", help="path to adb binary")
    parser.add_argument("--adb-serial", help="optional connected device/emulator serial for install+boot smoke")
    parser.add_argument("--package-name", default="com.aliothmoon.maafw", help="Android package name for ADB smoke")
    parser.add_argument("--wait-seconds", type=int, default=5, help="seconds to wait before checking process survival")
    parser.add_argument("--exact-abis", action="append", metavar="ABI", help="exact native ABI set (repeatable)")
    parser.add_argument(
        "--check-update-config",
        action="store_true",
        help="verify DEX contains expected E7M update URL and no legacy link",
    )
    args = parser.parse_args()

    for apk in args.apks:
        verify_apk_archive(
            apk,
            args.aapt2,
            set(args.exact_abis) if args.exact_abis else None,
            check_update_config=args.check_update_config,
        )
        if args.adb_serial:
            run_adb_smoke(apk, args.adb, args.adb_serial, args.package_name, args.wait_seconds)


if __name__ == "__main__":
    main()
