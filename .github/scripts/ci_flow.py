"""Fingerprint the actual offline runtime, inside the same uv environment as the tests."""

import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
from pathlib import Path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint():
    image = [os.environ.get(key) for key in ("ImageOS", "ImageVersion", "RUNNER_OS", "RUNNER_ARCH", "MAAFW_VERSION")]
    if not all(image) or any(os.getenv(key) for key in ("E7M_ARENA_RAW", "E7M_EXPLORE_RAW")):
        raise ValueError("unidentified runner or extra fixtures")
    files = {
        str(p): digest(p) for root in ("install/agent", "install/maafw") for p in Path(root).rglob("*") if p.is_file()
    }
    if not {"install/agent/cpp-algo", "install/agent/go-service"} <= files.keys():
        raise ValueError("missing agent")
    packages = {}
    for dist in importlib.metadata.distributions():
        if not dist.files:
            raise ValueError("missing dependency metadata")
        packages[dist.name] = [
            dist.version,
            sorted((str(f), digest(dist.locate_file(f))) for f in dist.files if f.hash and ".." not in f.parts),
        ]
    data = [image, platform.release(), sys.version, os.cpu_count(), files, packages, sys.argv[1:]]
    parts = [hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest() for item in data]
    print(
        "Runtime hashes (image, kernel, Python, CPUs, agents, dependencies, shard):",
        *(x[:12] for x in parts),
        flush=True,
    )
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def main():
    key = None
    try:
        key = fingerprint()
    except (ValueError, OSError, TypeError) as exc:
        print(f"No reusable fingerprint ({type(exc).__name__})")
    if key and key == os.environ.get("EXPECTED_FLOW"):
        print(f"Reusing verified PR flow {sys.argv[1]}: {key}", flush=True)
        return
    subprocess.run([sys.executable, "-B", "tests/flow/run.py", "--ci-shard", *sys.argv[1:]], check=True)
    if key and os.environ["GITHUB_EVENT_NAME"] == "pull_request":
        receipt = Path(os.environ["RUNNER_TEMP"]) / "flow-proof.txt"
        receipt.write_text(key, encoding="ascii")
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print(f"fingerprint={key}", file=output)


if __name__ == "__main__":
    main()
