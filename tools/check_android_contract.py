"""Verify E7M's Android packaging contract and optional MaaFwApp patches."""

import argparse
from pathlib import Path
import subprocess
import sys

import jsonc


PROJECT_DIR = Path(__file__).resolve().parent.parent
REQUIRED_ANDROID_FILES = (
    "pi-profile.yaml",
    "build_opencv.py",
    "icon.png",
    "maafwapp-build.patch",
    "maafwapp-resolution.patch",
    "maafwapp-hide-accessibility.patch",
    "maafwapp-shizuku-readiness.patch",
    "maafwapp-update-config.patch",
)
PATCH_FILES = (
    "maafwapp-build.patch",
    "maafwapp-resolution.patch",
    "maafwapp-hide-accessibility.patch",
    "maafwapp-shizuku-readiness.patch",
    "maafwapp-update-config.patch",
)


def check_interface_contract(project_dir: Path) -> None:
    interface_path = project_dir / "assets" / "interface.json"
    with interface_path.open(encoding="utf-8") as source:
        interface = jsonc.load(source)

    if interface.get("interface_version") != 2:
        raise ValueError("MaaFwApp requires interface_version == 2")

    adb_controller = next(
        (controller for controller in interface.get("controller", []) if controller.get("type") == "Adb"),
        None,
    )
    if adb_controller is None or adb_controller.get("display_short_side") != 1080:
        raise ValueError("E7M Android contract requires an Adb controller with display_short_side == 1080")

    agents = interface.get("agent")
    agent_entries = agents if isinstance(agents, list) else ([agents] if agents else [])
    if len(agent_entries) != 1 or not (project_dir / "agent" / "main.py").is_file():
        raise ValueError("Android contract requires a single agent entry backed by agent/main.py")
    child_args = agent_entries[0].get("child_args") or []
    if not any(str(arg).replace("\\", "/").endswith("agent/main.py") for arg in child_args):
        raise ValueError(f"Android agent entry must reference agent/main.py, got child_args={child_args!r}")

    startup_path = project_dir / "assets" / "resource" / "pipeline" / "startup.json"
    with startup_path.open(encoding="utf-8") as startup:
        startup_nodes = jsonc.load(startup)
    if "StartUp" not in startup_nodes:
        raise ValueError("Startup pipeline must define the StartUp entry node")


def check_android_files(project_dir: Path) -> None:
    android_dir = project_dir / "android"
    for filename in REQUIRED_ANDROID_FILES:
        target = android_dir / filename
        if not target.is_file():
            raise FileNotFoundError(f"Missing required Android asset/script: {target}")


def check_maafwapp_patches(project_dir: Path, maafwapp_dir: Path) -> None:
    if not maafwapp_dir.is_dir():
        raise FileNotFoundError(f"MaaFwApp directory not found: {maafwapp_dir}")
    patches = [str(project_dir / "android" / name) for name in PATCH_FILES]
    subprocess.run(
        ["git", "-C", str(maafwapp_dir), "apply", "--check", *patches],
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--maafwapp-dir", type=Path, help="verify patches cleanly apply to this MaaFwApp checkout")
    parser.add_argument("--preflight-downloads", action="store_true", help="probe external Android SDK/OpenCV URLs")
    args = parser.parse_args()

    check_interface_contract(PROJECT_DIR)
    check_android_files(PROJECT_DIR)
    print("[OK] Android interface and file contract verified.", flush=True)

    if args.maafwapp_dir is not None:
        check_maafwapp_patches(PROJECT_DIR, args.maafwapp_dir)
        print("[OK] MaaFwApp patches apply cleanly.", flush=True)

    if args.preflight_downloads:
        subprocess.run(
            [sys.executable, str(PROJECT_DIR / "android" / "build_opencv.py"), "--preflight-only"],
            check=True,
        )


if __name__ == "__main__":
    main()
