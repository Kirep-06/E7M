"""Exercise the same planner used by PRs, branch pushes and manual dispatches."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ci_scope as scope

FORGE = "assets/resource/pipeline/ArtenaForge/Flow.json"


class ScopeTest(unittest.TestCase):
    def test_modules(self):
        jobs, _, coverage = scope.plan([FORGE, "tests/flow/forge.py", "tools/pipeline-generate/recovery.test.mjs"])
        self.assertEqual(jobs, ["lint", "resource", "test"])
        self.assertEqual(coverage, "modules:ArtenaForge")
        for extra, required in (
            ("Android/profile.yaml", {"android"}),
            ("docs/img/icon.png", {"windows"}),
            ("agent/go-service/forge/home.go", scope.BUILD),
        ):
            with self.subTest(extra=extra):
                jobs, _, _ = scope.plan([FORGE, extra])
                self.assertEqual(scope.BUILD.intersection(jobs), required)

    def test_unknown_and_shared(self):
        for extra in ("tests/flow/run.py", "assets/resource/pipeline/Common/Battle.json", "unknown"):
            jobs, _, coverage = scope.plan([FORGE, extra])
            self.assertEqual(coverage, "all")
            self.assertTrue(set(jobs) >= scope.BUILD)
        self.assertFalse(scope.requires_regression("tests/flow/forge.py"))
        self.assertTrue(scope.requires_regression("tests/flow/run.py"))

    def test_isolation(self):
        self.assertEqual(scope.plan(["README.md"])[0], [])
        self.assertEqual(scope.plan(["tests/Arena/test_promotion.json"])[2], "nodes")
        self.assertEqual(scope.plan([FORGE], incremental=False)[2], "all")
        self.assertEqual(scope.plan([], full=True), (sorted(scope.ALL), sorted(scope.LANGUAGES), "all"))

    def dispatch(self, branch, **inputs):
        with tempfile.TemporaryDirectory() as directory:
            event = Path(directory, "event.json")
            event.write_text(json.dumps({"inputs": inputs, "ref": branch}))
            output = Path(directory, "outputs")
            with (
                patch.dict(
                    os.environ,
                    GITHUB_EVENT_NAME="workflow_dispatch",
                    GITHUB_REF=branch,
                    GITHUB_EVENT_PATH=str(event),
                    GITHUB_OUTPUT=str(output),
                    GITHUB_STEP_SUMMARY="",
                ),
                patch.object(scope.ci_evidence, "compare", side_effect=AssertionError),
            ):
                scope.main()
            return dict(line.split("=", 1) for line in output.read_text().splitlines())

    def test_dispatch(self):
        dev = "refs/heads/dev"
        ci = "refs/heads/ci/example"
        sample = json.dumps([FORGE])
        self.assertEqual(self.dispatch(ci, sample_paths=sample)["coverage"], "modules:ArtenaForge")
        nightly = self.dispatch(dev, full="true")
        self.assertEqual(set(json.loads(nightly["jobs"])), scope.ALL)
        self.assertEqual(nightly["proofs"], "{}")
        for branch, inputs in (
            (dev, {"sample_paths": sample}),
            (ci, {"full": "true"}),
            (ci, {"sample_paths": sample, "compare_pr": "115"}),
            (ci, {"sample_paths": "[]"}),
        ):
            with self.assertRaises(SystemExit):
                self.dispatch(branch, **inputs)
