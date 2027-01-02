#!/usr/bin/env python3
"""Static safety checks for Gauge-owned fast/outer CI workflows."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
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
        self.assertIn("uses: ./.github/workflows/risk-shard.yml", ci)
        self.assertEqual(ci.count("uses: ./.github/workflows/risk-shard.yml"), 4)
        self.assertIn("fast-risk-live-web-postgres:", ci)
        self.assertIn("browser_enabled:", ci)
        self.assertIn("risk_jobs: ${{ steps.plan.outputs.risk_jobs }}", ci)
        self.assertIn("PLAN_RISK_JOBS", ci)
        risk = self.text("risk-shard.yml")
        self.assertIn("workflow_call:", risk)
        self.assertIn("--shard", risk)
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
        self.assertIn("ci_cheap_gates.py --phase schema", ci)
        self.assertIn("target schema version", ci)
        self.assertIn("github.ref == 'refs/heads/main'", ci)
        self.assertIn("inputs.main_ref", self.text("risk-shard.yml"))
        self.assertIn("fixture-queue:", ci)
        self.assertIn("fixture-intake:", ci)
        self.assertIn("fixture-keyring_http:", ci)
        self.assertIn("fixture-keyring_mcp:", ci)
        for fid in ("queue", "intake", "keyring_http", "keyring_mcp"):
            self.assertIn(f"plasma-fixture-{fid}-${{{{ github.run_id }}}}-${{{{ github.run_attempt }}}}", ci)
            self.assertIn(f"plasma-fixture-manifest-{fid}-${{{{ github.run_id }}}}-${{{{ github.run_attempt }}}}", ci)
        self.assertIn("ci_build_fixtures.py", ci)
        self.assertIn("--print-toolchain-id", ci)
        risk = self.text("risk-shard.yml")
        self.assertEqual(risk.count("--fixtures-root"), 4)
        self.assertIn("--expected-toolchain-id", risk)
        self.assertIn(
            "needs: [plan, native-root-build, fresh-browser-build, fixture-queue, fixture-intake, "
            "fixture-keyring_http, fixture-keyring_mcp]", ci,
        )

    def test_no_heavy_outer_matrix_remains_on_fast_push(self):
        ci = self.text("ci.yml")
        for heavy in ("domain-native:", "fresh-build:", "fresh-proof:", "fresh-product:", "native-trust:", "lean-verification-legacy:"):
            self.assertNotIn(heavy, ci, heavy)
        outer = self.text("outer.yml")
        self.assertIn("name: Plasma outer checks", outer)
        self.assertNotIn("schedule:", outer)
        scheduler = self.text("outer-schedule.yml")
        self.assertIn("cron: '17 * * * *'", scheduler)
        self.assertIn("actions: write", scheduler)
        self.assertNotIn("contents:", scheduler)
        self.assertNotIn("checkout", scheduler)
        self.assertIn("outer.yml/dispatches", scheduler)
        self.assertIn('"reason": "hourly-verification"', scheduler)
        self.assertIn('"formal_release_gate": "true"', scheduler)
        self.assertIn("GITHUB_TOKEN: ${{ github.token }}", scheduler)
        self.assertNotIn("  push:", outer)
        self.assertNotIn("  pull_request:", outer)
        for old in ("native-root-checks:", "native-contracts-general:", "native-providers:", "native-repository-d1:",
                    "domain-native:", "frontend-feasibility:", "s3-feasibility:", "fresh-proof:", "fresh-build:",
                    "fresh-challenge:", "fresh-product:", "fresh-product-join:", "formal-release-gate:"):
            self.assertIn(old, outer, old)
        self.assertIn("inputs.formal_release_gate", outer)
        self.assertIn("plasma-outer-hourly", outer)
        self.assertIn("plasma-outer-{0}", outer)
        self.assertIn("inputs.reason == 'hourly-verification'", outer)
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'schedule' || inputs.reason == 'hourly-verification' }}", outer)
        gate = outer.split("  formal-release-gate:", 1)[1].split("  ci-failure-triage:", 1)[0]
        self.assertIn("github.event_name == 'schedule'", gate)
        self.assertIn("inputs.formal_release_gate", gate)
        self.assertIn("verdict-artifact-id", gate)
        self.assertIn("id: upload-verdict", gate)
        self.assertIn("FORMAL_VERDICT", outer)
        self.assertIn("gh run download", outer)

    def test_other_heavy_workflows_off_push(self):
        recovered = self.text("recovered-native.yml")
        self.assertIn("cron: '43 * * * *'", recovered)
        self.assertNotIn("  push:", recovered)
        self.assertNotIn("  pull_request:", recovered)
        comparator = self.text("native-comparator-fixture.yml")
        self.assertIn("workflow_dispatch:", comparator)
        self.assertNotIn("  pull_request:", comparator)
        self.assertNotIn("  push:", comparator)

    def test_fast_smoke_commands_are_shared_between_ci_and_preflight(self):
        smoke_path = ROOT / ".github/scripts/ci_fast_smoke.py"
        self.assertTrue(smoke_path.is_file())
        spec = importlib.util.spec_from_file_location("ci_fast_smoke", smoke_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(
            [row["id"] for row in module.COMMANDS],
            ["native_cli", "config_cli", "migrate_cli", "test_harness", "bench_board", "bench_assert"],
        )
        self.assertEqual(
            [row["id"] for row in module.COMMANDS if row["phase"] == "cli"],
            ["native_cli", "config_cli", "migrate_cli"],
        )
        self.assertEqual(
            [row["id"] for row in module.COMMANDS if row["phase"] == "ready"],
            ["test_harness", "bench_board", "bench_assert"],
        )
        ci = self.text("ci.yml")
        fast_smoke = ci.split("  fast-smoke:", 1)[1].split("  fast-risk-", 1)[0]
        self.assertIn("python3 .github/scripts/ci_fast_smoke.py --phase cli", fast_smoke)
        self.assertIn("python3 .github/scripts/ci_fast_smoke.py --phase ready", fast_smoke)
        for direct in (
            "tests/coordinator/native_cli.py",
            "tests/coordinator/config_cli.py",
            "tests/coordinator/migrate_cli.py",
            "tests/perf/test_harness.py",
            "tests/perf/bench.py board",
            "Fast native optimized signed-fixture listener persistence and HTTP readiness PASS",
        ):
            self.assertNotIn(direct, fast_smoke)
        preflight = (ROOT / "scripts/ci-preflight").read_text()
        self.assertIn(".github/scripts/ci_fast_smoke.py", preflight)
        self.assertIn('"fast-smoke"', preflight)
        self.assertIn('"fast-smoke"', preflight)
        for direct in (
            "tests/coordinator/native_cli.py",
            "tests/coordinator/config_cli.py",
            "tests/coordinator/migrate_cli.py",
            "tests/perf/test_harness.py",
            "tests/perf/bench.py board",
        ):
            self.assertNotIn(direct, preflight)

    def test_cheap_gates_are_shared_between_ci_and_preflight(self):
        gates_path = ROOT / ".github/scripts/ci_cheap_gates.py"
        self.assertTrue(gates_path.is_file())
        spec = importlib.util.spec_from_file_location("ci_cheap_gates", gates_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(
            [(row["id"], row["phase"]) for row in module.COMMANDS],
            [
                ("schema_gate", "schema"),
                ("root_artifact_tests", "prebuild"),
                ("consent_assets", "prebuild"),
                ("root_artifact_pack", "pack"),
                ("root_artifact_restore", "restore"),
                ("root_artifact_ldd", "restore"),
            ],
        )
        ci = self.text("ci.yml")
        plan = ci.split("  plan:", 1)[1].split("  fixture-queue:", 1)[0]
        self.assertIn("ci_cheap_gates.py --phase schema", plan)
        native_build = ci.split("  native-root-build:", 1)[1].split("  native-unit-tests:", 1)[0]
        self.assertIn("ci_cheap_gates.py --phase prebuild", native_build)
        self.assertIn("ci_cheap_gates.py --phase pack", native_build)
        fast_smoke = ci.split("  fast-smoke:", 1)[1].split("  fast-risk-", 1)[0]
        self.assertIn("ci_cheap_gates.py --phase restore", fast_smoke)
        risk = self.text("risk-shard.yml")
        self.assertIn("ci_cheap_gates.py --phase restore", risk)
        for direct in (
            "python3 tests/coordinator/test_root_artifact.py",
            "python3 toolchain/gen-consent-assets.py --check",
            "tests/coordinator/root_artifact.py pack",
            "tests/coordinator/root_artifact.py restore",
            "LINKED=$(ldd",
        ):
            self.assertNotIn(direct, ci)
            self.assertNotIn(direct, risk)
        preflight = (ROOT / "scripts/ci-preflight").read_text()
        self.assertIn(".github/scripts/ci_cheap_gates.py", preflight)
        for phase in ("schema", "prebuild", "pack", "restore"):
            self.assertIn(f'"{phase}"', preflight)
        self.assertIn('"schema-gate"', preflight)
        self.assertIn('"root-gates"', preflight)
        self.assertIn('"root-artifact-pack"', preflight)
        self.assertIn('"root-artifact-restore"', preflight)
        for direct in (
            "tests/coordinator/test_root_artifact.py",
            "toolchain/gen-consent-assets.py",
            "tests/coordinator/root_artifact.py",
            "schema_gate.py",
        ):
            self.assertNotIn(direct, preflight)
        docs = (ROOT / "docs/ci/jobs.md").read_text()
        self.assertIn("Hosted-only steps not run by local preflight", docs)
        self.assertIn("ci_cheap_gates.py", docs)

    def test_cheap_gates_refuse_empty_or_missing_arguments_before_running(self):
        script = str(ROOT / ".github/scripts/ci_cheap_gates.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            bundle = root / "bundle.tar"
            out = root / "restored"
            cases = (
                (["--phase", "pack", "--binary", "", "--libpq", str(root / "libpq.so"),
                  "--bundle", str(bundle)], "--binary"),
                (["--phase", "pack", "--libpq", str(root / "libpq.so"),
                  "--bundle", str(bundle)], "--binary"),
                (["--phase", "pack", "--binary", str(root / "plasma"),
                  "--libpq", "", "--bundle", str(bundle)], "--libpq"),
                (["--phase", "pack", "--binary", str(root / "plasma"),
                  "--libpq", str(root / "libpq.so"), "--bundle", ""], "--bundle"),
                (["--phase", "restore", "--bundle", str(bundle),
                  "--sha256", "", "--out", str(out)], "--sha256"),
                (["--phase", "restore", "--bundle", str(bundle),
                  "--sha256", "a" * 64, "--out", ""], "--out"),
                (["--phase", "restore", "--bundle", str(bundle),
                  "--sha256", "a" * 64], "--out"),
                (["--phase", "schema", "--repo", ""], "--repo"),
            )
            for args, expected in cases:
                with self.subTest(args=args):
                    res = subprocess.run(
                        [sys.executable, script, *args],
                        text=True, capture_output=True,
                    )
                    self.assertNotEqual(res.returncode, 0)
                    self.assertIn(expected, res.stderr)
                    self.assertNotIn("CHEAP-GATE", res.stderr)
                    self.assertFalse(bundle.exists())
                    self.assertFalse(out.exists())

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
        needs = {
            "plan": {"result": "success"},
            "native-root-build": {"result": "success"},
            "native-unit-tests": {"result": "success"},
            "fresh-browser-build": {"result": "success"},
            "fresh-oci-build": {"result": "success"},
            "fast-smoke": {"result": "success"},
            "fixture-queue": {"result": "skipped"},
            "fixture-intake": {"result": "skipped"},
            "fixture-keyring_http": {"result": "skipped"},
            "fixture-keyring_mcp": {"result": "skipped"},
        }
        for prefix in ("live-web", "core-domain"):
            for backend in ("sqlite", "postgres"):
                needs[f"fast-risk-{prefix}-{backend}"] = {"result": "skipped"}
        return needs

    def test_fast_result_requires_every_planned_risk_shard(self):
        mod = self.load("ci_fast_result")
        needs = self.base_needs()
        jobs = ["live-web:sqlite", "core-domain:postgres"]
        errors = mod.validate(needs, True, False, True, True, False, [], jobs)
        self.assertTrue(any("fast-risk-live-web-sqlite required by plan but got skipped" in e for e in errors), errors)
        self.assertTrue(any("fast-risk-core-domain-postgres required by plan but got skipped" in e for e in errors), errors)
        needs["fast-risk-live-web-sqlite"] = {"result": "success"}
        needs["fast-risk-core-domain-postgres"] = {"result": "cancelled"}
        errors = mod.validate(needs, True, False, True, True, False, [], jobs)
        self.assertTrue(any("fast-risk-core-domain-postgres required by plan but got cancelled" in e for e in errors), errors)
        needs["fast-risk-core-domain-postgres"] = {"result": "failure"}
        errors = mod.validate(needs, True, False, True, True, False, [], jobs)
        self.assertTrue(any("fast-risk-core-domain-postgres required by plan but got failure" in e for e in errors), errors)
        del needs["fast-risk-core-domain-postgres"]
        errors = mod.validate(needs, True, False, True, True, False, [], jobs)
        self.assertTrue(any("risk shard fast-risk-core-domain-postgres missing from needs" in e for e in errors), errors)
        needs["fast-risk-core-domain-postgres"] = {"result": "success"}
        self.assertEqual(mod.validate(needs, True, False, True, True, False, [], jobs), [])
        errors = mod.validate(needs, True, False, True, True, False, [], ["bad"])
        self.assertTrue(any("invalid planned risk shard key" in e for e in errors), errors)
        errors = mod.validate(needs, True, False, True, True, False, [], [])
        self.assertTrue(any("plan selected suites but no risk shard jobs" in e for e in errors), errors)
        needs["fast-risk-live-web-postgres"] = {"result": "success"}
        errors = mod.validate(needs, True, False, True, True, False, [], jobs)
        self.assertTrue(any("unselected risk shard fast-risk-live-web-postgres expected skipped" in e for e in errors), errors)

    def test_fast_result_requires_selected_fixture_jobs(self):
        mod = self.load("ci_fast_result")
        needs = self.base_needs()
        jobs = ["core-domain:sqlite", "core-domain:postgres"]
        errors = mod.validate(needs, True, False, True, True, True, ["queue", "intake"], jobs)
        self.assertTrue(any("fixture-queue required by plan" in e for e in errors), errors)
        self.assertTrue(any("fixture-intake required by plan" in e for e in errors), errors)
        self.assertTrue(any("risk shard fast-risk-core-domain-sqlite required by plan" in e for e in errors), errors)
        needs["fixture-queue"] = {"result": "success"}
        needs["fixture-intake"] = {"result": "success"}
        needs["fast-risk-core-domain-sqlite"] = {"result": "success"}
        needs["fast-risk-core-domain-postgres"] = {"result": "success"}
        self.assertEqual(mod.validate(needs, True, False, True, True, True, ["queue", "intake"], jobs), [])
        needs["fixture-intake"] = {"result": "skipped"}
        self.assertTrue(any("fixture-intake required by plan" in e for e in
                            mod.validate(needs, True, False, True, True, True, ["queue", "intake"], jobs)))
        needs["fixture-intake"] = {"result": "success"}
        self.assertTrue(any("no fixture build job for mystery" in e for e in
                            mod.validate(needs, True, False, True, True, True, ["queue", "intake", "mystery"], jobs)))
        auth_keyring_jobs = ["live-web:sqlite", "live-web:postgres"]
        auth_needs = self.base_needs()
        auth_needs["fast-risk-live-web-sqlite"] = {"result": "success"}
        auth_needs["fast-risk-live-web-postgres"] = {"result": "success"}
        errors = mod.validate(
            auth_needs, True, False, True, True, True,
            ["keyring_http", "keyring_mcp"], auth_keyring_jobs,
        )
        self.assertTrue(any("fixture-keyring_http required by plan" in e for e in errors), errors)
        self.assertTrue(any("fixture-keyring_mcp required by plan" in e for e in errors), errors)
        auth_needs["fixture-keyring_http"] = {"result": "success"}
        auth_needs["fixture-keyring_mcp"] = {"result": "success"}
        self.assertEqual(
            mod.validate(auth_needs, True, False, True, True, True,
                         ["keyring_http", "keyring_mcp"], auth_keyring_jobs),
            [],
        )

    def test_runner_resolves_fixture_manifest_and_rejects_missing_placeholder(self):
        mod = self.load("ci_run_suites")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            fixture_dir = root / "queue-fixture"
            (fixture_dir / "queue").mkdir(parents=True)
            binary = fixture_dir / "queue" / "queue"
            helper = fixture_dir / "queue" / "helper_fixture.py"
            binary.write_text("bin")
            binary.chmod(0o644)
            helper.write_text("helper")
            import hashlib, json
            manifest = {
                "schemaVersion": 1,
                "candidate": "a" * 40,
                "toolchainId": "host:test",
                "fixtures": {"queue": {
                    "binary": "queue/queue",
                    "helper": "queue/helper_fixture.py",
                    "binarySha256": hashlib.sha256(b"bin").hexdigest(),
                    "helperSha256": hashlib.sha256(b"helper").hexdigest(),
                }},
            }
            (fixture_dir / "manifest.json").write_text(json.dumps(manifest))
            script = root / "run.py"
            script.write_text(
                "import json, os, sys\n"
                "print(json.dumps({k: os.environ.get(k) for k in "
                "['LANE_BACKEND','LANE_BIN','LANE_HELPER']}))\n"
            )
            table = {"suites": [{
                "id": "core-domain",
                "sqlite": [{
                    "argv": [sys.executable, str(script)],
                    "env": {
                        "LANE_BACKEND": "sqlite",
                        "LANE_BIN": "{fixture_queue_bin}",
                        "LANE_HELPER": "{fixture_queue_helper}",
                    },
                }],
            }]}
            table_path = root / "suites.json"
            table_path.write_text(json.dumps(table))
            plan_path = root / "plan.json"
            plan_path.write_text(json.dumps({"selectedSuites": ["core-domain"]}))
            venv = root / "venv"
            base = [
                sys.executable, str(ROOT / ".github/scripts/ci_run_suites.py"),
                "--plan", str(plan_path), "--table", str(table_path),
                "--backend", "sqlite", "--root", str(root),
                "--binary", str(script), "--venv", str(venv), "--scratch", str(root),
                "--fixtures-root", str(fixture_dir), "--revision", "a" * 40,
                "--expected-toolchain-id", "host:test",
            ]
            res = subprocess.run(base, text=True, capture_output=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            row = json.loads([l for l in res.stdout.splitlines() if l.startswith("{")][-1])
            self.assertEqual(row["LANE_BIN"], str(binary.resolve()))
            self.assertEqual(row["LANE_HELPER"], str(helper.resolve()))
            self.assertTrue(binary.stat().st_mode & 0o100)
            bad = list(base)
            bad[bad.index(str(fixture_dir))] = str(root / "missing")
            res = subprocess.run(bad, text=True, capture_output=True)
            self.assertEqual(res.returncode, 1)
            self.assertIn("missing fixture manifest", res.stderr)
            wrong = list(base)
            wrong[wrong.index("host:test")] = "host:other"
            res = subprocess.run(wrong, text=True, capture_output=True)
            self.assertEqual(res.returncode, 1)
            self.assertIn("fixture toolchain mismatch", res.stderr)
            missing_toolchain = dict(manifest)
            missing_toolchain.pop("toolchainId")
            (fixture_dir / "manifest.json").write_text(json.dumps(missing_toolchain))
            res = subprocess.run(base, text=True, capture_output=True)
            self.assertEqual(res.returncode, 1)
            self.assertIn("missing toolchain id", res.stderr)

    def test_runner_lists_if_file_skips_in_step_summary(self):
        mod = self.load("ci_run_suites")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            table = {"suites": [{
                "id": "demo", "shard": "live-web", "sqlite": [
                    {"argv": [sys.executable, "-c", "print('ok')"], "if_file": "missing/optional-test.py"},
                ],
            }]}
            table_path = root / "suites.json"
            table_path.write_text(json.dumps(table))
            plan_path = root / "plan.json"
            plan_path.write_text(json.dumps({"selectedSuites": ["demo"]}))
            summary = root / "summary.md"
            env = dict(os.environ, GITHUB_STEP_SUMMARY=str(summary), PYTHONDONTWRITEBYTECODE="1")
            res = subprocess.run([
                sys.executable, str(ROOT / ".github/scripts/ci_run_suites.py"),
                "--plan", str(plan_path), "--table", str(table_path),
                "--backend", "sqlite", "--root", str(root),
                "--binary", str(table_path), "--venv", str(root), "--scratch", str(root),
            ], env=env, text=True, capture_output=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            text = summary.read_text()
            self.assertIn("- skip `demo` [sqlite 1] missing optional lane test `missing/optional-test.py`", text)
            self.assertIn("skipped=1", text)

    def test_non_main_requires_main_artifacts_skipped(self):
        mod = self.load("ci_fast_result")
        needs = self.base_needs()
        needs["fresh-browser-build"] = {"result": "skipped"}
        needs["fresh-oci-build"] = {"result": "skipped"}
        self.assertEqual(mod.validate(needs, True, False, False, False, False, [], []), [])
        needs["fresh-oci-build"] = {"result": "success"}
        self.assertTrue(any("non-main expected fresh-oci-build=skipped" in e for e in mod.validate(needs, True, False, False, False, False, [], [])))

    def test_runner_dedupes_mcp_oauth_ignoring_output_path(self):
        mod = self.load("ci_run_suites")
        first = ["python", "tests/coordinator/mcp_oauth_root.py", "--out", "a.json", "--backend", "sqlite", "--repo", "x"]
        second = ["python", "tests/coordinator/mcp_oauth_root.py", "--out", "b.json", "--backend", "sqlite", "--repo", "x"]
        third = ["python", "tests/coordinator/mcp_oauth_root.py", "--out", "b.json", "--backend", "postgres", "--repo", "x"]
        self.assertEqual(mod.command_key(first), mod.command_key(second))
        self.assertNotEqual(mod.command_key(first), mod.command_key(third))

    def runner_fixture(self, root: pathlib.Path, script: pathlib.Path, table: dict):
        table_path = root / "suites.json"
        table_path.write_text(json.dumps(table))
        plan_path = root / "plan.json"
        plan_path.write_text(json.dumps({"selectedSuites": [
            row["id"] for row in table["suites"]
        ]}))
        scratch = root / "scratch"
        scratch.mkdir(exist_ok=True)
        base = [
            sys.executable, str(ROOT / ".github/scripts/ci_run_suites.py"),
            "--plan", str(plan_path), "--table", str(table_path),
            "--backend", "sqlite", "--root", str(root),
            "--binary", str(script), "--venv", str(root), "--scratch", str(scratch),
        ]
        return base, scratch

    def test_runner_parallel_matches_serial_and_isolates_scratch_and_tmpdir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            marks = root / "marks"
            marks.mkdir()
            script = root / "probe.py"
            script.write_text(
                "import json, os, pathlib, sys\n"
                "ident, marks, scratch = sys.argv[1:]\n"
                "tmp = os.environ['TMPDIR']\n"
                "pathlib.Path(marks, ident + '.json').write_text(json.dumps({\n"
                "  'scratch': scratch, 'tmpdir': tmp,\n"
                "  'scratch_mode': os.stat(scratch).st_mode & 0o777,\n"
                "  'tmpdir_mode': os.stat(tmp).st_mode & 0o777,\n"
                "}))\n"
            )
            def cmd(ident):
                return [sys.executable, str(script), ident, str(marks), "{scratch}"]
            table = {"suites": [
                {"id": "alpha", "sqlite": [cmd("alpha1"), cmd("alpha2")], "postgres": []},
                {"id": "beta", "sqlite": [cmd("beta1"), cmd("beta2")], "postgres": []},
            ]}
            base, scratch = self.runner_fixture(root, script, table)
            serial_ev = root / "serial.json"
            parallel_ev = root / "parallel.json"
            serial = subprocess.run(
                base + ["--jobs", "1", "--evidence-out", str(serial_ev)],
                text=True, capture_output=True,
            )
            self.assertEqual(serial.returncode, 0, serial.stderr)
            parallel = subprocess.run(
                base + ["--jobs", "2", "--evidence-out", str(parallel_ev)],
                text=True, capture_output=True,
            )
            self.assertEqual(parallel.returncode, 0, parallel.stderr)
            serial_data = json.loads(serial_ev.read_text())
            parallel_data = json.loads(parallel_ev.read_text())
            self.assertEqual(serial_data, parallel_data)
            self.assertEqual(serial_data["planned"], 4)
            self.assertEqual(serial_data["notRunAfterFailure"], 0)
            self.assertEqual(
                serial_data["ran"] + serial_data["skipped"] + serial_data["failed"]
                + serial_data["notRunAfterFailure"],
                serial_data["planned"],
            )
            self.assertEqual(
                [line for line in serial.stdout.splitlines() if line.startswith("- ")],
                [line for line in parallel.stdout.splitlines() if line.startswith("- ")],
            )
            # Command start lines are emitted immediately by worker threads, so
            # ordering between parallel commands is not guaranteed.
            self.assertEqual(
                sorted(line for line in serial.stdout.splitlines() if line.startswith("RUN ")),
                sorted(line for line in parallel.stdout.splitlines() if line.startswith("RUN ")),
            )
            for name in ("RUN ", "FINISH ", "- totals:"):
                self.assertIn(name, parallel.stdout)
            self.assertIn("seconds=", parallel.stdout)
            self.assertIn("alpha1", parallel.stdout)
            rows = [json.loads((marks / f"{name}.json").read_text())
                    for name in ("alpha1", "alpha2", "beta1", "beta2")]
            self.assertEqual(len({row["scratch"] for row in rows}), 4)
            self.assertEqual(len({row["tmpdir"] for row in rows}), 4)
            for row in rows:
                self.assertTrue(pathlib.Path(row["scratch"]).is_relative_to(scratch))
                self.assertEqual(row["scratch_mode"], 0o700)
                self.assertEqual(row["tmpdir"], str(pathlib.Path(row["scratch"]) / "tmp"))
                self.assertEqual(row["tmpdir_mode"], 0o700)

    def test_runner_parallel_workers_overlap_and_do_not_retry_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            marks = root / "marks"
            marks.mkdir()
            barrier = root / "barrier.py"
            barrier.write_text(
                "import pathlib, sys, time\n"
                "ident, marks = sys.argv[1:]\n"
                "marks = pathlib.Path(marks)\n"
                "peer = 'b' if ident == 'a' else 'a'\n"
                "(marks / (ident + '.started')).write_text('x')\n"
                "deadline = time.monotonic() + 5\n"
                "while not (marks / (peer + '.started')).exists():\n"
                "    if time.monotonic() > deadline:\n"
                "        print('worker never overlapped', file=sys.stderr)\n"
                "        raise SystemExit(7)\n"
                "    time.sleep(0.02)\n"
            )
            table = {"suites": [{
                "id": "alpha",
                "sqlite": [
                    [sys.executable, str(barrier), "a", str(marks)],
                    [sys.executable, str(barrier), "b", str(marks)],
                ],
                "postgres": [],
            }]}
            base, _ = self.runner_fixture(root, barrier, table)
            res = subprocess.run(base + ["--jobs", "2"], text=True, capture_output=True)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

            fail_script = root / "fail.py"
            fail_script.write_text(
                "import os, sys, time\n"
                "mode = sys.argv[1]\n"
                "if mode == 'slow-pass': time.sleep(0.1)\n"
                "if mode == 'fail':\n"
                "    print('error: deliberate failure')\n"
                "    raise SystemExit(3)\n"
                "print('ok', mode)\n"
            )
            table = {"suites": [
                {"id": "first", "sqlite": [
                    [sys.executable, str(fail_script), "pass"],
                    [sys.executable, str(fail_script), "fail"],
                    [sys.executable, str(fail_script), "after"],
                ], "postgres": []},
                {"id": "second", "sqlite": [
                    [sys.executable, str(fail_script), "pass"],
                ], "postgres": []},
            ]}
            base, _ = self.runner_fixture(root, fail_script, table)
            serial_ev = root / "serial-fail.json"
            parallel_ev = root / "parallel-fail.json"
            serial = subprocess.run(
                base + ["--jobs", "1", "--evidence-out", str(serial_ev)],
                text=True, capture_output=True,
            )
            parallel = subprocess.run(
                base + ["--jobs", "2", "--evidence-out", str(parallel_ev)],
                text=True, capture_output=True,
            )
            self.assertEqual(serial.returncode, 1)
            self.assertEqual(parallel.returncode, 1)
            self.assertEqual(json.loads(serial_ev.read_text()), json.loads(parallel_ev.read_text()))
            evidence = json.loads(parallel_ev.read_text())
            self.assertEqual(evidence["failure"]["suite"], "first")
            self.assertEqual(evidence["failure"]["exitCode"], 3)
            self.assertIn("error: deliberate failure", evidence["failure"]["lastErrorLines"])
            self.assertIn("error: deliberate failure", parallel.stdout)
            self.assertIn("FAIL suite=first exit=3", parallel.stdout)
            self.assertEqual(
                [line for line in serial.stdout.splitlines() if line.startswith("- ")],
                [line for line in parallel.stdout.splitlines() if line.startswith("- ")],
            )

    def test_runner_fails_when_planned_command_never_ran(self):
        mod = self.load("ci_run_suites")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            script = root / "probe.py"
            script.write_text("print('probe ran')\n")
            table = {"suites": [{
                "id": "demo",
                "sqlite": [
                    [sys.executable, str(script), "1"],
                    [sys.executable, str(script), "2"],
                    [sys.executable, str(script), "3"],
                ],
                "postgres": [],
            }]}
            table_path = root / "suites.json"
            table_path.write_text(json.dumps(table))
            plan_path = root / "plan.json"
            plan_path.write_text(json.dumps({"selectedSuites": ["demo"]}))
            original = mod.execute_task
            saved = {
                sig: signal.getsignal(sig)
                for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
            }
            try:
                for jobs in ("1", "2"):
                    with self.subTest(jobs=jobs):
                        evidence_path = root / f"evidence-{jobs}.json"
                        calls = []

                        def dropping_execute(event, task_root, backend):
                            calls.append(event["index"])
                            if event["index"] == 2:
                                return None
                            return original(event, task_root, backend)

                        mod.execute_task = dropping_execute
                        output = io.StringIO()
                        with contextlib.redirect_stdout(output):
                            rc = mod.main([
                                "--plan", str(plan_path), "--table", str(table_path),
                                "--backend", "sqlite", "--root", str(root),
                                "--binary", str(script), "--venv", str(root),
                                "--scratch", str(root / f"scratch-{jobs}"),
                                "--jobs", jobs, "--evidence-out", str(evidence_path),
                            ])
                        self.assertEqual(rc, 1, output.getvalue())
                        self.assertIn("planned command never ran", output.getvalue())
                        evidence = json.loads(evidence_path.read_text())
                        self.assertEqual(evidence["result"], "fail")
                        self.assertEqual(evidence["planned"], 3)
                        self.assertEqual(evidence["ran"], 1)
                        self.assertEqual(evidence["failed"], 1)
                        self.assertEqual(evidence["notRunAfterFailure"], 1)
                        self.assertEqual(
                            evidence["ran"] + evidence["skipped"] + evidence["failed"]
                            + evidence["notRunAfterFailure"],
                            evidence["planned"],
                        )
                        self.assertEqual(
                            evidence["failure"]["error"], "planned command never ran"
                        )
                        self.assertEqual(
                            [row["status"] for row in evidence["suites"]["demo"]["commands"]],
                            ["pass", "fail", "not-run-after-failure"],
                        )
                        self.assertIn(
                            "not-run-after-failure=1 planned=3", output.getvalue()
                        )
            finally:
                mod.execute_task = original
                for sig, handler in saved.items():
                    signal.signal(sig, handler)

    def test_runner_interruption_prints_tail_and_writes_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            ready = root / "ready"
            script = root / "slow.py"
            script.write_text(
                "import pathlib, sys, time\n"
                "ready = pathlib.Path(sys.argv[1])\n"
                "print('line before interrupt', flush=True)\n"
                "ready.write_text('ready')\n"
                "time.sleep(60)\n"
            )
            table = {"suites": [{
                "id": "slow",
                "sqlite": [[sys.executable, str(script), str(ready)]],
                "postgres": [],
            }]}
            base, scratch = self.runner_fixture(root, script, table)
            evidence_path = root / "interrupted.json"
            runner = subprocess.Popen(
                base + ["--jobs", "2", "--evidence-out", str(evidence_path)],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 10
                while not ready.exists():
                    if runner.poll() is not None:
                        out, _ = runner.communicate()
                        self.fail(f"runner exited before command start: {out}")
                    if time.monotonic() > deadline:
                        self.fail("command did not start")
                    time.sleep(0.05)
                runner.terminate()
                out, _ = runner.communicate(timeout=10)
            finally:
                if runner.poll() is None:
                    runner.kill()
                    runner.wait(timeout=5)
            self.assertEqual(runner.returncode, 128 + signal.SIGTERM, out)
            self.assertIn("INTERRUPTED suite=slow", out)
            self.assertIn("line before interrupt", out)
            evidence = json.loads(evidence_path.read_text())
            self.assertEqual(evidence["status"], "interrupted")
            self.assertEqual(evidence["result"], "interrupted")
            self.assertEqual(evidence["signal"], signal.SIGTERM)
            self.assertEqual(len(evidence["interruptedCommands"]), 1)
            command = evidence["interruptedCommands"][0]
            self.assertEqual(command["suite"], "slow")
            self.assertIn("line before interrupt", command["lastErrorLines"])
            output_path = pathlib.Path(command["output"])
            self.assertTrue(output_path.is_relative_to(scratch))
            self.assertIn("line before interrupt", output_path.read_text())

    def test_runner_reports_sigkill_as_oom_and_keeps_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            script = root / "killed.py"
            script.write_text(
                "import os, signal\n"
                "os.kill(os.getpid(), signal.SIGKILL)\n"
            )
            table = {"suites": [{
                "id": "killer",
                "sqlite": [[sys.executable, str(script)]],
                "postgres": [],
            }]}
            base, _ = self.runner_fixture(root, script, table)
            evidence = root / "evidence.json"
            res = subprocess.run(
                base + ["--jobs", "2", "--evidence-out", str(evidence)],
                text=True, capture_output=True,
            )
            self.assertNotEqual(res.returncode, 0)
            data = json.loads(evidence.read_text())
            self.assertTrue(data["failure"].get("oom"))
            self.assertEqual(data["failure"]["exitCode"], -9)
            self.assertIn("OOM: suite=killer backend=sqlite", res.stdout)
            self.assertIn("FAIL suite=killer exit=-9", res.stdout)
            self.assertTrue(any(line.startswith("OOM:")
                                for line in data["failure"]["lastErrorLines"]))

    def test_runner_signal_kills_child_process_groups_without_orphans(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            pidfile = root / "child.pid"
            ready = root / "child.ready"
            server = root / "spawn_child.py"
            server.write_text(
                "import pathlib, subprocess, sys, time\n"
                "pidfile, ready = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])\n"
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                "pidfile.write_text(str(child.pid))\n"
                "ready.write_text('ready')\n"
                "time.sleep(60)\n"
            )
            table = {"suites": [{
                "id": "holder",
                "sqlite": [[sys.executable, str(server), str(pidfile), str(ready)]],
                "postgres": [],
            }]}
            base, _ = self.runner_fixture(root, server, table)
            runner = subprocess.Popen(
                base + ["--jobs", "2"], text=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 10
                while not ready.exists():
                    if runner.poll() is not None:
                        out, _ = runner.communicate()
                        self.fail(f"runner exited before child started: {out}")
                    if time.monotonic() > deadline:
                        self.fail("child process did not start")
                    time.sleep(0.05)
                child_pid = int(pidfile.read_text())
                os.kill(child_pid, 0)
                runner.terminate()
                out, _ = runner.communicate(timeout=10)
                self.assertNotEqual(runner.returncode, 0)
                deadline = time.monotonic() + 5
                while True:
                    try:
                        os.kill(child_pid, 0)
                    except ProcessLookupError:
                        break
                    if time.monotonic() > deadline:
                        try:
                            os.kill(child_pid, 9)
                        except ProcessLookupError:
                            pass
                        self.fail(f"orphan child process {child_pid} survived: {out}")
                    time.sleep(0.05)
            finally:
                if runner.poll() is None:
                    runner.kill()
                    runner.wait(timeout=5)

    def test_port_reservation_is_disjoint_across_parallel_processes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            env = dict(
                os.environ,
                PLASMA_PORT_RESERVATION_DIR=str(root / "ports"),
                PYTHONDONTWRITEBYTECODE="1",
            )
            probe = (
                "import json, pathlib, sys, time\n"
                f"sys.path.insert(0, {str(ROOT / 'tests/perf')!r})\n"
                "import bench\n"
                "ports = [bench.free_port() for _ in range(4)]\n"
                "pathlib.Path(sys.argv[1]).write_text(json.dumps(ports))\n"
                "time.sleep(0.5)\n"
            )
            procs = []
            for name in ("one", "two"):
                procs.append(subprocess.Popen(
                    [sys.executable, "-c", probe, str(root / f"{name}.json")],
                    env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                ))
            for proc in procs:
                out, err = proc.communicate(timeout=10)
                self.assertEqual(proc.returncode, 0, out + err)
            one = json.loads((root / "one.json").read_text())
            two = json.loads((root / "two.json").read_text())
            self.assertEqual(len(set(one + two)), 8)
            for port in one + two:
                self.assertGreaterEqual(port, 10000)
                self.assertLess(port, 19000)
            self.assertEqual((root / "ports").stat().st_mode & 0o777, 0o700)

    def test_runner_keeps_serial_suites_exclusive_and_in_order(self):
        table_data = json.loads((ROOT / ".github/ci/suites.json").read_text())
        by_id = {suite["id"]: suite for suite in table_data["suites"]}
        for suite_id in ("live-web", "events-beacon", "catalog-uploads", "bridge-sync"):
            self.assertTrue(by_id[suite_id].get("serial"), suite_id)
        for suite_id in ("auth-keyring", "core-domain", "cli-u4", "atlas-cli"):
            self.assertFalse(by_id[suite_id].get("serial", False), suite_id)
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            events = root / "events.txt"
            probe = root / "probe.py"
            probe.write_text(
                "import pathlib, sys, time\n"
                "events, ident = pathlib.Path(sys.argv[1]), sys.argv[2]\n"
                "with events.open('a') as fh: fh.write('START ' + ident + '\\n')\n"
                "time.sleep(0.15)\n"
                "with events.open('a') as fh: fh.write('END ' + ident + '\\n')\n"
            )
            def cmd(ident):
                return [sys.executable, str(probe), str(events), ident]
            table = {"suites": [
                {"id": "parallel-a", "sqlite": [cmd("pa1"), cmd("pa2")]},
                {"id": "serial-b", "serial": True, "sqlite": [cmd("sb1"), cmd("sb2")]},
                {"id": "parallel-c", "sqlite": [cmd("pc1")]},
            ]}
            base, _ = self.runner_fixture(root, probe, table)
            res = subprocess.run(
                base + ["--jobs", "2"], text=True, capture_output=True,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            lines = events.read_text().splitlines()
            start = lines.index("START sb1")
            self.assertEqual(
                lines[start:start + 4],
                ["START sb1", "END sb1", "START sb2", "END sb2"],
            )
            self.assertEqual(
                sorted(line.split()[1] for line in lines if line.startswith("START ")),
                ["pa1", "pa2", "pc1", "sb1", "sb2"],
            )

    def test_fixture_builder_substitutes_env_and_writes_manifest(self):
        mod = self.load("ci_build_fixtures")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            table = {"fixtures": [{
                "id": "demo", "suite": "demo-suite",
                "argv": [sys.executable, "-c",
                         "import pathlib,sys; out=pathlib.Path(sys.argv[1]); (out/'demo').mkdir();"
                         "(out/'demo'/'binary').write_text('binary');"
                         "(out/'demo'/'helper.py').write_text('helper');",
                         "{fixture_out}"],
                "env": {"DEMO_OUT": "{fixture_out}/demo"},
                "outputs": {"binary": "demo/binary", "helper": "demo/helper.py"},
            }]}
            plan = {"candidate": "a" * 40, "selectedSuites": ["demo-suite"], "fixtures": ["demo"]}
            out = root / "out"
            manifest = mod.build_fixture(
                root, table, plan, "demo", out, toolchain_id="docker-image:test",
            )
            entry = manifest["fixtures"]["demo"]
            self.assertEqual(entry["binary"], "demo/binary")
            self.assertEqual(entry["helper"], "demo/helper.py")
            self.assertEqual(entry["binarySha256"], hashlib.sha256(b"binary").hexdigest())
            self.assertEqual(manifest["toolchainId"], "docker-image:test")
            self.assertEqual(json.loads((out / "manifest.json").read_text()), manifest)

    def test_run_profiles_refuses_missing_or_mismatched_prebuilt_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            fake_python = root / "python"
            fake_python.write_text("#!/bin/sh\nexit 0\n")
            fake_python.chmod(0o755)
            libpq = root / "libpq.so"
            libpq.write_text("lib")
            fixture_dir = root / "fixture"
            fixture_dir.mkdir()
            binary = fixture_dir / "a5"
            binary.write_text("binary")
            binary.chmod(0o755)
            helper = fixture_dir / "helper_fixture.py"
            helper.write_text("helper")
            (fixture_dir / "provider.py").write_text("provider")
            env = dict(
                os.environ,
                A2_PYTHON=str(fake_python),
                D2_LIBPQ_SO=str(libpq),
                D2_LIBPQ_INCLUDE=str(root),
            )
            script = str(ROOT / "tests/keyring/run_profiles.sh")
            res = subprocess.run(
                ["sh", script, "http", "sqlite"], env=env, text=True, capture_output=True,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("KEYRING_BIN is required", res.stderr)
            env.update({
                "KEYRING_BIN": str(binary),
                "KEYRING_BIN_SHA256": "0" * 64,
                "KEYRING_HELPER": str(helper),
                "KEYRING_PROVIDER": str(fixture_dir / "provider.py"),
            })
            res = subprocess.run(
                ["sh", script, "http", "sqlite"], env=env, text=True, capture_output=True,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("refusing keyring http fixture binary", res.stderr)
            self.assertIn("does not match expected", res.stderr)
            env["KEYRING_BIN_SHA256"] = hashlib.sha256(b"binary").hexdigest()
            env["KEYRING_PROVIDER"] = str(root / "missing-provider.py")
            res = subprocess.run(
                ["sh", script, "http", "sqlite"], env=env, text=True, capture_output=True,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("fixture provider is missing", res.stderr)

    def test_host_toolchain_id_is_deterministic_and_required_by_manifest(self):
        mod = self.load("ci_build_fixtures")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            for name in ("blood", "clang"):
                exe = bin_dir / name
                exe.write_text(f"#!/bin/sh\necho '{name} version test'\n")
                exe.chmod(0o755)
            old_path = os.environ.get("PATH")
            os.environ["PATH"] = str(bin_dir) + os.pathsep + (old_path or "")
            try:
                first = mod.host_toolchain_id()
                second = mod.host_toolchain_id()
                self.assertTrue(first.startswith("host:"))
                self.assertEqual(first, second)
            finally:
                if old_path is None:
                    os.environ.pop("PATH", None)
                else:
                    os.environ["PATH"] = old_path
            self.assertTrue(first.startswith("host:"))

    def test_fast_workflow_uses_result_script_and_pip_cache_precedes_install(self):
        ci = (ROOT / ".github/workflows/ci.yml").read_text()
        self.assertIn("ci_fast_result.py", ci)
        risk = (ROOT / ".github/workflows/risk-shard.yml").read_text()
        self.assertLess(risk.index("Restore dependency-addressed Python wheel cache"), risk.index("Prepare disposable PostgreSQL fixture"))
        self.assertIn("PLAN_RISK_ANY", ci)
        self.assertIn("PLAN_RISK_JOBS", ci)
        self.assertIn("--shard", risk)
        table = (ROOT / ".github/ci/suites.json").read_text()
        self.assertIn("tests/m4/", table)
        self.assertIn("src/tasks/", table)

    def test_runner_filters_selected_suites_by_shard(self):
        mod = self.load("ci_run_suites")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            marker = root / "ran.txt"
            script = root / "record.py"
            script.write_text(
                "import pathlib,sys\n"
                "with pathlib.Path(sys.argv[1]).open('a') as f: f.write(sys.argv[2]+'\\n')\n"
            )
            table = {"suites": [
                {"id": "a", "shard": "one", "sqlite": [[sys.executable, str(script), str(marker), "a"]]},
                {"id": "b", "shard": "two", "sqlite": [[sys.executable, str(script), str(marker), "b"]]},
            ]}
            table_path = root / "suites.json"
            table_path.write_text(json.dumps(table))
            plan_path = root / "plan.json"
            plan_path.write_text(json.dumps({"selectedSuites": ["a", "b"]}))
            base = [
                sys.executable, str(ROOT / ".github/scripts/ci_run_suites.py"),
                "--plan", str(plan_path), "--table", str(table_path),
                "--backend", "sqlite", "--root", str(root),
                "--binary", str(script), "--venv", str(root), "--scratch", str(root),
            ]
            res = subprocess.run(base + ["--shard", "one"], text=True, capture_output=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(marker.read_text(), "a\n")
            self.assertIn("shard: `one`", res.stdout)
            marker.unlink()
            res = subprocess.run(base, text=True, capture_output=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(sorted(marker.read_text().splitlines()), ["a", "b"])


class OuterTriageTests(unittest.TestCase):
    def load(self):
        spec = importlib.util.spec_from_file_location("ci_failure_signal", ROOT / ".github/scripts/ci_failure_signal.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def baseline_verdict(self):
        policy = json.loads((ROOT / "verification/fresh/policy.json").read_text())
        blockers = [
            {"slot": s, "status": "blocked", "reason": "mandatory producer artifact missing"}
            for s in ("f12", "f13", "f14", "replay")
        ]
        blockers.append({"slot": "product", "status": "blocked", "reason": "mandatory product QA missing"})
        blockers.extend(
            {"case": case, "status": "blocked", "reason": "required fresh release capture missing"}
            for case in sorted(policy["requiredCaptures"])
        )
        return {"verificationVerdict": "blocked", "blockers": blockers,
                "counts": {"requiredProperties": len(policy["requiredCaptures"]),
                           "passedProperties": 0, "blockers": len(blockers)}}

    def test_known_missing_profile_and_rerun_are_not_regressions(self):
        mod = self.load()
        captures = mod.load_required_captures(str(ROOT / "verification/fresh/policy.json"))
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "verdict.json"
            verdict = self.baseline_verdict()
            path.write_text(json.dumps(verdict))
            result = mod.classify_outer_failure(["formal-release-gate"], str(path), captures)
            self.assertEqual(result["classification"], "known_missing_evidence")
            self.assertEqual(result["missing_slots"], ["f12", "f13", "f14", "replay"])
            self.assertEqual(result["known_capture_count"], 52)
            self.assertFalse(result["rerun_required"])
            verdict["blockers"].append({"slot": "candidate", "status": "blocked", "reason": "origin/main moved; rerun"})
            path.write_text(json.dumps(verdict))
            result = mod.classify_outer_failure(["formal-release-gate"], str(path), captures)
            self.assertEqual(result["classification"], "known_missing_evidence")
            self.assertTrue(result["rerun_required"])

    def test_new_failure_missing_slot_change_or_unexpected_blocker_is_regression(self):
        mod = self.load()
        captures = mod.load_required_captures(str(ROOT / "verification/fresh/policy.json"))
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "verdict.json"
            path.write_text(json.dumps(self.baseline_verdict()))
            self.assertEqual(
                mod.classify_outer_failure(["formal-release-gate", "native-trust"], str(path), captures)["classification"],
                "regression",
            )
            verdict = self.baseline_verdict()
            verdict["blockers"] = [b for b in verdict["blockers"]
                                   if not (b.get("slot") == "f14" and b.get("reason") == "mandatory producer artifact missing")]
            path.write_text(json.dumps(verdict))
            result = mod.classify_outer_failure(["formal-release-gate"], str(path), captures)
            self.assertEqual(result["classification"], "regression")
            self.assertTrue(any("missing producer slots" in b.get("reason", "") for b in result["unexpected_blockers"]))
            verdict = self.baseline_verdict()
            verdict["blockers"].append({"case": "f12.race", "reason": "registered replay failed"})
            path.write_text(json.dumps(verdict))
            self.assertEqual(
                mod.classify_outer_failure(["formal-release-gate"], str(path), captures)["classification"],
                "regression",
            )
            result = mod.classify_outer_failure(["formal-release-gate"], str(pathlib.Path(tmp) / "absent.json"), captures)
            self.assertEqual(result["classification"], "regression")

    def test_outer_dry_run_reports_classification_without_network(self):
        mod = self.load()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            verdict = root / "verdict.json"
            verdict.write_text(json.dumps(self.baseline_verdict()))
            summary = root / "summary.md"
            env = {"PATH": "/usr/bin:/bin", "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_TOKEN": ""}
            res = subprocess.run(
                [sys.executable, str(ROOT / ".github/scripts/ci_failure_signal.py"), "--dry-run",
                 "--needs-json", '{"formal-release-gate":{"result":"failure"},"fresh-build":{"result":"success"}}',
                 "--workflow", "Plasma outer checks", "--run-id", "2", "--sha", "a" * 40,
                 "--event", "schedule", "--verdict", str(verdict)],
                env=env, text=True, capture_output=True, check=True,
            )
            self.assertIn("outer classification=known_missing_evidence", res.stdout)
            self.assertIn("classification: `known_missing_evidence`", summary.read_text())
            self.assertIn("docs/ci/formal-gate.md", summary.read_text())
            verdict.write_text(json.dumps({"verificationVerdict": "blocked", "blockers": []}))
            res = subprocess.run(
                [sys.executable, str(ROOT / ".github/scripts/ci_failure_signal.py"), "--dry-run",
                 "--needs-json", '{"formal-release-gate":{"result":"failure"}}',
                 "--workflow", "Plasma outer checks", "--run-id", "2", "--sha", "a" * 40,
                 "--event", "schedule", "--verdict", str(verdict)],
                env=env, text=True, capture_output=True, check=True,
            )
            self.assertIn("outer classification=regression", res.stdout)

class CandidateCiMailSliceTests(unittest.TestCase):
    def text(self, name):
        return (ROOT / ".github/workflows" / name).read_text()

    def load_script(self, name, path):
        import importlib.machinery
        loader = importlib.machinery.SourceFileLoader(name, str(path))
        spec = importlib.util.spec_from_file_location(name, path, loader=loader)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_candidate_dispatch_workflow_is_tiny_and_guarded(self):
        workflow = self.text("candidate-ci.yml")
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("run-name: Candidate CI dispatch ${{ inputs.branch }} ${{ inputs.sha }}", workflow)
        self.assertNotIn("schedule:", workflow)
        self.assertNotIn("  push:", workflow)
        self.assertNotIn("  pull_request:", workflow)
        self.assertIn("actions: write", workflow)
        self.assertIn("contents: read", workflow)
        self.assertNotIn("issues: write", workflow)
        self.assertNotIn("contents: write", workflow)
        self.assertIn("CANDIDATE_BRANCH: ${{ inputs.branch }}", workflow)
        self.assertIn("CANDIDATE_SHA: ${{ inputs.sha }}", workflow)
        self.assertIn("GITHUB_TOKEN: ${{ github.token }}", workflow)
        self.assertIn("run: python3 .github/scripts/candidate_dispatch.py", workflow)
        run_lines = [line.split("run:", 1)[1] for line in workflow.splitlines() if "run:" in line]
        self.assertTrue(run_lines)
        for line in run_lines:
            self.assertNotIn("${{", line, "workflow inputs must not be interpolated into shell")
            self.assertNotIn("inputs.", line)
        self.assertTrue((ROOT / ".github/scripts/candidate_dispatch.py").is_file())
        self.assertTrue((ROOT / "scripts/ci-preflight").is_file())
        self.assertTrue((ROOT / "scripts/ci-dispatch").is_file())
        self.assertTrue(os.access(ROOT / "scripts/ci-preflight", os.X_OK))
        self.assertTrue(os.access(ROOT / "scripts/ci-dispatch", os.X_OK))

    def test_candidate_dispatch_validates_branch_sha_and_branch_head(self):
        mod = self.load_script("candidate_dispatch", ROOT / ".github/scripts/candidate_dispatch.py")
        class FakeApi:
            def __init__(self, head):
                self.head = head
                self.calls = []
            def request(self, method, path, payload=None, expected=(200,)):
                self.calls.append((method, path, payload, expected))
                if method == "GET":
                    return {"object": {"sha": self.head}}
                return None
        sha = "a" * 40
        mod.validate_inputs("swarm/candidate-ci-mail", sha)
        for bad_branch in ("main", "swarm/candidate-", "swarm/candidate-Bad", "swarm/candidate-a/b", "swarm/candidate-a b"):
            with self.assertRaises(mod.DispatchError):
                mod.validate_inputs(bad_branch, sha)
        for bad_sha in ("a" * 39, "A" * 40, "g" * 40, ""):
            with self.assertRaises(mod.DispatchError):
                mod.validate_inputs("swarm/candidate-ci-mail", bad_sha)
        api = FakeApi(sha)
        mod.dispatch_candidate(api, "ogdakke/plasma", "swarm/candidate-ci-mail", sha)
        self.assertEqual([call[0] for call in api.calls], ["GET", "POST"])
        post = api.calls[1]
        self.assertTrue(post[1].endswith("/actions/workflows/ci.yml/dispatches"))
        self.assertEqual(post[2], {"ref": "swarm/candidate-ci-mail", "inputs": {"formal_release_gate": "false"}})
        self.assertEqual(post[3], (204,))
        mismatch = FakeApi("b" * 40)
        with self.assertRaises(mod.DispatchError):
            mod.dispatch_candidate(mismatch, "ogdakke/plasma", "swarm/candidate-ci-mail", sha)
        self.assertEqual([call[0] for call in mismatch.calls], ["GET"])

    def test_preflight_and_dispatch_helpers_validate_help_and_records(self):
        for helper in ("scripts/ci-preflight", "scripts/ci-dispatch"):
            res = subprocess.run(
                [sys.executable, str(ROOT / helper), "--help"],
                cwd=ROOT, text=True, capture_output=True,
            )
            self.assertEqual(res.returncode, 0, helper + ": " + res.stderr)
            self.assertIn("usage:", res.stdout.lower())
        mod = self.load_script("ci_dispatch_tool", ROOT / "scripts/ci-dispatch")
        commit, tree = "c" * 40, "d" * 40
        good = {
            "schemaVersion": 1, "commit": commit, "tree": tree, "status": "green",
            "results": [{"stage": "build", "status": "pass"}],
            "heavy": {"admitted": True},
        }
        self.assertIsNone(mod.validate_record(good, commit, tree))
        red = dict(good, status="red", results=[{"stage": "build", "status": "fail"}])
        self.assertIn("not green", mod.validate_record(red, commit, tree))
        self.assertIn("tree", mod.validate_record(good, commit, "e" * 40))
        self.assertIn("heavy", mod.validate_record(dict(good, heavy={"admitted": False}), commit, tree))
        self.assertIn("no results", mod.validate_record(dict(good, results=[]), commit, tree))
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            records = root / "out" / "candidate-demo" / "preflight" / "records"
            records.mkdir(parents=True)
            (records / f"{commit}.json").write_text(json.dumps(good))
            path, loaded = mod.find_record(root, "swarm/candidate-demo", None, commit, tree, None)
            self.assertEqual(path.name, f"{commit}.json")
            self.assertEqual(loaded["commit"], commit)
            (records / f"{commit}.json").write_text(json.dumps(red))
            with self.assertRaises(mod.DispatchError) as raised:
                mod.find_record(root, "swarm/candidate-demo", None, commit, tree, None)
            self.assertIn("not green", str(raised.exception))
            missing = root / "missing-records"
            isolated = root / "isolated"
            (isolated / "scripts").mkdir(parents=True)
            shutil.copy2(ROOT / "scripts/ci-dispatch", isolated / "scripts/ci-dispatch")
            subprocess.run(["git", "-C", str(isolated), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(isolated), "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(isolated), "config", "user.name", "Test"], check=True)
            (isolated / "file.txt").write_text("x\n")
            subprocess.run(["git", "-C", str(isolated), "add", "."], check=True)
            subprocess.run(["git", "-C", str(isolated), "commit", "-qm", "base"], check=True)
            res = subprocess.run(
                [sys.executable, str(isolated / "scripts/ci-dispatch"),
                 "--branch", "swarm/candidate-demo", "--repo", "ogdakke/plasma",
                 "--record-dir", str(missing)],
                cwd=isolated, text=True, capture_output=True,
            )
            self.assertEqual(res.returncode, 2)
            self.assertIn("no preflight record", res.stderr)
            (isolated / "dirty.txt").write_text("dirty\n")
            res = subprocess.run(
                [sys.executable, str(isolated / "scripts/ci-dispatch"),
                 "--branch", "swarm/candidate-demo", "--repo", "ogdakke/plasma",
                 "--record-dir", str(missing)],
                cwd=isolated, text=True, capture_output=True,
            )
            self.assertEqual(res.returncode, 2)
            self.assertIn("dirty tree", res.stderr)
        preflight = self.load_script("ci_preflight_tool", ROOT / "scripts/ci-preflight")
        self.assertEqual(preflight.derive_lane("swarm/candidate-ci-mail"), "candidate-ci-mail")
        self.assertEqual(preflight.first_error_line(["noise", "2027-01-01T00:00:00Z AssertionError: bad"]),
                         "AssertionError: bad")
        self.assertEqual(preflight.first_error_line(["noise", "##[error]Process completed with exit code 1."]),
                         "##[error]Process completed with exit code 1.")

    def test_same_sha_blocks_only_unfinished_green_or_failed_runs(self):
        mod = self.load_script("ci_dispatch_same_sha", ROOT / "scripts/ci-dispatch")
        sha = "a" * 40
        def run(status, conclusion, url="https://example/r"):
            return {"head_sha": sha, "status": status, "conclusion": conclusion,
                    "html_url": url, "id": "1"}
        for status, conclusion in (("in_progress", None), ("queued", None),
                                   ("completed", "success"), ("completed", "failure"),
                                   ("completed", "timed_out")):
            blocker, reason, notes = mod.same_sha_block_reason([run(status, conclusion)], sha)
            self.assertIsNotNone(blocker, (status, conclusion))
            self.assertTrue(reason, (status, conclusion))
            self.assertEqual(notes, [])
        for conclusion in ("cancelled", "startup_failure"):
            blocker, reason, notes = mod.same_sha_block_reason(
                [run("completed", conclusion, f"https://example/{conclusion}")], sha
            )
            self.assertIsNone(blocker, conclusion)
            self.assertEqual(reason, "")
            self.assertEqual(len(notes), 1)
            self.assertIn(f"conclusion={conclusion}", notes[0])
            self.assertIn("allowing a new dispatch", notes[0])
        blocker, reason, notes = mod.same_sha_block_reason(
            [run("completed", "cancelled"), run("completed", "failure", "https://example/failed")],
            sha,
        )
        self.assertIsNotNone(blocker)
        self.assertIn("failure", reason)

    def test_concurrent_dispatches_match_own_title_when_other_fails(self):
        import contextlib
        import io
        import threading
        import urllib.parse
        mod = self.load_script("ci_dispatch_concurrent", ROOT / "scripts/ci-dispatch")
        repo = "ogdakke/plasma"
        branch_a, branch_b = "swarm/candidate-lane-a", "swarm/candidate-lane-b"
        sha_a, sha_b = "a" * 40, "b" * 40

        class State:
            def __init__(self):
                self.lock = threading.Lock()
                self.next_id = 100
                self.candidate_runs = []
                self.ci_runs = {}
                self.ticks = 0
                self.dispatched = []
                self.text_calls = []
                self.created = {}
            def tick(self):
                self.ticks += 1
            def create_candidate(self, branch, sha):
                self.next_id += 1
                rid = self.next_id
                self.candidate_runs.append({
                    "id": rid, "head_sha": sha, "head_branch": "main",
                    "status": "in_progress", "conclusion": None,
                    "display_title": mod.candidate_run_title(branch, sha),
                    "html_url": f"https://example/candidate/{rid}",
                    "created_at": f"2027-01-01T00:00:{rid % 60:02d}Z",
                })
                self.created[branch] = rid
                return rid
            def update(self):
                self.tick()
                for run in self.candidate_runs:
                    title = run["display_title"]
                    if run["status"] != "completed":
                        if branch_b in title and self.ticks >= 2:
                            run["status"], run["conclusion"] = "completed", "failure"
                        elif branch_a in title and self.ticks >= 3:
                            run["status"], run["conclusion"] = "completed", "success"
                            self.next_id += 1
                            cid = self.next_id
                            self.ci_runs[branch_a] = [{
                                "id": cid, "head_sha": sha_a, "head_branch": branch_a,
                                "status": "in_progress", "conclusion": None,
                                "html_url": f"https://example/ci/{cid}",
                                "created_at": "2027-01-01T00:00:59Z",
                            }]
                if branch_a in self.ci_runs:
                    for run in self.ci_runs[branch_a]:
                        if self.ticks >= 5:
                            run["status"], run["conclusion"] = "completed", "success"

        state = State()

        class FakeApi:
            def __init__(self, name):
                self.repo = repo
                self.name = name
            def runs(self, workflow, query):
                with state.lock:
                    state.update()
                    if workflow == "candidate-ci.yml":
                        return [dict(run) for run in state.candidate_runs]
                    branch = urllib.parse.unquote(query.split("branch=", 1)[1].split("&", 1)[0])
                    return [dict(run) for run in state.ci_runs.get(branch, [])]
            def json(self, method, path, payload=None):
                with state.lock:
                    if method == "POST" and path.endswith("/actions/workflows/candidate-ci.yml/dispatches"):
                        branch = payload["inputs"]["branch"]
                        sha = payload["inputs"]["sha"]
                        state.dispatched.append((self.name, branch, sha))
                        state.create_candidate(branch, sha)
                        return None
                    if method == "GET" and "/jobs" in path:
                        return {"jobs": [{
                            "id": 700 + (1 if self.name == "B" else 0),
                            "name": f"dispatch-job-{self.name}",
                            "conclusion": "failure",
                            "steps": [{"name": "Validate", "conclusion": "failure"}],
                        }]}
                    raise AssertionError(f"unexpected fake API call {method} {path}")
            def text(self, path):
                with state.lock:
                    state.text_calls.append((self.name, path))
                    return "2027-01-01T00:00:00Z AssertionError: lane B failed\n"

        results = {}
        combined_out, combined_err = io.StringIO(), io.StringIO()
        def runner(name, branch, sha):
            api = FakeApi(name)
            results[name] = mod.dispatch(api, branch, sha, timeout=2.0, poll=0.005)
        with contextlib.redirect_stdout(combined_out), contextlib.redirect_stderr(combined_err):
            threads = [
                threading.Thread(target=runner, args=("A", branch_a, sha_a)),
                threading.Thread(target=runner, args=("B", branch_b, sha_b)),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)
        self.assertEqual(results, {"A": 0, "B": 1})
        stdout, stderr = combined_out.getvalue(), combined_err.getvalue()
        self.assertIn("candidate CI green", stdout)
        self.assertIn(f"https://example/candidate/{state.created[branch_b]}", stderr)
        self.assertIn("dispatch-job-B", stderr)
        self.assertNotIn("dispatch-job-A", stderr)
        self.assertNotIn("candidate dispatch workflow failed", stdout)
        self.assertIn(f"https://example/candidate/{state.created[branch_a]}", stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
