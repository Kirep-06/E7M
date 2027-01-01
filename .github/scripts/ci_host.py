"""Validate the Windows host independently of game resources and Agent binaries."""

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

from ci_build import command, inventory

PUBLISH = Path("mfa/bin/AnyCPU/Release/win-x64/publish")


def key(inputs):
    if not all(inputs):
        raise ValueError("Incomplete Windows host identity")
    return hashlib.sha256(json.dumps(inputs).encode()).hexdigest()


def record(path, identity):
    for item in path.rglob("*"):
        if item.is_symlink() or (hasattr(item, "is_junction") and item.is_junction()):
            raise ValueError("Unexpected link in cached host")
    for name in ("MFAAvalonia.exe", "MFAAvalonia.dll", "MFAAvalonia.runtimeconfig.json"):
        if not (path / name).is_file() or not (path / name).stat().st_size:
            raise ValueError(f"Missing Windows host file {name}")
    return {"identity": identity, "sha256": inventory(path)}


def restore(cache, publish, identity):
    source = cache / "publish"
    if source.is_symlink() or (hasattr(source, "is_junction") and source.is_junction()):
        raise ValueError("Unexpected host directory link")
    if record(source, identity) != json.loads((cache / "manifest.json").read_text()):
        raise ValueError("Windows host cache mismatch")
    publish.parent.mkdir(parents=True, exist_ok=True)
    source.rename(publish)


def check_pe(path):
    with path.open("rb") as stream:
        header = stream.read(64)
        if len(header) != 64 or header[:2] != b"MZ":
            raise ValueError(f"Missing DOS header: {path}")
        stream.seek(int.from_bytes(header[60:], "little"))
        pe = stream.read(26)
        # PE signature, IMAGE_FILE_MACHINE_AMD64 and PE32+ optional header.
        if pe[:6] != b"PE\0\0\x64\x86" or pe[24:] != b"\x0b\x02":
            raise ValueError(f"Expected x64 PE: {path}")


def check_agents(assets, install):
    interface = (install / "interface.json").read_bytes()
    if interface != (assets / "interface.json").read_bytes():
        raise ValueError("Wrong packaged interface")
    config = json.loads(interface)
    agents = {"agent/go-service.exe", "agent/cpp-algo.exe"}
    if {item["child_exec"] for item in config["agent"]} != agents:
        raise ValueError("Unexpected Windows agents")
    for binary in sorted(
        agents
        | {"maafw/MaaFramework.dll", "agent/MaaAgentServer.dll", "agent/MaaUtils.dll", "agent/opencv_world4_maa.dll"}
    ):
        check_pe(install / binary)
    for name in [*config["import"], *config["languages"].values()]:
        if (assets / name).read_bytes() != (install / name).read_bytes():
            raise ValueError(f"Wrong packaged configuration: {name}")
    for entry in config["resource"]:
        for name in entry["path"]:
            if not (install / name).is_dir():
                raise ValueError(f"Missing resource directory: {name}")


def client_record(path, identity):
    if path.is_symlink():
        raise ValueError("Unexpected client link")
    check_pe(path)
    return {"identity": identity, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def main():
    env = os.environ
    mode = sys.argv[1]
    cache = Path(env["RUNNER_TEMP"]) / "windows-host"
    client_cache = cache.with_name("windows-client")
    dll = cache.parent / "agent-client/bin/RelWithDebInfo/MaaAgentClient.dll"
    cached = client_cache / dll.name
    if mode == "client-key":
        identity = key(
            [
                command("git", "-C", "framework", "rev-parse", "HEAD"),
                command("git", "-C", "agent/cpp-algo/MaaUtils", "rev-parse", "HEAD"),
                command("cmake", "--version"),
                inventory(Path("deps/lib")),
                inventory(Path("agent/cpp-algo/MaaUtils/MaaDeps")),
                env["ImageVersion"],
                env["RUNNER_ARCH"],
                env["MAAFW_VERSION"],
                env["CLIENT_INPUTS"],
            ]
        )
        with open(env["GITHUB_OUTPUT"], "a") as output:
            print(f"key=win-client-v1-{identity}", file=output)
    elif mode == "client-save":
        data = client_record(dll, env["CLIENT_KEY"])
        client_cache.mkdir()
        shutil.copyfile(dll, cached)
        (client_cache / "manifest.json").write_text(json.dumps(data))
    elif mode == "client-restore":
        if client_record(cached, env["CLIENT_KEY"]) != json.loads((client_cache / "manifest.json").read_text()):
            raise ValueError("Windows client identity or digest mismatch")
        dll.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cached, dll)
    elif mode == "agents":
        check_agents(Path("assets"), Path("install"))
    elif mode == "key":
        identity = key(
            [
                command("git", "-C", "mfa", "rev-parse", "HEAD"),
                command("dotnet", "--version"),
                env["ImageVersion"],
                env["RUNNER_ARCH"],
                env["MAAFW_VERSION"],
                env["HOST_INPUTS"],
            ]
        )
        with open(env["GITHUB_OUTPUT"], "a") as output:
            print(f"key=win-host-v1-{identity}", file=output)
    elif mode == "restore":
        restore(cache, PUBLISH, env["HOST_KEY"])
    elif mode == "save":
        data = record(PUBLISH, env["HOST_KEY"])
        # Never mix a partial download with the newly published host.
        cache.mkdir()
        shutil.copytree(PUBLISH, cache / "publish")
        (cache / "manifest.json").write_text(json.dumps(data))
    else:
        raise ValueError(mode)


if __name__ == "__main__":
    main()
