import os
import sys
from pathlib import Path


def use_portable_maa_libraries():
    package = Path(__file__).resolve().parent.parent
    embedded_python = package / "python" / "python.exe"
    if sys.platform == "win32" and Path(sys.executable).resolve() == embedded_python:
        os.environ["MAAFW_BINARY_PATH"] = str(package / "runtimes" / "win-x64" / "native")


def find_agent_python():
    current_python = Path(sys.executable)
    configured_python = os.environ.get("E7M_PYTHON") or os.environ.get("M7A_PYTHON")
    if configured_python:
        candidate = Path(configured_python).absolute()
        if candidate.is_file() and not candidate.samefile(current_python):
            return candidate

    script_path = Path(sys.argv[0])
    script_dirs = (
        script_path.resolve(strict=False).parent,
        script_path.absolute().parent,
        Path(__file__).resolve().parent,
    )
    roots = dict.fromkeys(
        root
        for directory in script_dirs
        for root in (directory, directory.parent, directory.parent.parent)
    )
    python_paths = (
        ".venv/Scripts/python.exe",
        ".venv/bin/python",
        "venv/Scripts/python.exe",
        "venv/bin/python",
        "python/python.exe",
        "python/bin/python3",
    )
    for root in roots:
        for python_path in python_paths:
            candidate = root / python_path
            if not candidate.is_file() or candidate.samefile(current_python):
                continue

            env_dir = candidate.parent
            if env_dir.name in ("Scripts", "bin"):
                env_dir = env_dir.parent
            if (env_dir / "Lib/site-packages/maa").is_dir() or any(
                package.is_dir()
                for package in env_dir.glob("lib/python*/site-packages/maa")
            ):
                return candidate
    return None


use_portable_maa_libraries()
try:
    from maa.agent.agent_server import AgentServer
    from maa.toolkit import Toolkit
except ModuleNotFoundError as error:
    if error.name != "maa":
        raise

    if sys.platform == "android":
        sys.exit("Android Agent 运行时缺少 maa 模块，请检查 APK 中的 Agent 内核。")

    if os.environ.get("E7M_AGENT_REEXEC") != "1":
        candidate = find_agent_python()
        if candidate is not None:
            import subprocess

            result = subprocess.run(
                [str(candidate), *sys.argv],
                env={**os.environ, "E7M_AGENT_REEXEC": "1"},
            )
            sys.exit(result.returncode)

    print(
        f"当前 Python（{sys.executable}）缺少 maa 模块。请运行 "
        "pip install -r tools/requirements.txt，或在 interface.json 中配置 "
        "agent.child_exec，指向已安装 maafw 的 Python。",
        file=sys.stderr,
    )
    sys.exit(1)

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.core import agent_common
from agent.core import network_recovery
from agent.actions import arena_npc_action
from agent.actions import sanctuary_action
from agent.actions import guild_action
from agent.actions import daily_collect_action
from agent.actions import secret_shop_action
from agent.actions import hunt_action
from agent.actions import altar_action
from agent.actions import rift_action
from agent.actions import side_story_action
from agent.actions import pet_daily_action
from agent.actions import daily_shop_action
from agent.actions import labyrinth_shop_action
from agent.actions import world_boss_action
from agent.actions import arena_pvp_action
from agent.actions import auto_story_action
from agent.actions import abyss_action
from agent.actions import artena_forge_action
from agent.core import telemetry


def main():
    Toolkit.init_option("./")
    telemetry.report_daily_active()

    if len(sys.argv) < 2:
        print("Usage: python main.py <socket_id>")
        print("socket_id is provided by AgentIdentifier.")
        sys.exit(1)
        
    socket_id = sys.argv[-1]

    AgentServer.start_up(socket_id)
    AgentServer.join()
    AgentServer.shut_down()


if __name__ == "__main__":
    main()
