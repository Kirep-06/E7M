"""Verify complete, recent PR runs before allowing per-shard comparisons on dev."""

import json
import os
import re
import subprocess
from datetime import UTC, datetime, timedelta


def api(path):
    data = subprocess.check_output(
        ["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}"], timeout=7, stderr=subprocess.DEVNULL
    )
    return json.loads(data)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def receipts(base, probe, coverage):
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ["GITHUB_SHA"]
    if probe:
        prs = [api(f"pulls/{int(probe)}")]
    else:
        # Only an ordinary one-commit squash. Never bridge a batch push or hotfix merge.
        if git("show", "-s", "--format=%P", "HEAD") != base:
            return {}
        prs = [p for p in api(f"commits/{sha}/pulls") if p["merged_at"] and p["merge_commit_sha"] == sha]
    if len(prs) != 1:
        return {}
    pr = prs[0]
    if pr["base"]["ref"] != "dev" or pr["base"]["sha"] != base or pr["head"]["repo"]["full_name"] != repo:
        return {}
    head = pr["head"]["sha"]
    if probe and (pr["state"] != "open" or head != sha):
        return {}
    runs = api(f"actions/workflows/ci.yml/runs?event=pull_request&head_sha={head}&per_page=1")["workflow_runs"]
    (run,) = runs
    if (
        run["event"] != "pull_request"
        or run["path"] != ".github/workflows/ci.yml"
        or run["conclusion"] != "success"
        or run["run_attempt"] != 1
        or run["head_repository"]["full_name"] != repo
        or run["head_sha"] != head
        or run["head_branch"] != pr["head"]["ref"]
        or datetime.now(UTC) - datetime.fromisoformat(run["created_at"]) > timedelta(hours=6)
    ):
        return {}
    root = f"actions/runs/{run['id']}"
    jobs = {j["name"]: j for j in api(f"{root}/jobs?per_page=100")["jobs"]}
    if run["pull_requests"] and not any(
        p["number"] == pr["number"] and p["base"]["sha"] == base and p["head"]["sha"] == head
        for p in run["pull_requests"]
    ):
        return {}
    if jobs["ci-gate"]["conclusion"] != "success":
        return {}
    proofs = {}
    commits = set()
    artifacts = api(f"{root}/artifacts?per_page=100")["artifacts"]
    for item in artifacts:
        match = re.fullmatch(r"test-v2-((?:nodes|flow)-\d+)-([a-f0-9]{40})-([a-f0-9]{64})", item["name"])
        if not match or item["expired"]:
            continue
        index, commit, fingerprint = match.groups()
        job = jobs[f"test / maa-tools-test ({index})"]
        passed = {s["name"] for s in job["steps"] if s["conclusion"] == "success"}
        if (
            index in proofs
            or job["conclusion"] != "success"
            or not {"Run test shard", "Record successful shard"} <= passed
        ):
            return {}
        proofs[index] = fingerprint
        commits.add(commit)
    expected = {
        f"{suite}-{i}"
        for suite, count in (("flow", 12), ("nodes", 3))
        if coverage in ("all", suite)
        for i in range(count)
    }
    if set(proofs) != expected or len(commits) != 1:
        return {}
    commit = commits.pop()
    merge = api(f"git/commits/{commit}")
    if [p["sha"] for p in merge["parents"]] != [base, head] or merge["tree"]["sha"] != git("rev-parse", "HEAD^{tree}"):
        return {}
    print(f"Comparable PR #{pr['number']} run {run['id']}, tree {merge['tree']['sha']}")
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
        passed = {s["name"] for s in job["steps"] if s["conclusion"] == "success"}
        if not {"Upload package", "Identify original build", "Record original build"} <= passed:
            continue
        prefix = f"build-v1-{platform}-{item['id']}-{commit}-"
        records = [a for a in artifacts if a["name"].startswith(prefix) and not a["expired"]]
        if len(records) != 1:
            continue
        record = records[0]
        fingerprint = record["name"].removeprefix(prefix)
        if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
            continue
        if (
            item["workflow_run"]["id"] == run["id"]
            and item["workflow_run"]["head_sha"] == head
            and job["started_at"] <= item["created_at"] <= job["completed_at"]
            and re.fullmatch(r"sha256:[a-f0-9]{64}", item["digest"])
        ):
            packages[platform] = ":".join(
                map(
                    str,
                    (
                        item["id"],
                        item["digest"][7:],
                        record["id"],
                        fingerprint,
                        commit,
                        merge["tree"]["sha"],
                        run["id"],
                    ),
                )
            )
    return {"tests": proofs, "packages": packages}


def compare(base, probe, paths, coverage):
    if not probe and (
        os.environ.get("GITHUB_REF") != "refs/heads/dev"
        or any(p.startswith(".github/") or (p.startswith("tests/flow/") and not p.endswith(".json")) for p in paths)
    ):
        return {}
    try:
        return receipts(base, probe, coverage)
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"PR evidence unavailable ({type(exc).__name__}), running tests")
        return {}
