from pathlib import Path
import shutil


def copy_resources(assets_dir: Path, output_dir: Path) -> None:
    """Copy the base resource and each regional overlay into a distribution."""
    shutil.copytree(
        assets_dir / "resource", output_dir / "resource", dirs_exist_ok=True
    )
    for overlay in sorted(assets_dir.glob("resource_*")):
        if overlay.is_dir():
            shutil.copytree(overlay, output_dir / overlay.name, dirs_exist_ok=True)


def copy_agent(agent_dir: Path, output_dir: Path) -> None:
    shutil.copytree(
        agent_dir,
        output_dir / "agent",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        dirs_exist_ok=True,
    )
