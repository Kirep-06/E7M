"""Fingerprint the actual offline runtime, including the dynamically resolved Nodes engine."""

import hashlib
import importlib.metadata
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

import ci_plan


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def node_dependencies():
    version, folder = json.loads(subprocess.check_output(["node", ".github/scripts/ci_nodes.mjs"], timeout=90))
    root = Path(folder)
    for name in ("maa-node", "maa-node-linux-x64"):
        if json.loads((root / "@maaxyz" / name / "package.json").read_text())["version"] != version:
            raise ValueError("unexpected maa-node dependency")
    trees = []
    for directory in (root, Path("node_modules")):
        files = {}
        for path in directory.rglob("*"):
            if path == Path("node_modules/.pnpm-workspace-state-v1.json"):
                state = json.loads(path.read_bytes())
                state.pop("lastValidatedTimestamp", None)
                files[str(path)] = state
                continue
            if path == Path("node_modules/.modules.yaml"):
                # Remove only pnpm's wall-clock prune time. Preserve install settings and paths.
                files[str(path)] = [line for line in path.read_text().splitlines() if not line.startswith("prunedAt:")]
                continue
            if path.is_symlink():
                files[str(path)] = str(path.readlink())
            elif path.is_file():
                files[str(path)] = digest(path)
        if not files:
            raise ValueError("empty node dependency tree")
        trees.append(files)
    os.environ["E7M_CI_MAA_NODE"] = version
    plan = subprocess.check_output(
        [
            "node",
            "--experimental-strip-types",
            "--input-type=module",
            "-e",
            "import {fetchCases,nodePlanDigest} from './tests/scripts/loader.mts';"
            "console.log(nodePlanDigest(await fetchCases()))",
        ],
        text=True,
        timeout=60,
    ).splitlines()[-1]
    if not re.fullmatch("[0-9a-f]{64}", plan):
        raise ValueError("missing node plan")
    os.environ["E7M_NODE_PLAN"] = plan
    return [
        plan,
        version,
        digest(Path(subprocess.check_output(["which", "node"], text=True).strip())),
        subprocess.check_output(["pnpm", "--version"], text=True),
        trees,
    ]


def selection_args():
    selection = os.environ.get("COVERAGE", "all")
    return [selection] if ci_plan.modules(selection) else []


def runner_identity(suite):
    event = os.environ.get("GITHUB_EVENT_NAME")
    ref = os.environ.get("GITHUB_REF", "")
    dev = (
        (event == "pull_request" and os.getenv("GITHUB_BASE_REF") == "dev")
        or (event == "push" and ref == "refs/heads/dev")
        or (event == "workflow_dispatch" and ref.startswith("refs/heads/ci/"))
    )
    kernel = platform.release()
    cpus = os.cpu_count()
    if not kernel or not cpus:
        raise ValueError("unknown runner")
    # Only the standard offline functional suites can ignore runner maintenance.
    # Keep the strict identity for release, custom runtimes and future suites.
    if (
        dev
        and suite in {"flow", "nodes"}
        and os.getenv("E7M_BALANCE_FLOW") == "true"
        and os.getenv("RUNNER_OS") == "Linux"
        and os.getenv("RUNNER_ARCH") == "X64"
        and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted"
    ):
        major, _, _ = kernel.partition(".")
        libc = os.confstr("CS_GNU_LIBC_VERSION")
        if not major.isdecimal() or not libc:
            raise ValueError("unknown Linux runtime")
        return ["dev-offline", libc], major, "any"
    version = os.getenv("ImageVersion") or digest(Path("/imagegeneration/imagedata.json"))  # noqa: SIM112
    return version, kernel, cpus


def runtime(suite, shard=None):
    version, kernel, cpus = runner_identity(suite)
    image = [os.environ.get(key) for key in ("RUNNER_OS", "RUNNER_ARCH", "MAAFW_VERSION")]
    image += [
        os.getenv("ImageOS") or digest(Path("/etc/os-release")),  # noqa: SIM112 - runner variable
        version,
    ]
    if not all(image) or any(os.getenv(key) for key in ("E7M_ARENA_RAW", "E7M_EXPLORE_RAW")):
        raise ValueError("unidentified runner or extra fixtures")
    files = {
        str(p): digest(p) for root in ("install/agent", "install/maafw") for p in Path(root).rglob("*") if p.is_file()
    }
    if not {"install/agent/cpp-algo", "install/agent/go-service"} <= files.keys():
        raise ValueError("missing agent")
    dependencies = node_dependencies() if suite == "nodes" else flow_dependencies()
    if suite == "nodes" and os.environ["E7M_NODE_SHARD"] != (shard or "/".join(sys.argv[2:])):
        raise ValueError("inconsistent node shard")
    if suite == "flow" and os.getenv("E7M_BALANCE_FLOW") == "true":
        manifest = subprocess.check_output(
            [sys.executable, "-B", "tests/flow/run.py", "--ci-plan", *selection_args()], timeout=60
        ).splitlines()[-1]
        plan = json.loads(manifest)
        if len(plan) != ci_plan.flow_count(os.environ.get("COVERAGE", "all")) or not all(plan):
            raise ValueError("incomplete Flow plan")
        os.environ["E7M_FLOW_PLAN"] = hashlib.sha256(manifest).hexdigest()
        print("Flow manifest", os.environ["E7M_FLOW_PLAN"], flush=True)
        dependencies.append(os.environ["E7M_FLOW_PLAN"])
    data = [image, kernel, sys.version, cpus, files, dependencies]
    parts = [hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest() for item in data]
    return parts


def fingerprint(parts, arguments):
    parts = [*parts, hashlib.sha256(json.dumps(arguments).encode()).hexdigest()]
    print(
        "Runtime hashes (image, kernel, Python, CPUs, agents, dependencies, shard):",
        *(x[:12] for x in parts),
        flush=True,
    )
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def flow_dependencies():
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
    return [packages, contents]


def verify_offline(suite):
    coverage = os.environ["COVERAGE"]
    expected = json.loads(os.environ["PROOFS"])
    if set(expected) != ci_plan.expected(coverage) or runner_identity(suite)[2] != "any":
        raise ValueError("incomplete or nonstandard offline runtime")
    parts = None
    for item in ci_plan.shards(coverage):
        if item["suite"] != suite:
            continue
        index, total = str(item["index"]), str(item["total"])
        if suite == "nodes":
            os.environ.pop("E7M_NODE_PLAN", None)
            os.environ["E7M_NODE_SHARD"] = f"{index}/{total}"
            parts = runtime(suite, os.environ["E7M_NODE_SHARD"])
        elif parts is None:
            parts = runtime(suite)
        key = fingerprint(parts, [suite, index, total])
        if key != expected[f"{suite}-{index}"]:
            raise ValueError(f"runtime or manifest changed for {suite}-{index}")
        print(f"Verified PR {suite}-{index}", flush=True)


def main():
    os.environ.pop("E7M_CI_MAA_NODE", None)
    os.environ.pop("E7M_FLOW_PLAN", None)
    os.environ.pop("E7M_NODE_PLAN", None)
    if sys.argv[1:] in (["--offline", "flow"], ["--offline", "nodes"]):
        verify_offline(sys.argv[2])
        return
    if sys.argv[1:] == ["--verify-flow"]:
        if os.getenv("E7M_BALANCE_FLOW") != "true":
            raise ValueError("unexpected comparison environment")
        # One complete local runtime per job. Only whole shard fingerprints leave the runner.
        parts = runtime("flow")
        total = ci_plan.flow_count(os.environ["COVERAGE"])
        keys = [fingerprint(parts, ["flow", str(index), str(total)]) for index in range(total)]
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print(f"runner{int(os.environ['SLOT'])}={json.dumps(keys)}", file=output)
        return
    suite, index, total = sys.argv[1:]
    key = None
    try:
        key = fingerprint(runtime(suite), sys.argv[1:])
    except (IndexError, KeyError, ValueError, OSError, TypeError, subprocess.SubprocessError) as exc:
        print(f"No reusable fingerprint ({type(exc).__name__}: {exc})")
    if key and key == os.environ.get("EXPECTED_PROOF"):
        print(f"Reusing verified PR {suite} {index}: {key}", flush=True)
        return
    if suite == "nodes":
        subprocess.run(["pnpm", "test"], check=True)
    elif suite == "flow":
        subprocess.run(
            [sys.executable, "-B", "tests/flow/run.py", "--ci-shard", index, total, *selection_args()], check=True
        )
    else:
        raise ValueError(suite)
    if key and os.environ["GITHUB_EVENT_NAME"] == "pull_request":
        receipt = Path(os.environ["RUNNER_TEMP"]) / "test-proof.txt"
        receipt.write_text(key, encoding="ascii")
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print(f"fingerprint={key}", file=output)


if __name__ == "__main__":
    main()
