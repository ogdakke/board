#!/usr/bin/env python3
"""Unit tests for the Gauge-owned CI cumulative impact planner."""
from __future__ import annotations

import importlib.util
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
        risks = ci_plan.classify_paths(changed)
        self.assertTrue(risks["auth"])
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
        commit(self.root, {
            "src/db/sqlite/tasks.blood": "db\n",
            "src/events/stream/stream.blood": "events\n",
            "web/src/lib/live.ts": "web\n",
            "src/cli/main.blood": "cli\n",
            "src/attachments/http.blood": "attach\n",
            "docs/guide.md": "doc\n",
        }, "all risk paths")
        changed = ci_plan.changed_files(self.root, self.base)
        risks = ci_plan.classify_paths(changed)
        self.assertTrue(risks["migration"] and risks["data_safety"])
        self.assertTrue(risks["protocol"])
        self.assertTrue(risks["web"])
        self.assertTrue(risks["cli"])
        self.assertFalse(risks["auth"])
        self.assertIn("src/db/sqlite/tasks.blood", risks["high_risk"])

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
        try:
            try:
                rc = mod.main(["--root", str(self.root)])
            except SystemExit as error:
                rc = error.code if isinstance(error.code, int) else 1
        finally:
            if old is None:
                os.environ.pop("GITHUB_STEP_SUMMARY", None)
            else:
                os.environ["GITHUB_STEP_SUMMARY"] = old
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
