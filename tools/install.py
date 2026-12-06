from pathlib import Path

import argparse
import os
import shutil
import sys

from configure import configure_ocr_model
from package_assets import copy_agent, copy_resources


working_dir = Path(__file__).parent.parent.resolve()
install_path = working_dir / Path("install")

def get_dotnet_platform_tag(os_name, arch):
    """自动检测当前平台并返回对应的dotnet平台标签"""
    if os_name == "win" and arch == "x86_64":
        platform_tag = "win-x64"
    elif os_name == "win" and arch == "aarch64":
        platform_tag = "win-arm64"
    elif os_name == "macos" and arch == "x86_64":
        platform_tag = "osx-x64"
    elif os_name == "macos" and arch == "aarch64":
        platform_tag = "osx-arm64"
    elif os_name == "linux" and arch == "x86_64":
        platform_tag = "linux-x64"
    elif os_name == "linux" and arch == "aarch64":
        platform_tag = "linux-arm64"
    else:
        print("Unsupported OS or architecture.")
        print("available parameters:")
        print("version: e.g., v1.0.0")
        print("os: [win, macos, linux, android]")
        print("arch: [aarch64, x86_64]")
        sys.exit(1)

    return platform_tag


def install_deps(os_name, arch):
    if not (working_dir / "deps" / "bin").exists():
        print('Please download the MaaFramework to "deps" first.')
        print('请先下载 MaaFramework 到 "deps"。')
        sys.exit(1)

    if os_name == "android":
        shutil.copytree(
            working_dir / "deps" / "bin",
            install_path,
            dirs_exist_ok=True,
        )
        shutil.copytree(
            working_dir / "deps" / "share" / "MaaAgentBinary",
            install_path / "MaaAgentBinary",
            dirs_exist_ok=True,
        )
    else:
        platform_tag = get_dotnet_platform_tag(os_name, arch)
        shutil.copytree(
            working_dir / "deps" / "bin",
            install_path / "runtimes" / platform_tag / "native",
            ignore=shutil.ignore_patterns(
                "*MaaDbgControlUnit*",
                "*MaaThriftControlUnit*",
                "*MaaRpc*",
                "*MaaHttp*",
                "plugins",
                "*.node",
                "*MaaPiCli*",
            ),
            dirs_exist_ok=True,
        )
        shutil.copytree(
            working_dir / "deps" / "share" / "MaaAgentBinary",
            install_path / "libs" / "MaaAgentBinary",
            dirs_exist_ok=True,
        )
        shutil.copytree(
            working_dir / "deps" / "bin" / "plugins",
            install_path / "plugins" / platform_tag,
            dirs_exist_ok=True,
        )



def install_resource(version, os_name):
    try:
        import jsonc
    except ModuleNotFoundError as e:
        raise ImportError(
            "Missing dependency 'json-with-comments' (imported as 'jsonc').\n"
            f"Install it with:\n  {sys.executable} -m pip install json-with-comments\n"
            "Or add it to your project's requirements."
        ) from e

    configure_ocr_model()

    install_path.mkdir(parents=True, exist_ok=True)
    copy_resources(working_dir / "assets", install_path)
    shutil.copy2(
        working_dir / "assets" / "interface.json",
        install_path,
    )

    with open(install_path / "interface.json", "r", encoding="utf-8") as f:
        interface = jsonc.load(f)

    interface["version"] = version

    # 修正 agent 路径：源码中 interface.json 在 assets/ 下需 ../agent，
    # 打包后 interface.json 与 agent/ 同级，改为 ./agent
    agent = interface.get("agent", {})
    if "child_args" in agent:
        agent["child_args"] = [
            arg.replace("../agent/", "./agent/") for arg in agent["child_args"]
        ]

    host_os = {"win32": "win", "darwin": "macos"}.get(sys.platform)
    if sys.platform.startswith("linux"):
        host_os = "linux"
    if (
        "CI" not in os.environ
        and "GITHUB_ACTIONS" not in os.environ
        and os_name == host_os
        and agent.get("child_exec") == "python"
    ):
        python_path = (
            ".venv/Scripts/python.exe" if host_os == "win" else ".venv/bin/python"
        )
        if (working_dir / python_path).is_file():
            agent["child_exec"] = f"../{python_path}"

    with open(install_path / "interface.json", "w", encoding="utf-8") as f:
        jsonc.dump(interface, f, ensure_ascii=False, indent=4)


def install_chores():
    shutil.copy2(
        working_dir / "README.md",
        install_path,
    )
    shutil.copy2(
        working_dir / "LICENSE",
        install_path,
    )
    for asset_name in ("logo.ico", "logo.png"):
        asset_path = working_dir / "assets" / asset_name
        if asset_path.is_file():
            shutil.copy2(asset_path, install_path / asset_name)
    logo_ico = working_dir / "assets" / "logo.ico"
    if logo_ico.is_file():
        assets_dir = install_path / "Assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(logo_ico, assets_dir / "logo.ico")


def install_agent():
    copy_agent(working_dir / "agent", install_path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stage the distribution in install/.")
    parser.add_argument("version")
    parser.add_argument("os")
    parser.add_argument("arch")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--runtime-only", action="store_true", help="stage MaaFramework only")
    modes.add_argument("--resources-only", action="store_true", help="stage project files only")
    args = parser.parse_args()

    if not args.resources_only:
        install_deps(args.os, args.arch)
    if not args.runtime_only:
        install_resource(args.version, args.os)
        install_chores()
        install_agent()

    print(f"Install to {install_path} successfully.")
