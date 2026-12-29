"""Bind an uploaded package to the original build and resolved dependencies."""

import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path


def command(*args):
    return subprocess.check_output(args, text=True, timeout=20).strip()


def inventory(directory):
    result = hashlib.sha256()
    files = sorted(p for p in directory.rglob("*") if p.is_file())
    if not files:
        raise ValueError(f"Missing inputs under {directory}")
    for path in files:
        result.update(path.relative_to(directory).as_posix().encode() + b"\0")
        with path.open("rb") as stream:
            result.update(hashlib.file_digest(stream, "sha256").digest())
    return result.hexdigest()


def main():
    target = sys.argv[1]
    env = os.environ
    data = {
        key: env[key]
        for key in (
            "GITHUB_SHA",
            "GITHUB_RUN_ID",
            "RUNNER_OS",
            "RUNNER_ARCH",
            "ImageVersion",
            "MAAFW_VERSION",
            "PACKAGE_ID",
            "PACKAGE_DIGEST",
        )
    }
    data.update(tree=command("git", "rev-parse", "HEAD^{tree}"), kernel=platform.release(), target=target)
    if target == "android":
        data.update(
            host=command("git", "-C", "Android/MaaFwApp", "rev-parse", "HEAD"),
            java=command("java", "--version"),
            ndk=env["BUILD_NDK_VERSION"],
            agent_ndk=env["AGENT_NDK_VERSION"],
            dependencies=inventory(Path.home() / ".gradle/caches/modules-2/files-2.1"),
            sdk=inventory(Path("Android/MaaFwApp/app/src/main/jniLibs/arm64-v8a")),
            agents=inventory(Path("Android/agent-dist/arm64-v8a")),
        )
    else:
        data.update(
            host=command("git", "-C", "mfa", "rev-parse", "HEAD"),
            dotnet=command("dotnet", "--version"),
            go=command("go", "version"),
            dependencies=inventory(Path("mfa/bin/AnyCPU/Release/win-x64/publish")),
            sdk=inventory(Path("deps/bin")),
            agents=inventory(Path("install/agent")),
        )
    if not all(data.values()) or command("git", "rev-parse", "HEAD") != env["GITHUB_SHA"]:
        raise ValueError("Incomplete build identity")
    payload = json.dumps(data, sort_keys=True).encode()
    Path("build-proof.json").write_bytes(payload)
    with open(env["GITHUB_OUTPUT"], "a") as output:
        print(f"hash={hashlib.sha256(payload).hexdigest()}", file=output)


if __name__ == "__main__":
    main()
