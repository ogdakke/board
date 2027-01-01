#!/usr/bin/env python3
"""Static safety checks for Gauge-owned fast/outer CI workflows."""
from __future__ import annotations

import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


class WorkflowTests(unittest.TestCase):
    def text(self, name):
        return (ROOT / ".github/workflows" / name).read_text()

    def test_fast_workflow_is_dispatchable_and_concurrency_separated(self):
        ci = self.text("ci.yml")
        self.assertIn("name: Plasma checks", ci)
        self.assertIn("workflow_dispatch:", ci)
        self.assertIn("branches: [main, swarm/integration]", ci)
        self.assertIn("cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}", ci)
        self.assertIn("plasma-fast-", ci)
        self.assertIn("native-unit-tests:", ci)
        self.assertIn("fast-risk-postgres:", ci)
        self.assertTrue((ROOT / ".github/ci/suites.json").is_file())
        self.assertIn("native-root-build:", ci)
        self.assertIn("fresh-browser-build:", ci)
        self.assertIn("fresh-oci-build:", ci)
        self.assertIn("plasma-oci-products-${{ github.run_id }}-${{ github.run_attempt }}", ci)
        self.assertIn("plasma-root-${{ github.run_id }}-${{ github.run_attempt }}", ci)
        self.assertIn("plasma-browser-products-${{ github.run_id }}-${{ github.run_attempt }}", ci)
        self.assertIn("plasma-ci-fast-metrics-${{ github.run_id }}-${{ github.run_attempt }}", ci)
        self.assertEqual(ci.count("  fast-result:"), 1)
        # Docs-only commits are excluded at the trigger; any triggered run builds/uploads an image.
        trigger = ci.split("permissions:", 1)[0]
        self.assertIn("paths-ignore:", trigger)
        for line in ("docs/*.md", "docs/**/*.md", "AGENTS.md"):
            self.assertIn(f"'{line}'", trigger)
        for forbidden in ("'skills/", "'src/", "'tests/", "'.github/", "'*.json'", "'verification/"):
            self.assertNotIn(forbidden, trigger)
        self.assertIn("schema_gate.py", ci)
        self.assertIn("target schema version", ci)
        self.assertIn("if: github.ref == 'refs/heads/main'", ci)

    def test_no_heavy_outer_matrix_remains_on_fast_push(self):
        ci = self.text("ci.yml")
        for heavy in ("domain-native:", "fresh-build:", "fresh-proof:", "fresh-product:", "native-trust:", "lean-verification-legacy:"):
            self.assertNotIn(heavy, ci, heavy)
        outer = self.text("outer.yml")
        self.assertIn("name: Plasma outer checks", outer)
        self.assertIn("cron: '17 * * * *'", outer)
        self.assertNotIn("  push:", outer)
        self.assertNotIn("  pull_request:", outer)
        for old in ("native-root-checks:", "native-contracts-general:", "native-providers:", "native-repository-d1:",
                    "domain-native:", "frontend-feasibility:", "s3-feasibility:", "fresh-proof:", "fresh-build:",
                    "fresh-challenge:", "fresh-product:", "fresh-product-join:", "formal-release-gate:"):
            self.assertIn(old, outer, old)
        self.assertIn("inputs.formal_release_gate", outer)
        self.assertIn("plasma-outer-hourly", outer)
        self.assertIn("plasma-outer-{0}", outer)

    def test_other_heavy_workflows_off_push(self):
        recovered = self.text("recovered-native.yml")
        self.assertIn("cron: '43 * * * *'", recovered)
        self.assertNotIn("  push:", recovered)
        self.assertNotIn("  pull_request:", recovered)
        comparator = self.text("native-comparator-fixture.yml")
        self.assertIn("workflow_dispatch:", comparator)
        self.assertNotIn("  pull_request:", comparator)
        self.assertNotIn("  push:", comparator)

    def test_dependency_caches_are_content_or_dependency_addressed(self):
        ci = self.text("ci.yml")
        self.assertIn("native_input_hash", ci)
        self.assertIn("plasma-blood-pkgs-v2-${{ runner.os }}-${{ hashFiles('package.lock', 'package.blood', 'toolchain/blood.lock') }}", ci)
        self.assertIn("plasma-pip-v1-${{ runner.os }}-${{ hashFiles(", ci)
        self.assertIn("plasma-playwright-v1-${{ runner.os }}-1.66.1-chromium-161.0.8219.4-rev1260", ci)
        self.assertIn("cache-dependency-path: web/package-lock.json", ci)
        self.assertIn("steps.blood-cache.outputs.cache-hit", ci)
        self.assertIn("steps.pip-cache.outputs.cache-hit", ci)
        self.assertIn("steps.playwright-cache.outputs.cache-hit", ci)

    def test_failure_signal_is_visible_and_dry_run_does_not_need_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = pathlib.Path(tmp) / "summary.md"
            env = {"PATH": "/usr/bin:/bin", "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_TOKEN": ""}
            res = subprocess.run(
                [sys.executable, str(ROOT / ".github/scripts/ci_failure_signal.py"), "--dry-run",
                 "--needs-json", '{"native-root-build":{"result":"failure"},"plan":{"result":"success"}}',
                 "--workflow", "Plasma checks", "--run-id", "1", "--sha", "a" * 40, "--event", "push"],
                env=env, text=True, capture_output=True, check=True,
            )
            self.assertIn("failed jobs=['native-root-build']", res.stdout)
            text = summary.read_text()
            self.assertIn("native-root-build", text)
            self.assertIn("rollback with Sol", text)
            # Non-main branch failures must not create public issues.
            env_no_issue = dict(env, ALLOW_ISSUES="false")
            res_no_issue = subprocess.run(
                [sys.executable, str(ROOT / ".github/scripts/ci_failure_signal.py"),
                 "--needs-json", '{"native-root-build":{"result":"failure"}}',
                 "--workflow", "Plasma checks", "--run-id", "1", "--sha", "a" * 40, "--event", "workflow_dispatch"],
                env=env_no_issue, text=True, capture_output=True, check=True,
            )
            self.assertIn("triage issues disabled", res_no_issue.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
