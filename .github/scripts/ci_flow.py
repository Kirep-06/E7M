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
    image = [os.environ.get(key) for key in ("RUNNER_OS", "RUNNER_ARCH", "MAAFW_VERSION")]
    image += [
        os.getenv("ImageOS") or digest(Path("/etc/os-release")),  # noqa: SIM112 - runner variable
        os.getenv("ImageVersion") or digest(Path("/imagegeneration/imagedata.json")),  # noqa: SIM112
    ]
    if not all(image) or any(os.getenv(key) for key in ("E7M_ARENA_RAW", "E7M_EXPLORE_RAW")):
        raise ValueError("unidentified runner or extra fixtures")
    files = {
        str(p): digest(p) for root in ("install/agent", "install/maafw") for p in Path(root).rglob("*") if p.is_file()
    }
    if not {"install/agent/cpp-algo", "install/agent/go-service"} <= files.keys():
        raise ValueError("missing agent")
    packages = {}
    for dist in importlib.metadata.distributions():
        if not dist.name or not dist.version or dist.name in packages:
            raise ValueError("ambiguous dependency metadata")
        packages[dist.name] = dist.version
    if not {"maafw", "numpy", "pillow", "json5"} <= {name.lower() for name in packages}:
        raise ValueError(f"missing dependency metadata: {sorted(packages)}")
    # Include native extensions and the actual imported packages. uv also creates
    # transient dist-info files, launchers and bytecode with machine-specific paths.
    contents = []
    for root in (Path(entry) for entry in sys.path if entry.endswith("site-packages")):
        contents.append(
            {
                str(p.relative_to(root)): digest(p)
                for p in root.rglob("*")
                if p.is_file() and p.suffix != ".pyc" and not p.relative_to(root).parts[0].endswith(".dist-info")
            }
        )
    if not any(contents):
        raise ValueError("empty dependency tree")
    data = [image, platform.release(), sys.version, os.cpu_count(), files, [packages, contents], sys.argv[1:]]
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
        print(f"No reusable fingerprint ({type(exc).__name__}: {exc})")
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
