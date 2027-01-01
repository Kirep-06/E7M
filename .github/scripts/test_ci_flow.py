"""Check the narrow dev exception independently of the receipt provenance tests."""

import os
import unittest
from unittest.mock import patch

import ci_flow


class RunnerIdentityTest(unittest.TestCase):
    def setUp(self):
        env = {
            "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_BASE_REF": "dev",
            "RUNNER_OS": "Linux",
            "RUNNER_ARCH": "X64",
            "RUNNER_ENVIRONMENT": "github-hosted",
            "ImageVersion": "20261201.1",
            "E7M_BALANCE_FLOW": "true",
        }
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.kernel = self.enterContext(patch("platform.release", return_value="6.14.0-azure"))
        self.cpu = self.enterContext(patch("os.cpu_count", return_value=4))
        self.libc = self.enterContext(patch("os.confstr", create=True, return_value="glibc 2.39"))

    def test_dev_maintenance(self):
        for suite in ("nodes", "flow"):
            with self.subTest(suite=suite), patch.dict(os.environ):
                self.kernel.return_value = "6.14.0-azure"
                self.cpu.return_value = 4
                before = ci_flow.runner_identity(suite)
                os.environ.update(GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/dev", ImageVersion="20261222.2")
                self.kernel.return_value = "6.17.1-azure"
                self.cpu.return_value = 2
                self.assertEqual(before, ci_flow.runner_identity(suite))
                self.kernel.return_value = "7.0.0-azure"
                self.assertNotEqual(before, ci_flow.runner_identity(suite))

    def test_abi_and_unknown_inputs(self):
        before = ci_flow.runner_identity("flow")
        self.libc.return_value = "glibc 2.40"
        self.assertNotEqual(before, ci_flow.runner_identity("flow"))
        self.libc.return_value = None
        with self.assertRaises(ValueError):
            ci_flow.runner_identity("flow")

    def test_strict(self):
        for env in (
            {"GITHUB_BASE_REF": "main"},
            {"GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/main"},
            {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/dev"},
            {"RUNNER_ENVIRONMENT": "self-hosted"},
            {"E7M_BALANCE_FLOW": "false"},
            {"RUNNER_ARCH": "ARM64"},
        ):
            with self.subTest(env=env), patch.dict(os.environ, env):
                self.assertEqual(ci_flow.runner_identity("nodes"), ("20261201.1", "6.14.0-azure", 4))
        self.assertEqual(ci_flow.runner_identity("benchmark"), ("20261201.1", "6.14.0-azure", 4))
