"""Exercise the same planner used by PRs, branch pushes and manual dispatches."""

import ast
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ci_scope as scope

FORGE = "assets/resource/pipeline/ArtenaForge/Flow.json"


class ScopeTest(unittest.TestCase):
    def test_runner_python_syntax(self):
        # Scope and planning use Ubuntu's system Python before project dependencies are installed.
        for script in Path(__file__).parent.glob("ci_*.py"):
            with self.subTest(script=script):
                ast.parse(script.read_text(encoding="utf-8"), filename=str(script), feature_version=(3, 12))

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

    def test_agent_mode_and_mixed_changes(self):
        forge = "agent/go-service/forge/input.go"
        for source in (
            forge,
            "agent/cpp-algo/source/EquipmentGrid/EquipmentGrid.cpp",
            "agent/cpp-algo/source/Arena/Opponent.cpp",
        ):
            with self.subTest(source=source):
                jobs, _, coverage = scope.plan([source])
                self.assertTrue({"test", "resource", *scope.BUILD}.issubset(jobs))
                self.assertEqual(scope.compile_only([source], jobs, coverage, True), ["android", "windows"])
                self.assertEqual(scope.compile_only([source], jobs, coverage, False), [])
        for extra, expected in (
            ("Android/profile.yaml", ["windows"]),
            ("tools/prepare_windows_host.py", ["android"]),
            ("agent/go-service/forge/register.go", []),
            ("agent/go-service/common/network.go", []),
            ("agent/cpp-algo/source/main.cpp", []),
            ("assets/interface.json", []),
            ("assets/resource/pipeline/SecretShop/Items.json", []),
            ("agent/go-service/go.sum", []),
            ("unknown", []),
        ):
            paths = [forge, extra]
            jobs, _, coverage = scope.plan(paths)
            self.assertEqual(scope.compile_only(paths, jobs, coverage, True), expected, extra)
        self.assertEqual(scope.plan(["agent/go-service/forge/input_test.go"])[0], ["go"])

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
        paths = [FORGE, "agent/go-service/forge/input.go", "tests/flow/forge.py", "tests/flow/ArtenaForge.json"]
        sample_result = self.dispatch(ci, sample_paths=json.dumps(paths))
        self.assertEqual(json.loads(sample_result["agents"]), ["android", "windows"])
        for platform in scope.BUILD:
            self.assertEqual(sample_result[platform], "")
        nightly = self.dispatch(dev, full="true")
        self.assertEqual(nightly["agents"], "[]")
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
