"""Stage the Project Interface and resources consumed by MaaFwApp."""

import argparse
import json
from pathlib import Path
import shutil
import tempfile

import jsonc

from configure import configure_ocr_model
from package_assets import copy_agent, copy_resources


PROJECT_DIR = Path(__file__).resolve().parent.parent
STARTUP_ENTRY = "StartUp"
AGENT_ENTRY = "agent/main.py"


def prepare_interface(output_dir: Path, version: str | None) -> None:
    interface_path = PROJECT_DIR / "assets" / "interface.json"
    with interface_path.open(encoding="utf-8") as source:
        interface = jsonc.load(source)

    if interface["interface_version"] != 2:
        raise ValueError("MaaFwApp requires Project Interface V2")
    adb_controller = next(
        (controller for controller in interface["controller"] if controller["type"] == "Adb"),
        None,
    )
    if adb_controller is None or adb_controller.get("display_short_side") != 1080:
        raise ValueError("M7A requires an Adb controller with display_short_side set to 1080")

    for resource in interface["resource"]:
        for path in resource["path"]:
            resolved = (output_dir / path).resolve()
            if not resolved.is_relative_to(output_dir.resolve()) or not resolved.is_dir():
                raise ValueError(f"Resource path is missing or outside the Android bundle: {path}")

    agents = interface["agent"]
    agent_entries = agents if isinstance(agents, list) else [agents]
    if len(agent_entries) != 1 or not (output_dir / AGENT_ENTRY).is_file():
        raise ValueError(f"The Android profile requires one agent at {AGENT_ENTRY}")
    agent_entries[0]["child_exec"] = "python"
    agent_entries[0]["child_args"] = [AGENT_ENTRY]

    startup_path = output_dir / "resource" / "pipeline" / "startup.json"
    with startup_path.open(encoding="utf-8") as startup:
        startup_nodes = jsonc.load(startup)
    if STARTUP_ENTRY not in startup_nodes:
        raise ValueError(f"Startup pipeline has no {STARTUP_ENTRY} entry")
    if not any(task["entry"] == STARTUP_ENTRY for task in interface["task"]):
        interface["task"].insert(0, {"name": "启动游戏（后台）", "entry": STARTUP_ENTRY})

    if version is not None:
        interface["version"] = version
    interface["license"] = "LICENSE"
    interface["github"] = "https://github.com/Kirep-06/M7A"
    (output_dir / "interface.json").write_text(
        json.dumps(interface, ensure_ascii=False, indent=4) + "\n", encoding="utf-8"
    )


def prepare_bundle(output_dir: Path, version: str | None) -> None:
    output_dir = output_dir.resolve()
    if any(output_dir.is_relative_to(PROJECT_DIR / name) for name in ("assets", "agent")):
        raise ValueError("The Android bundle must be outside its source assets and agent directories")
    if output_dir.exists():
        raise FileExistsError(f"Choose a new output directory: {output_dir}")
    output_dir.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".m7a-android-", dir=output_dir.parent) as temp:
        staged = Path(temp) / "bundle"
        resource_dir = staged / "resource"
        copy_resources(PROJECT_DIR / "assets", staged)
        if not (resource_dir / "model" / "ocr").is_dir():
            configure_ocr_model(resource_dir)
        copy_agent(PROJECT_DIR / "agent", staged)
        shutil.copy2(PROJECT_DIR / "LICENSE", staged)
        prepare_interface(staged, version)
        staged.rename(output_dir)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new output directory for the bundled PI")
    parser.add_argument("--version", help="override the bundled PI version")
    args = parser.parse_args()
    try:
        prepare_bundle(args.output, args.version)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Android bundle preparation failed: {error}\n")
    print(f"Android bundle prepared at {args.output.resolve()}")


if __name__ == "__main__":
    main()
