"""Bind reusable checks and artifacts to a recent PR run on the exact merged tree."""

import json
import os
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

CHECKS = {
    "resource": (
        "resource / resource",
        {
            "Run maa-checker",
            "Reject resource directories omitted by Android packaging",
            "Check Android profile",
            "Validate JSON Schema",
        },
    ),
    "go": ("go / go-service", {"Run go vet", "Run go test"}),
    "lint": ("lint / ruff", {"Run ruff", "Test Android profile checks"}),
}


def api(path):
    data = subprocess.check_output(
        ["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}"], timeout=7, stderr=subprocess.DEVNULL
    )
    return json.loads(data)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def original_run(base, probe, workflow):
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ["GITHUB_SHA"]
    if probe:
        prs = [api(f"pulls/{int(probe)}")]
    else:
        # Only an ordinary one-commit squash. Never bridge a batch push or hotfix merge.
        if git("show", "-s", "--format=%P", sha) != base:
            return None
        prs = [p for p in api(f"commits/{sha}/pulls") if p["merged_at"] and p["merge_commit_sha"] == sha]
    if len(prs) != 1:
        return None
    pr = prs[0]
    if pr["base"]["ref"] != "dev" or pr["base"]["sha"] != base or pr["head"]["repo"]["full_name"] != repo:
        return None
    head = pr["head"]["sha"]
    if probe and (pr["state"] != "open" or head != sha):
        return None
    runs = api(f"actions/workflows/{workflow}/runs?event=pull_request&head_sha={head}&per_page=1")["workflow_runs"]
    (run,) = runs
    if (
        run["event"] != "pull_request"
        or run["path"] != f".github/workflows/{workflow}"
        or run["conclusion"] != "success"
        or run["run_attempt"] != 1
        or run["head_repository"]["full_name"] != repo
        or run["head_sha"] != head
        or run["head_branch"] != pr["head"]["ref"]
        or datetime.now(UTC) - datetime.fromisoformat(run["created_at"]) > timedelta(hours=6)
    ):
        return None
    root = f"actions/runs/{run['id']}"
    jobs = {j["name"]: j for j in api(f"{root}/jobs?per_page=100")["jobs"]}
    if run["pull_requests"] and not any(
        p["number"] == pr["number"] and p["base"]["sha"] == base and p["head"]["sha"] == head
        for p in run["pull_requests"]
    ):
        return None
    return pr, run, jobs


def passed(job, steps):
    return job.get("conclusion") == "success" and steps <= {
        s["name"] for s in job["steps"] if s["conclusion"] == "success"
    }


def matching_tree(commit, base, head):
    merge = api(f"git/commits/{commit}")
    if [p["sha"] for p in merge["parents"]] != [base, head]:
        return None
    tree = merge["tree"]["sha"]
    return tree if tree == git("rev-parse", os.environ["GITHUB_SHA"] + "^{tree}") else None


def recorded_commits(job):
    return {
        step["name"].split()[-1]
        for step in job["steps"]
        if step["conclusion"] == "success" and re.fullmatch(r"Verified merge [0-9a-f]{40}", step["name"])
    }


def receipts(base, probe, coverage):
    original = original_run(base, probe, "ci.yml")
    if not original:
        return {}
    pr, run, jobs = original
    head = pr["head"]["sha"]
    root = f"actions/runs/{run['id']}"
    if jobs["ci-gate"]["conclusion"] != "success":
        return {}
    proofs = {}
    # Platform-only PRs have no shard artifacts. The gate also records the tested merge SHA.
    commits = recorded_commits(jobs["ci-gate"])
    artifacts = api(f"{root}/artifacts?per_page=100")["artifacts"]
    for item in artifacts:
        match = re.fullmatch(r"test-v2-((?:nodes|flow)-\d+)-([a-f0-9]{40})-([a-f0-9]{64})", item["name"])
        if not match or item["expired"]:
            continue
        index, commit, fingerprint = match.groups()
        job = jobs[f"test / maa-tools-test ({index})"]
        if index in proofs or not passed(job, {"Run test shard", "Record successful shard"}):
            return {}
        proofs[index] = fingerprint
        commits.add(commit)
    expected = {
        f"{suite}-{i}"
        for suite, count in (("flow", 12), ("nodes", 3))
        if coverage in ("all", suite)
        for i in range(count)
    }
    if len(commits) != 1:
        return {}
    if set(proofs) != expected:
        proofs = {}
    commit = commits.pop()
    tree = matching_tree(commit, base, head)
    if not tree:
        return {}
    print(f"Comparable PR #{pr['number']} run {run['id']}, tree {tree}")
    # Promote the original build, never a rebuilt approximation or a PR cache.
    packages = {}
    for platform, job_name, name in (
        ("android", "android / apk (arm64-v8a)", "E7M-v2-android-arm64-v8a-debug"),
        ("windows", "windows / build_and_install", "E7M-v2-win-x64"),
    ):
        job = jobs.get(job_name)
        matches = [a for a in artifacts if a["name"] == name and not a["expired"]]
        if not job or job["conclusion"] != "success" or len(matches) != 1:
            continue
        item = matches[0]
        if not passed(job, {"Upload package", "Identify original build", "Record original build"}):
            continue
        prefix = f"build-v1-{platform}-{item['id']}-{commit}-"
        records = [a for a in artifacts if a["name"].startswith(prefix) and not a["expired"]]
        if len(records) != 1:
            continue
        record = records[0]
        fingerprint = record["name"].removeprefix(prefix)
        if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
            continue
        if all(
            artifact["workflow_run"]["id"] == run["id"]
            and artifact["workflow_run"]["head_sha"] == head
            and job["started_at"] <= artifact["created_at"] <= job["completed_at"]
            for artifact in (item, record)
        ) and re.fullmatch(r"sha256:[a-f0-9]{64}", item["digest"]):
            packages[platform] = ":".join(
                map(
                    str,
                    (
                        item["id"],
                        item["digest"][7:],
                        record["id"],
                        fingerprint,
                        commit,
                        tree,
                        run["id"],
                    ),
                )
            )
    checks = [key for key, (name, steps) in CHECKS.items() if passed(jobs.get(name, {}), steps)]
    return {"tests": proofs, "packages": packages, "checks": checks}


def compare(base, probe, coverage):
    if not probe and os.environ.get("GITHUB_REF") != "refs/heads/dev":
        return {}
    try:
        return receipts(base, probe, coverage)
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"PR evidence unavailable ({type(exc).__name__}), running tests")
        return {}


def reuse_format():
    if (os.getenv("GITHUB_EVENT_NAME"), os.getenv("GITHUB_REF"), os.getenv("GITHUB_RUN_ATTEMPT")) != (
        "push",
        "refs/heads/dev",
        "1",
    ):
        return False
    base = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))["before"]
    original = original_run(base, None, "format.yml")
    if not original:
        return False
    pr, run, jobs = original
    job = jobs["format"]
    steps = {"Check JSON and YAML", "Check Markdown", "Check Go", "Check C++ source"}
    if not passed(job, steps):
        return False
    (commit,) = recorded_commits(job)
    if not matching_tree(commit, base, pr["head"]["sha"]):
        return False
    print(f"Reusing format from PR #{pr['number']} run {run['id']}")
    return True


if __name__ == "__main__":
    try:
        if reuse_format():
            with open(os.environ["GITHUB_OUTPUT"], "a") as output:
                print("verified=true", file=output)
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Format evidence unavailable ({type(exc).__name__}), running checks")
