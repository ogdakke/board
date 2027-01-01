#!/usr/bin/env python3
"""Unit tests for the Gauge-owned CI cumulative impact planner."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("ci_plan", ROOT / ".github/scripts/ci_plan.py")
ci_plan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci_plan)


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def commit(root, files, message):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    git(root, "add", ".")
    git(root, "-c", "user.name=Gauge", "-c", "user.email=gauge@example.invalid", "commit", "-qm", message)


class CiPlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        git(self.root, "init", "-q")
        commit(self.root, {
            "README.md": "base\n",
            "docs/guide.md": "base\n",
            "src/main.blood": "fn main(){}\n",
            "src/auth/accounts/a.blood": "auth\n",
            "skills/plasma/SKILL.md": "skill\n",
            "package.lock": "lock\n",
            "toolchain/blood.lock": "blood\n",
            "docs/data.json": "{}\n",
            "web/src/app.tsx": "app\n",
        }, "base")
        self.base = ci_plan.run_git(self.root, "rev-parse", "HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def test_explicit_docs_allowlist_is_not_suffix_heuristic(self):
        self.assertTrue(ci_plan.is_provably_docs_only("docs/guide.md"))
        self.assertTrue(ci_plan.is_provably_docs_only("docs/sub/note.md"))
        self.assertTrue(ci_plan.is_provably_docs_only("README.md"))
        self.assertFalse(ci_plan.is_provably_docs_only("docs/data.json"))
        self.assertFalse(ci_plan.is_provably_docs_only("skills/plasma/SKILL.md"))
        self.assertFalse(ci_plan.is_provably_docs_only("web/README.md"))
        self.assertFalse(ci_plan.is_provably_docs_only("package.lock"))

    def test_cumulative_auth_change_is_not_lost_by_later_docs_commit(self):
        commit(self.root, {"src/auth/accounts/a.blood": "auth changed\n"}, "auth change")
        commit(self.root, {"docs/guide.md": "documentation follow-up\n"}, "docs only after auth")
        changed = ci_plan.changed_files(self.root, self.base)
        self.assertIn("src/auth/accounts/a.blood", changed)
        self.assertIn("docs/guide.md", changed)
        classified = ci_plan.classify_paths(changed)
        self.assertIn("auth", classified["flags"])
        plan = ci_plan.build_plan(self.root, ci_plan.run_git(self.root, "rev-parse", "HEAD"), self.base)
        self.assertFalse(plan["docsOnly"])
        self.assertTrue(plan["runBuild"])
        self.assertTrue(plan["riskAuth"])
        self.assertTrue(plan["fullOuterRecommended"])

    def test_docs_only_plan_never_skips_image_and_trigger_filter_is_explicit(self):
        commit(self.root, {"docs/guide.md": "only docs\n"}, "docs only")
        head = ci_plan.run_git(self.root, "rev-parse", "HEAD")
        plan = ci_plan.build_plan(self.root, head, self.base)
        self.assertTrue(plan["docsOnly"])
        # Any run that reaches the fast workflow builds/uploads the exact image.
        # Docs-only commits are filtered out at the workflow trigger instead.
        self.assertTrue(plan["runBuild"])
        self.assertFalse(plan["riskAuth"] or plan["riskMigration"] or plan["riskProtocol"] or plan["riskWeb"] or plan["riskCli"] or plan["riskData"])

    def test_missing_baseline_falls_back_conservatively(self):
        commit(self.root, {"docs/guide.md": "docs\n"}, "docs")
        head = ci_plan.run_git(self.root, "rev-parse", "HEAD")
        plan = ci_plan.build_plan(self.root, head, None)
        self.assertTrue(plan["fallback"])
        self.assertTrue(plan["runBuild"])
        self.assertFalse(plan["docsOnly"])
        for key in ("riskAuth", "riskMigration", "riskProtocol", "riskWeb", "riskCli", "riskData", "highRisk"):
            self.assertTrue(plan[key], key)

    def test_build_inputs_include_skills_pins_toolchain_json_and_web(self):
        h_native = ci_plan.digest_inputs(self.root, ci_plan.native_input_path)
        h_web = ci_plan.digest_inputs(self.root, ci_plan.web_input_path)
        commit(self.root, {"skills/plasma/SKILL.md": "skill changed\n"}, "skills changed")
        self.assertNotEqual(h_native, ci_plan.digest_inputs(self.root, ci_plan.native_input_path))
        commit(self.root, {"package.lock": "lock changed\n"}, "pin changed")
        self.assertNotEqual(h_native, ci_plan.digest_inputs(self.root, ci_plan.native_input_path))
        commit(self.root, {"toolchain/blood.lock": "blood changed\n"}, "toolchain changed")
        self.assertNotEqual(h_native, ci_plan.digest_inputs(self.root, ci_plan.native_input_path))
        commit(self.root, {"docs/data.json": '{"changed": true}\n'}, "json fixture changed")
        current = ci_plan.run_git(self.root, "rev-parse", "HEAD")
        changed = ci_plan.changed_files(self.root, self.base)
        self.assertFalse(all(ci_plan.is_provably_docs_only(p) for p in changed))
        plan = ci_plan.build_plan(self.root, current, self.base)
        self.assertTrue(plan["runBuild"])
        commit(self.root, {"web/src/app.tsx": "app changed\n"}, "web changed")
        self.assertNotEqual(h_web, ci_plan.digest_inputs(self.root, ci_plan.web_input_path))

    def test_risk_categories_map_to_targeted_tests(self):
        table = ci_plan.load_suites(ROOT)
        cases = {
            "src/auth/accounts/accounts.blood": "auth-keyring",
            "src/db/sqlite/tasks.blood": "migration-db",
            "src/events/stream/stream.blood": "events-beacon",
            "src/tasks/tasks.blood": "core-domain",
            "src/messages/messages.blood": "core-domain",
            "src/workspaces/workspaces.blood": "core-domain",
            "src/typing/presence.blood": "live-web",
            "src/interactions/labels.blood": "live-web",
            "src/runtime/server.blood": "core-domain",
            "src/attachments/attachments.blood": "catalog-uploads",
            "web/src/lib/live.ts": "live-web",
            "src/cli/main.blood": "cli-u4",
            "src/mcp/tools/tools.blood": "cli-u4",
        }
        for path, expected in cases.items():
            selected, unmapped = ci_plan.select_suites([path], table)
            self.assertEqual(unmapped, [], path)
            self.assertIn(expected, selected, path)
        # PostgreSQL applies to auth, migration/db, tasks, messages and events.
        for path in ("src/auth/accounts/accounts.blood", "src/db/sqlite/tasks.blood",
                     "src/tasks/tasks.blood", "src/messages/messages.blood", "src/events/stream/stream.blood"):
            selected, _ = ci_plan.select_suites([path], table)
            postgres = [s for s in table["suites"] if s["id"] in selected and s.get("postgres")]
            self.assertTrue(postgres, path)

    def test_every_tracked_src_file_is_mapped(self):
        table = ci_plan.load_suites(ROOT)
        raw = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "src"])
        paths = [line for line in raw.decode().splitlines() if line]
        self.assertTrue(paths)
        selected, unmapped = ci_plan.select_suites(paths, table)
        self.assertEqual(unmapped, [], f"unmapped tracked src files: {unmapped[:20]}")
        dirs = sorted({p.split("/")[1] for p in paths if p.count("/") >= 2})
        self.assertTrue(dirs)
        for directory in dirs:
            selected, unmapped = ci_plan.select_suites([f"src/{directory}/probe.blood"], table)
            self.assertEqual(unmapped, [], directory)
            self.assertTrue(selected, directory)

    def test_unmapped_non_docs_path_turns_on_all_risks_and_all_suites(self):
        commit(self.root, {"mystery/unknown.txt": "not mapped\n"}, "unmapped")
        changed = ci_plan.changed_files(self.root, self.base)
        table = ci_plan.load_suites(ROOT)
        result = ci_plan.classify_paths(changed, table)
        self.assertTrue(result["unmappedFallback"])
        self.assertEqual(result["unmapped"], ["mystery/unknown.txt"])
        self.assertEqual(result["selectedSuites"], sorted(s["id"] for s in table["suites"]))
        self.assertTrue(result["highRisk"])
        for flag in ("auth", "migration", "protocol", "web", "cli", "data_safety"):
            self.assertIn(flag, result["flags"])
        plan = ci_plan.build_plan(self.root, ci_plan.run_git(self.root, "rev-parse", "HEAD"), self.base, table=table)
        for key in ("riskAuth", "riskMigration", "riskProtocol", "riskWeb", "riskCli", "riskData", "riskAny", "highRisk"):
            self.assertTrue(plan[key], key)
        self.assertEqual(plan["selectedSuites"], sorted(s["id"] for s in table["suites"]))

    def test_active_fixtures_follow_selected_suites_and_lane_backends(self):
        table = ci_plan.load_suites(ROOT)
        selected, _ = ci_plan.select_suites(["src/tasks/tasks.blood"], table)
        self.assertIn("core-domain", selected)
        self.assertEqual(sorted(f["id"] for f in ci_plan.active_fixtures(ROOT, selected, table)),
                         ["intake", "queue"])
        auth_selected, _ = ci_plan.select_suites(["src/auth/accounts/accounts.blood"], table)
        self.assertNotIn("core-domain", auth_selected)
        self.assertEqual(sorted(f["id"] for f in ci_plan.active_fixtures(ROOT, auth_selected, table)),
                         ["keyring_http", "keyring_mcp"])
        core = next(s for s in table["suites"] if s["id"] == "core-domain")
        for backend in ("sqlite", "postgres"):
            commands = core[backend]
            for script, expected in (("tests/queue/run.sh", backend),
                                     ("tests/intake/run.sh", backend)):
                row = next(c for c in commands if isinstance(c, dict) and c["argv"][1] == script)
                self.assertEqual(row["env"]["LANE_BACKEND"], expected)
                self.assertIn("{fixture_%s_bin}" % ("queue" if "queue" in script else "intake"),
                              row["env"]["LANE_BIN"])
        fixture_defs = {f["id"]: f for f in table["fixtures"]}
        self.assertEqual(fixture_defs["queue"]["env"]["LANE_BUILD_ONLY"], "1")
        self.assertEqual(fixture_defs["intake"]["env"]["INTAKE_SKIP_TESTS"], "1")
        for kind in ("http", "mcp"):
            fixture = fixture_defs[f"keyring_{kind}"]
            self.assertEqual(fixture["suite"], "auth-keyring")
            self.assertEqual(fixture["env"]["KEYRING_BUILD_ONLY"], "1")
            self.assertEqual(fixture["outputs"]["binary"].split("/")[-1],
                             "a5" if kind == "http" else "m2-native")
        auth = next(s for s in table["suites"] if s["id"] == "auth-keyring")
        for backend in ("sqlite", "postgres"):
            for kind in ("http", "mcp"):
                row = next(c for c in auth[backend]
                           if isinstance(c, dict)
                           and c["argv"][:3] == ["sh", "tests/keyring/run_profiles.sh", kind])
                self.assertIn("{fixture_keyring_%s_bin}" % kind, row["env"]["KEYRING_BIN"])
                self.assertIn("{fixture_keyring_%s_sha256}" % kind, row["env"]["KEYRING_BIN_SHA256"])
                self.assertNotIn("requires", row)

    def test_risk_shards_cover_all_suites_and_backends(self):
        table = ci_plan.load_suites(ROOT)
        all_ids = sorted(s["id"] for s in table["suites"])
        jobs = ci_plan.active_risk_jobs(all_ids, table)
        self.assertEqual(jobs, [
            "core-domain:postgres", "core-domain:sqlite",
            "live-web:postgres", "live-web:sqlite",
        ])
        self.assertEqual(ci_plan.active_risk_jobs(["core-domain"], table),
                         ["core-domain:postgres", "core-domain:sqlite"])
        self.assertEqual(ci_plan.active_risk_jobs(["live-web"], table),
                         ["live-web:postgres", "live-web:sqlite"])
        self.assertEqual(ci_plan.active_risk_jobs(["auth-keyring"], table),
                         ["live-web:postgres", "live-web:sqlite"])
        self.assertEqual(ci_plan.active_risk_jobs(["ci-workflow"], table), ["live-web:sqlite"])
        live = next(s for s in table["suites"] if s["id"] == "live-web")
        self.assertTrue(live["postgres"])
        self.assertNotIn("if_file", live["postgres"][0])
        # A suite without a valid shard cannot silently disappear from the plan.
        bad = {"suites": [{"id": "demo", "sqlite": [["python", "-V"]]}]}
        with self.assertRaises(ValueError):
            ci_plan.active_risk_jobs(["demo"], bad)
        plan = ci_plan.build_plan(self.root, ci_plan.run_git(self.root, "rev-parse", "HEAD"), None, table=table)
        self.assertEqual(plan["riskJobs"], jobs)

    def test_trusted_baseline_must_be_successful_main_ancestor(self):
        commit(self.root, {"src/main.blood": "fn main(){1}\n"}, "candidate")
        calls = []
        def fetch(url):
            calls.append(url)
            return {"workflow_runs": [
                {"head_sha": "f" * 40, "conclusion": "success", "head_branch": "main"},
                {"head_sha": self.base, "conclusion": "success", "head_branch": "main"},
            ]}
        found = ci_plan.find_trusted_baseline("ogdakke/plasma", "token", "https://api.github.com",
                                               ci_plan.run_git(self.root, "rev-parse", "HEAD"), self.root, fetch=fetch)
        self.assertEqual(found, self.base)
        self.assertIn("/actions/workflows/ci.yml/runs", calls[0])
        self.assertIn("branch=main", calls[0])
        self.assertIn("status=success", calls[0])



class SchemaGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        for rel, version in (("src/db/migrate/migrate.blood", 10), ("src/db/migrate/postgres/runner.blood", 10)):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(f"Migration {{ version: {v}, checksum: \"x\" }}" for v in range(1, version + 1)))

    def tearDown(self):
        self.tmp.cleanup()

    def run_gate(self):
        spec = importlib.util.spec_from_file_location("schema_gate", ROOT / ".github/scripts/schema_gate.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        summary = self.root / "summary.md"
        import os
        old = os.environ.get("GITHUB_STEP_SUMMARY")
        os.environ["GITHUB_STEP_SUMMARY"] = str(summary)
        stdout, stderr = io.StringIO(), io.StringIO()
        try:
            try:
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    rc = mod.main(["--root", str(self.root)])
            except SystemExit as error:
                rc = error.code if isinstance(error.code, int) else 1
        finally:
            if old is None:
                os.environ.pop("GITHUB_STEP_SUMMARY", None)
            else:
                os.environ["GITHUB_STEP_SUMMARY"] = old
        # These are expected unit-test controls, not CI's schema gate decision.
        # Label every captured line so a refusal from a negative fixture cannot
        # be mistaken in a passing run's log for a real refusal.
        for line in (stdout.getvalue() + stderr.getvalue()).splitlines():
            print(f"schema-gate unit-test expected control: {line}")
        return rc, summary.read_text()

    def test_schema_10_matches_approved_production_baseline(self):
        rc, summary = self.run_gate()
        self.assertEqual(rc, 0)
        self.assertIn("target schema version: `10`", summary)

    def test_schema_change_without_repository_marker_fails_closed(self):
        for rel in ("src/db/migrate/migrate.blood", "src/db/migrate/postgres/runner.blood"):
            path = self.root / rel
            path.write_text(path.read_text() + "\nMigration { version: 11, checksum: \"x\" }")
        rc, summary = self.run_gate()
        self.assertEqual(rc, 1)
        self.assertIn("target schema version: `11`", summary)
        self.assertIn("approved: `False`", summary)

    def test_schema_change_with_exact_repository_marker_passes(self):
        for rel in ("src/db/migrate/migrate.blood", "src/db/migrate/postgres/runner.blood"):
            path = self.root / rel
            path.write_text(path.read_text() + "\nMigration { version: 11, checksum: \"x\" }")
        marker = self.root / "deploy/schema-approval.json"
        marker.parent.mkdir(parents=True)
        marker.write_text(json.dumps({"targetSchemaVersion": 11, "approvedBy": "sol", "reason": "reviewed migration"}))
        rc, summary = self.run_gate()
        self.assertEqual(rc, 0)
        self.assertIn("approved: `True`", summary)
        marker.write_text(json.dumps({"targetSchemaVersion": 12, "approvedBy": "sol", "reason": "wrong target"}))
        rc, _ = self.run_gate()
        self.assertEqual(rc, 1)

    def test_sqlite_postgres_target_disagreement_fails(self):
        path = self.root / "src/db/migrate/postgres/runner.blood"
        path.write_text(path.read_text() + "\nMigration { version: 11, checksum: \"x\" }")
        rc, summary = self.run_gate()
        self.assertEqual(rc, 1)
        self.assertIn("refused", summary)

if __name__ == "__main__":
    unittest.main(verbosity=2)
