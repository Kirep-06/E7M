"""Select E7M checks from the complete Git diff, including both sides of moves."""

import json
import os
import subprocess
from pathlib import Path

import ci_evidence

ALL = {"resource", "test", "go", "lint", "windows", "android"}
LANGUAGES = {"c-cpp", "go", "python"}
BUILD = {"windows", "android"}
FORMAT_CONFIG = {".markdownlint.json", ".markdownlintignore", ".prettierignore", ".prettierrc.mjs"}
# Git diff -I ignores a change only when every removed and added line matches.
LINGUIST_ONLY = (
    r"^[[:blank:]]*(#.*|[a-zA-Z0-9_./*-]+"
    r"([[:blank:]]+([-!]?)linguist-(detectable|generated|vendored|documentation|language)"
    r"(=[^[:space:]]+)?)+[[:blank:]]*)?$"
)
WORKFLOWS = {
    "check": {"resource"},
    "test": {"test"},
    "go-check": {"go"},
    "lint": {"lint"},
    "install": {"windows", "test"},
    "android": {"android", "test"},
    "release": ALL,
    "nightly": ALL,
    "ci": ALL,
    "codeql": set(),
}
ANDROID = {
    "tools/build_android_agents.py",
    "tools/build_android_wsl.sh",
    "tools/prepare_android_host.py",
    "tools/verify_android_release.py",
}
RESOURCE = {
    "maatools.config.mts",
    "package.json",
    "pnpm-lock.yaml",
    "tools/check_android_profile.py",
    "tools/test_check_android_profile.py",
    "tools/validate_schema.py",
}


def checks(path):
    if path.startswith("assets/"):
        return {"resource", "test"} | BUILD
    if path.startswith("docs/img/"):
        return {"windows"}
    if path in FORMAT_CONFIG or path.endswith(".md") or path.startswith(("docs/", ".agents/", ".vscode/")):
        return set()
    if path.startswith("tests/"):
        return {"test"}
    if path.startswith("agent/go-service/"):
        return BUILD | {"test", "go"}
    if path.startswith("agent/cpp-algo/"):
        return BUILD | {"test"}
    if path == "Android/profile.yaml":
        return {"android", "resource"}
    if path.startswith("Android/") or path in ANDROID:
        return {"android"}
    if path.startswith(("tools/setup/", "tools/patches/mfa-")) or path in {
        "tools/prepare_windows_host.py",
        "tools/E7M.ico",
    }:
        return {"windows"}
    if path == "tools/pipeline-generate/scene-tests.mjs":
        return BUILD | {"resource", "test"}
    if path in RESOURCE or path.startswith(("tools/schema/", "tools/parser/", "tools/pipeline-generate/")):
        return {"resource", "test"}
    if path.startswith(".github/workflows/"):
        return WORKFLOWS.get(Path(path).stem, set())
    if path.startswith((".github/scripts/ci_", ".github/actions/")):
        return ALL
    if path == ".github/scripts/sign_debug.sh":
        return {"android"}
    if path.startswith(".github/scripts/"):
        if path == ".github/scripts/maintenance.py":
            return {"test"}
        if path == ".github/scripts/resources.mjs":
            return BUILD
    if path.startswith(".github/"):
        return set()
    return ALL


def select(paths, *, release=False):
    jobs = ALL.copy() if release else set()
    languages = LANGUAGES.copy() if release else set()
    for path in paths:
        jobs.update(checks(path))
        if path.endswith(".md"):
            continue
        if path.startswith("agent/go-service/") or path.endswith(".go"):
            languages.add("go")
        if path.startswith("agent/cpp-algo/") or path.endswith((".cpp", ".cc", ".c", ".h", ".hpp")):
            languages.add("c-cpp")
        if path.endswith(".py") or path in {"pyproject.toml", "uv.lock", ".python-version"}:
            jobs.add("lint")
            languages.add("python")
        if path in {".github/workflows/codeql.yml", ".github/workflows/ci.yml", ".github/scripts/ci_scope.py"}:
            languages.update(LANGUAGES)
    return sorted(jobs), sorted(languages)


def requires_regression(path):
    return (
        path.startswith(
            (
                ".github/workflows/",
                ".github/actions/",
                ".github/scripts/ci_",
                "tests/scripts/",
                "agent/go-service/common/",
                "agent/go-service/pkg/",
                "agent/go-service/taskersink/",
                "agent/cpp-algo/source/Common/",
                "assets/resource/pipeline/Common/",
                "assets/resource/pipeline/SceneManager/",
            )
        )
        or (path.startswith("tests/flow/") and not path.endswith(".json"))
        or (Path(path).parent == Path("agent/go-service") and path.endswith(".go"))
    )


def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    pr = event.get("pull_request")
    probe = None
    dispatch = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    nightly = dispatch and event["inputs"].get("full") == "true"
    if nightly:
        if os.environ["GITHUB_REF"] != "refs/heads/dev" or event["inputs"].get("compare_pr"):
            raise SystemExit("Full regression requires dev without a PR comparison")
        release = False
    elif dispatch:
        if not os.environ["GITHUB_REF"].startswith("refs/heads/ci/"):
            raise SystemExit("Comparison is restricted to ci/* branches")
        probe = str(int(event["inputs"]["compare_pr"]))
        base = ci_evidence.git("rev-parse", "origin/dev")
        diff = base + "..HEAD"
        release = False
    elif pr:
        diff = pr["base"]["sha"] + "..." + pr["head"]["sha"]
        release = (
            pr["base"]["ref"] == "main"
            and pr["head"]["ref"] == "dev"
            and pr["head"]["repo"]["full_name"] == os.environ["GITHUB_REPOSITORY"]
        )
    else:
        base = event["before"]
        diff = base + ".." + event["after"]
        release = False

    if nightly:
        names = b""
    elif not pr and event.get("created"):
        names = subprocess.check_output(["git", "ls-tree", "-rz", "--name-only", event["after"]])
    else:
        names = subprocess.check_output(["git", "diff", "--name-only", "--no-renames", "-z", diff])
    paths = [os.fsdecode(name) for name in names.split(b"\0") if name]
    if ".gitattributes" in paths and not release and (pr or not event.get("created")):
        result = subprocess.run(
            [
                "git",
                "diff",
                "--quiet",
                "--no-ext-diff",
                "--no-textconv",
                "-I",
                LINGUIST_ONLY,
                diff,
                "--",
                ".gitattributes",
            ],
            check=False,
        )
        if result.returncode == 0:
            paths.remove(".gitattributes")
    dev_push = os.environ.get("GITHUB_EVENT_NAME") == "push" and event["ref"] == "refs/heads/dev"
    full = nightly or release or (dev_push and any(map(requires_regression, paths)))
    jobs, languages = select(paths, release=full)
    # Only narrow isolated test data. Production code, images and shared loaders run both suites.
    coverage = "all"
    if (
        paths
        and not full
        and not probe
        and (pr["base"]["ref"] if pr else event["ref"].removeprefix("refs/heads/")) == "dev"
    ):
        if all(
            Path(p).match("tests/*/test_*.json") and len(Path(p).parts) == 3 and not p.startswith("tests/flow/")
            for p in paths
        ):
            coverage = "nodes"
        elif all(
            Path(p).parent == Path("tests/flow") and Path(p).stem.isalnum() and p.endswith(".json") for p in paths
        ):
            coverage = "flow"
    evidence = {}
    if (dev_push or probe) and jobs and not nightly and not release and os.environ.get("GITHUB_RUN_ATTEMPT") == "1":
        evidence = ci_evidence.compare(base, probe, coverage)
    proofs = evidence.get("tests", {})
    packages = evidence.get("packages", {})
    reused = sorted(set(jobs).intersection(evidence.get("checks", []))) if dev_push else []
    if probe and not proofs:
        raise SystemExit("Comparison requires complete matching PR evidence")
    print("Test coverage:", coverage, "comparable shards:", len(proofs))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        for platform in ("windows", "android"):
            print(f"{platform}={packages.get(platform, '') if platform in jobs else ''}", file=output)
        print("reused=" + json.dumps(reused), file=output)
        print("full=" + json.dumps(full), file=output)
        print("proofs=" + json.dumps(proofs), file=output)
        print("coverage=" + coverage, file=output)
        print("jobs=" + json.dumps(jobs), file=output)
        print("languages=" + json.dumps(languages), file=output)
        print("assemble=" + ("release" if release else "debug"), file=output)
    print("Checks:", jobs, "Verified PR checks:", reused, "CodeQL:", languages)


if __name__ == "__main__":
    main()
