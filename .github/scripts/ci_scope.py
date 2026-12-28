"""Select E7M checks from the complete Git diff, including both sides of moves."""

import json
import os
import subprocess
from pathlib import Path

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


def checks(path, push):
    if path.startswith("assets/"):
        # Only ordinary data changes can defer packaging to the integration build.
        data = path == "assets/resource/default_pipeline.json" or path.startswith(
            (
                "assets/resource/pipeline/",
                "assets/resource_adb/pipeline/",
                "assets/resource/image/",
                "assets/tasks/",
                "assets/locales/",
            )
        )
        return {"resource", "test"} | (BUILD if push or not data else set())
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
    if path in {".github/scripts/ci_scope.py", ".github/scripts/ci_git.py"} or path.startswith(".github/actions/"):
        return ALL
    if path.startswith(".github/scripts/"):
        if path == ".github/scripts/maintenance.py":
            return {"test"}
        if path == ".github/scripts/resources.mjs":
            return BUILD
    if path.startswith(".github/"):
        return set()
    return ALL


def select(paths, *, push=False, release=False):
    jobs = ALL.copy() if release else set()
    languages = LANGUAGES.copy() if release else set()
    for path in paths:
        jobs.update(checks(path, push))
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


def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    pr = event.get("pull_request")
    if pr:
        diff = pr["base"]["sha"] + "..." + pr["head"]["sha"]
        release = (
            pr["base"]["ref"] == "main"
            and pr["head"]["ref"] == "dev"
            and pr["head"]["repo"]["full_name"] == os.environ["GITHUB_REPOSITORY"]
        )
    else:
        diff = event["before"] + ".." + event["after"]
        release = False

    if not pr and event.get("created"):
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
    jobs, languages = select(paths, push=not pr, release=release)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print("jobs=" + json.dumps(jobs), file=output)
        print("languages=" + json.dumps(languages), file=output)
        print("assemble=" + ("release" if release else "debug"), file=output)
    print("Checks:", jobs, "CodeQL:", languages)


if __name__ == "__main__":
    main()
