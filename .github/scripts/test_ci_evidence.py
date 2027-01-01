"""PR receipts must describe the successful snapshot and exactly the tree being checked."""

import os
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import ci_evidence as evidence

BASE, HEAD, MERGE, PUSH, TREE = (x * 40 for x in "abcde")
REPO = {"full_name": "owner/repo"}


class ReceiptTest(unittest.TestCase):
    def setUp(self):
        now = datetime.now(UTC).replace(microsecond=0)
        self.end = now.isoformat()
        self.start = (now - timedelta(minutes=15)).isoformat()
        self.created = (now - timedelta(minutes=30)).isoformat()
        self.pr = {
            "number": 115,
            "base": {"repo": REPO, "ref": "dev", "sha": BASE},
            "head": {"repo": REPO, "ref": "ci/test", "sha": HEAD},
            "merged_at": self.end,
            "merge_commit_sha": PUSH,
        }
        self.run = {
            "id": 1,
            "repository": REPO,
            "head_repository": REPO,
            "event": "pull_request",
            "head_sha": HEAD,
            "head_branch": "ci/test",
            "path": ".github/workflows/ci.yml",
            "status": "completed",
            "conclusion": "success",
            "created_at": self.created,
            "updated_at": self.end,
            "run_attempt": 2,
            "pull_requests": [],
        }
        self.parents = BASE
        self.merge = {"parents": [{"sha": BASE}, {"sha": HEAD}], "tree": {"sha": TREE}}
        self.jobs, self.artifacts = [], []
        self.job("ci-gate", "Verify selected checks", f"Verified merge {MERGE}")
        self.job("go / go-service", "Run go vet", "Run go test")
        self.job("windows / build_and_install", "Upload package", "Identify original build", "Record original build")
        self.artifact("E7M-v2-win-x64")
        self.artifact(f"build-v1-windows-1-{MERGE}-" + "a" * 64)
        for index in sorted(evidence.ci_plan.expected("all")):
            self.job(f"test / maa-tools-test ({index})", "Run test shard", "Record successful shard")
            self.artifact(f"test-v2-{index}-{MERGE}-" + "f" * 64)
        self.env = {"GITHUB_REF": "refs/heads/dev", "GITHUB_REPOSITORY": REPO["full_name"], "GITHUB_SHA": PUSH}
        self.enterContext(patch.dict(os.environ, self.env))
        self.enterContext(patch("builtins.print"))
        self.enterContext(patch.object(evidence, "api", side_effect=self.api))
        self.enterContext(
            patch.object(evidence, "git", side_effect=lambda op, *_: TREE if op == "rev-parse" else self.parents)
        )

    def job(self, name, *steps):
        job = {
            "name": name,
            "run_id": 1,
            "head_sha": HEAD,
            "run_attempt": 2,
            "status": "completed",
            "conclusion": "success",
            "started_at": self.start,
            "completed_at": self.end,
        }
        self.jobs.append({**job, "steps": [{**job, "name": step} for step in steps]})

    def artifact(self, name):
        self.artifacts.append(
            {
                "name": name,
                "id": len(self.artifacts) + 1,
                "expired": False,
                "workflow_run": {"id": 1, "head_sha": HEAD},
                "created_at": self.end,
                "digest": "sha256:" + "b" * 64,
            }
        )

    def api(self, path):
        return {
            f"commits/{PUSH}/pulls": [self.pr],
            f"actions/workflows/ci.yml/runs?event=pull_request&head_sha={HEAD}&per_page=1": {
                "workflow_runs": [self.run]
            },
            "actions/runs/1/jobs?filter=latest&per_page=100": {"total_count": len(self.jobs), "jobs": self.jobs},
            "actions/runs/1/artifacts?per_page=100": {"total_count": len(self.artifacts), "artifacts": self.artifacts},
            f"git/commits/{MERGE}": self.merge,
        }[path]

    def test_offline_requires_original_agents(self):
        self.assertNotIn("offline_run", evidence.compare(BASE, None, "all"))
        self.job("test / Build C++ agent", "Build C++ Agent", "Upload C++ agent", "Verify pinned MaaFramework and MaaUtils")
        self.artifact("e7m-cpp-algo-linux-x86_64")
        self.job("test / Build Go agent", "Build go-service", "Upload Go agent", "Plan test matrix")
        self.artifact("e7m-go-service-linux-x86_64")
        self.assertEqual(evidence.compare(BASE, None, "all")["offline_run"], 1)
        for item, change in (
            (self.jobs[-1]["steps"][-1], {"conclusion": "skipped"}),
            (self.artifacts[-1], {"expired": True}),
            (self.artifacts[-2], {"created_at": self.created}),
            (self.artifacts[-3], {"expired": True}),
        ):
            with self.subTest(change=change), patch.dict(item, change):
                self.assertNotIn("offline_run", evidence.compare(BASE, None, "all"))

    def test_agent_receipt_is_not_a_package(self):
        self.job("android / agents (arm64-v8a)", "Verified agent build")
        result = evidence.compare(BASE, None, "all")
        self.assertEqual(result["agents"], ["android"])
        self.assertNotIn("android", result["packages"])
        self.jobs[-1]["steps"][-1]["conclusion"] = "skipped"
        self.assertEqual(evidence.compare(BASE, None, "all")["agents"], [])

    def test_partial_rerun_with_inherited_success(self):
        inherited = self.jobs[-1]
        inherited["started_at"] = self.created
        inherited["completed_at"] = self.start
        inherited["steps"][-1].update(started_at=self.created, completed_at=self.start)
        self.artifacts[-1]["created_at"] = self.start
        result = evidence.compare(BASE, None, "all")
        self.assertEqual(len(result["tests"]), 15)
        self.assertEqual(result["checks"], ["go"])
        self.assertIn("windows", result["packages"])

    def test_release_merge_requires_dev_and_two_matching_parents(self):
        os.environ["GITHUB_REF"] = "refs/heads/main"
        self.pr["base"]["ref"] = "main"
        self.parents = f"{BASE} {HEAD}"
        self.assertFalse(evidence.compare(BASE, None, "all"))
        self.pr["head"]["ref"] = self.run["head_branch"] = "dev"
        result = evidence.compare(BASE, None, "all")
        self.assertEqual(len(result["tests"]), 15)
        self.assertFalse(result["packages"])
        self.parents = BASE
        self.assertFalse(evidence.compare(BASE, None, "all"))

    def test_untrusted_sources(self):
        for source, field, value in (
            (self.run, "conclusion", "failure"),
            (self.run, "created_at", (datetime.now(UTC) - timedelta(hours=7)).isoformat()),
            (self.jobs[-1], "run_attempt", 1),
            (self.jobs[-1], "conclusion", "cancelled"),
            (self.jobs[0], "steps", []),
            (self.merge["parents"][1], "sha", BASE),
            (self.merge["tree"], "sha", BASE),
            (self.pr["head"], "repo", {"full_name": "other/repo"}),
            (self.artifacts[-1]["workflow_run"], "id", 2),
            (self.artifacts[-1], "created_at", self.created),
            (self.artifacts[-1], "digest", ""),
        ):
            with self.subTest(field=field, value=value), patch.dict(source, {field: value}):
                self.assertFalse(evidence.compare(BASE, None, "all"))

    def test_no_partial_shard_set_or_stale_package(self):
        self.artifacts[-1]["expired"] = True
        self.artifacts[0]["created_at"] = self.created
        self.jobs[1]["steps"].pop()
        result = evidence.compare(BASE, None, "all")
        self.assertEqual(result, {"tests": {}, "packages": {}, "checks": [], "agents": []})

    def test_format_falls_back_on_push_retry_or_missing_step(self):
        self.job(
            "format", "Check JSON and YAML", "Check Markdown", "Check Go", "Check C++ source", f"Verified merge {MERGE}"
        )
        env = {"GITHUB_EVENT_NAME": "push", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_EVENT_PATH": "event.json"}
        with (
            patch.dict(os.environ, env),
            patch.object(evidence.Path, "read_text", return_value='{"before":"' + BASE + '"}'),
            patch.object(evidence, "original_run", return_value=(self.pr, self.run, {"format": self.jobs[-1]})),
        ):
            self.assertTrue(evidence.reuse_format())
            os.environ["GITHUB_RUN_ATTEMPT"] = "2"
            self.assertFalse(evidence.reuse_format())
            os.environ["GITHUB_RUN_ATTEMPT"] = "1"
            self.jobs[-1]["steps"][0]["conclusion"] = "skipped"
            self.assertFalse(evidence.reuse_format())

    def test_duplicate_job_or_receipt(self):
        for collection in (self.jobs, self.artifacts):
            collection.append(collection[-1])
            self.assertFalse(evidence.compare(BASE, None, "all"))
            collection.pop()
