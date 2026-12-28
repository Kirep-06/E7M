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


def receipts(base, probe):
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
        run["conclusion"] != "success"
        or run["run_attempt"] != 1
        or run["head_repository"]["full_name"] != repo
        or run["head_sha"] != head
        or run["head_branch"] != pr["head"]["ref"]
        or datetime.now(UTC) - datetime.fromisoformat(run["created_at"]) > timedelta(hours=6)
    ):
        return {}
    root = f"actions/runs/{run['id']}"
    jobs = {j["name"]: j for j in api(f"{root}/jobs?per_page=100")["jobs"]}
    if jobs["ci-gate"]["conclusion"] != "success":
        return {}
    proofs = {}
    commits = set()
    for item in api(f"{root}/artifacts?per_page=100")["artifacts"]:
        match = re.fullmatch(r"flow-v1-(\d+)-([a-f0-9]{40})-([a-f0-9]{64})", item["name"])
        if not match or item["expired"]:
            continue
        index, commit, fingerprint = match.groups()
        job = jobs[f"test / maa-tools-test (flow-{index})"]
        passed = {s["name"] for s in job["steps"] if s["conclusion"] == "success"}
        if (
            index in proofs
            or job["conclusion"] != "success"
            or not {"Run offline task flows", "Record successful flow"} <= passed
        ):
            return {}
        proofs[index] = fingerprint
        commits.add(commit)
    if set(proofs) != set(map(str, range(12))) or len(commits) != 1:
        return {}
    merge = api(f"git/commits/{commits.pop()}")
    if [p["sha"] for p in merge["parents"]] != [base, head] or merge["tree"]["sha"] != git("rev-parse", "HEAD^{tree}"):
        return {}
    print(f"Comparable PR #{pr['number']} run {run['id']}, tree {merge['tree']['sha']}")
    return proofs


def compare(base, probe, paths):
    if not probe and (
        os.environ.get("GITHUB_REF") != "refs/heads/dev"
        or any(p.startswith(".github/") or (p.startswith("tests/flow/") and not p.endswith(".json")) for p in paths)
    ):
        return {}
    try:
        return receipts(base, probe)
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"PR evidence unavailable ({type(exc).__name__}), running tests")
        return {}
