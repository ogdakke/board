#!/usr/bin/env python3
"""Static safety checks for Gauge-owned fast/outer CI workflows."""
from __future__ import annotations

import importlib.util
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




class FastResultAndRunnerTests(unittest.TestCase):
    def load(self, name):
        spec = importlib.util.spec_from_file_location(name, ROOT / ".github/scripts" / (name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def base_needs(self):
        return {
            "plan": {"result": "success"},
            "native-root-build": {"result": "success"},
            "native-unit-tests": {"result": "success"},
            "fresh-browser-build": {"result": "success"},
            "fresh-oci-build": {"result": "success"},
            "fast-smoke": {"result": "success"},
            "fast-risk": {"result": "skipped"},
            "fast-risk-postgres": {"result": "skipped"},
        }

    def test_fast_result_requires_risk_and_postgres_success_when_planned(self):
        mod = self.load("ci_fast_result")
        needs = self.base_needs()
        self.assertEqual(mod.validate(needs, True, False, True, False, False), [])
        errors = mod.validate(needs, True, False, True, True, False)
        self.assertTrue(any("fast-risk required by plan" in e for e in errors), errors)
        needs["fast-risk"] = {"result": "success"}
        self.assertEqual(mod.validate(needs, True, False, True, True, False), [])
        errors = mod.validate(needs, True, False, True, True, True)
        self.assertTrue(any("fast-risk-postgres required by plan" in e for e in errors), errors)
        needs["fast-risk-postgres"] = {"result": "success"}
        self.assertEqual(mod.validate(needs, True, False, True, True, True), [])
        needs["fast-risk"] = {"result": "skipped"}
        needs["fast-risk-postgres"] = {"result": "skipped"}
        self.assertEqual(mod.validate(needs, True, False, True, False, False), [])

    def test_non_main_requires_main_artifacts_skipped(self):
        mod = self.load("ci_fast_result")
        needs = self.base_needs()
        needs["fresh-browser-build"] = {"result": "skipped"}
        needs["fresh-oci-build"] = {"result": "skipped"}
        self.assertEqual(mod.validate(needs, True, False, False, False, False), [])
        needs["fresh-oci-build"] = {"result": "success"}
        self.assertTrue(any("non-main expected fresh-oci-build=skipped" in e for e in mod.validate(needs, True, False, False, False, False)))

    def test_runner_dedupes_mcp_oauth_ignoring_output_path(self):
        mod = self.load("ci_run_suites")
        first = ["python", "tests/coordinator/mcp_oauth_root.py", "--out", "a.json", "--backend", "sqlite", "--repo", "x"]
        second = ["python", "tests/coordinator/mcp_oauth_root.py", "--out", "b.json", "--backend", "sqlite", "--repo", "x"]
        third = ["python", "tests/coordinator/mcp_oauth_root.py", "--out", "b.json", "--backend", "postgres", "--repo", "x"]
        self.assertEqual(mod.command_key(first), mod.command_key(second))
        self.assertNotEqual(mod.command_key(first), mod.command_key(third))

    def test_fast_workflow_uses_result_script_and_pip_cache_precedes_install(self):
        ci = (ROOT / ".github/workflows/ci.yml").read_text()
        self.assertIn("ci_fast_result.py", ci)
        pg = ci.split("  fast-risk-postgres:", 1)[1].split("  fast-result:", 1)[0]
        self.assertLess(pg.index("Restore dependency-addressed Python wheel cache"), pg.index("Prepare disposable PostgreSQL fixture"))
        self.assertIn("PLAN_RISK_ANY", ci)
        table = (ROOT / ".github/ci/suites.json").read_text()
        self.assertIn("tests/m4/", table)
        self.assertIn("src/tasks/", table)

if __name__ == "__main__":
    unittest.main(verbosity=2)
