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


def main():
    env = os.environ
    mode = sys.argv[1]
    cache = Path(env["RUNNER_TEMP"]) / "windows-host"
    if mode == "key":
        identity = key([
            command("git", "-C", "mfa", "rev-parse", "HEAD"),
            command("dotnet", "--version"),
            env["ImageVersion"], env["RUNNER_ARCH"], env["MAAFW_VERSION"], env["HOST_INPUTS"],
        ])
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
