#!/usr/bin/env python3
"""Local failure-case tests for exact-SHA reuse and failure summaries."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / ".github/scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ci_reuse = load("ci_reuse")
ci_fast_result = load("ci_fast_result")

SHA = "a" * 40
BASE = "b" * 40
REPO = "ogdakke/plasma"
RID = 12345
CURRENT = 99999


def zip_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buf.getvalue()


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


class FakeApi:
    def __init__(self, decision):
        self.decision = decision
        self.calls = []

    def _check(self, name):
        self.calls.append(name)
        if name in self.decision.get("fail", set()):
            raise RuntimeError(f"injected {name} failure")

    def get_workflow(self, path):
        self._check("get_workflow")
        return copy.deepcopy(self.decision["workflow"])

    def list_workflow_runs(self, path):
        self._check("list_workflow_runs")
        return copy.deepcopy(self.decision["runs"])

    def get_run(self, rid):
        self._check("get_run")
        return copy.deepcopy(self.decision["run_details"][rid])

    def list_run_jobs(self, rid):
        self._check("list_run_jobs")
        return copy.deepcopy(self.decision["jobs"][rid])

    def list_run_artifacts(self, rid):
        self._check("list_run_artifacts")
        return copy.deepcopy(self.decision["artifacts"][rid])

    def download_artifact(self, aid):
        self._check("download_artifact")
        return self.decision["downloads"][aid]


def make_scenario(tmp: pathlib.Path, fixtures: list[str] | None = None,
                  demo_sqlite=None, demo_postgres=None):
    fixtures = fixtures or []
    table = {
        "schemaVersion": 1,
        "suites": [{
            "id": "demo",
            "shard": "live-web",
            "sqlite": demo_sqlite if demo_sqlite is not None else [
                [sys.executable, "-c", "print('ok')"]
            ],
            "postgres": demo_postgres if demo_postgres is not None else [
                [sys.executable, "-c", "print('ok')"]
            ],
        }],
    }
    table_dir = tmp / ".github/ci"
    table_dir.mkdir(parents=True, exist_ok=True)
    table_path = table_dir / "suites.json"
    table_path.write_text(json.dumps(table, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    table_sha = sha(table_path.read_bytes())

    main_plan = {
        "schemaVersion": 1,
        "candidate": SHA,
        "baseline": BASE,
        "fallback": False,
        "fallbackReason": None,
        "docsOnly": False,
        "runBuild": True,
        "changedCount": 1,
        "changedFiles": ["src/demo.blood"],
        "selectedSuites": ["demo"],
        "riskJobs": ["live-web:sqlite", "live-web:postgres"],
        "unmapped": [],
        "unmappedFallback": False,
        "flags": ["auth"],
        "riskAuth": True,
        "riskMigration": False,
        "riskProtocol": False,
        "riskWeb": False,
        "riskCli": False,
        "riskData": False,
        "riskAny": True,
        "highRisk": False,
        "fullOuterRecommended": False,
        "hasPostgresSuites": True,
        "fixtures": list(fixtures),
        "hasFixtures": bool(fixtures),
        "nativeInputHash": "c" * 64,
        "webInputHash": "d" * 64,
        "rules": "test-rules",
    }
    candidate_plan = copy.deepcopy(main_plan)
    plan_raw = json.dumps(candidate_plan, indent=2, sort_keys=True).encode()
    plan_sha = sha(plan_raw)

    def evidence(backend: str) -> dict:
        suites = {}
        for sid in (list(candidate_plan["selectedSuites"]) if backend in ("sqlite", "postgres") else []):
            suites[sid] = {
                "status": "pass",
                "commands": [{"index": 1, "status": "pass", "exitCode": 0}],
            }
        return {
            "schemaVersion": 1,
            "candidate": SHA,
            "runId": RID,
            "runAttempt": 1,
            "shard": "live-web",
            "backend": backend,
            "planSha256": plan_sha,
            "tableSha256": table_sha,
            "selectedSuites": ["demo"],
            "suites": suites,
            "result": "pass",
            "ran": 1,
            "skipped": 0,
            "failed": 0,
            "failure": None,
        }

    metrics = {
        "schemaVersion": 1,
        "runId": RID,
        "runAttempt": 1,
        "sha": SHA,
        "result": "pass",
        "errors": [],
        "binarySha256": "e" * 64,
        "dispatchInputs": {"formal_release_gate": False},
        "selectedSuites": ["demo"],
        "riskJobs": ["live-web:sqlite", "live-web:postgres"],
        "fixtures": list(fixtures),
        "nativeInputHash": "c" * 64,
        "webInputHash": "d" * 64,
        "jobResults": {
            "plan": "success",
            "native-root-build": "success",
            "native-unit-tests": "success",
            "fast-smoke": "success",
            "fast-result": "success",
            "fast-risk-live-web-sqlite": "success",
            "fast-risk-live-web-postgres": "success",
            **{f"fixture-{fid}": "success" for fid in fixtures},
        },
    }
    jobs = [
        {"id": 1, "name": "plan", "status": "completed", "conclusion": "success", "run_attempt": 1},
        {"id": 2, "name": "native-root-build", "status": "completed", "conclusion": "success", "run_attempt": 1},
        {"id": 3, "name": "native-unit-tests", "status": "completed", "conclusion": "success", "run_attempt": 1},
        {"id": 4, "name": "fast-smoke", "status": "completed", "conclusion": "success", "run_attempt": 1},
        {"id": 5, "name": "fast-result", "status": "completed", "conclusion": "success", "run_attempt": 1},
        {"id": 6, "name": "fast-risk-live-web-sqlite / run", "status": "completed", "conclusion": "success", "run_attempt": 1},
        {"id": 7, "name": "fast-risk-live-web-postgres / run", "status": "completed", "conclusion": "success", "run_attempt": 1},
        *[
            {"id": 20 + i, "name": f"fixture-{fid}", "status": "completed", "conclusion": "success", "run_attempt": 1}
            for i, fid in enumerate(fixtures)
        ],
    ]
    downloads = {
        101: zip_bytes({"ci-plan.json": plan_raw}),
        102: zip_bytes({"ci-fast-metrics.json": json.dumps(metrics).encode()}),
        103: zip_bytes({"ci-suite-evidence.json": json.dumps(evidence("sqlite")).encode()}),
        104: zip_bytes({"ci-suite-evidence.json": json.dumps(evidence("postgres")).encode()}),
    }
    artifacts = [
        {"id": 101, "name": f"plasma-ci-plan-{RID}-1", "size_in_bytes": len(downloads[101]),
         "expired": False, "workflow_run": {"id": RID}},
        {"id": 102, "name": f"plasma-ci-fast-metrics-{RID}-1", "size_in_bytes": len(downloads[102]),
         "expired": False, "workflow_run": {"id": RID}},
        {"id": 103, "name": f"plasma-suite-evidence-{RID}-1-live-web-sqlite", "size_in_bytes": len(downloads[103]),
         "expired": False, "workflow_run": {"id": RID}},
        {"id": 104, "name": f"plasma-suite-evidence-{RID}-1-live-web-postgres", "size_in_bytes": len(downloads[104]),
         "expired": False, "workflow_run": {"id": RID}},
    ]
    for i, fid in enumerate(fixtures):
        manifest = {
            "schemaVersion": 1,
            "candidate": SHA,
            "fixture": fid,
            "fixtures": {fid: {"binary": "x", "helper": "y"}},
        }
        aid = 201 + i
        downloads[aid] = zip_bytes({"manifest.json": json.dumps(manifest).encode()})
        artifacts.append({
            "id": aid, "name": f"plasma-fixture-manifest-{fid}-{RID}-1",
            "size_in_bytes": len(downloads[aid]), "expired": False,
            "workflow_run": {"id": RID},
        })
    run_detail = {
        "id": RID,
        "head_sha": SHA,
        "status": "completed",
        "conclusion": "success",
        "run_attempt": 1,
        "path": ".github/workflows/ci.yml",
        "workflow_id": 77,
        "event": "workflow_dispatch",
        "repository": {"full_name": REPO},
        "head_repository": {"full_name": REPO},
        "created_at": "2027-01-01T10:00:00Z",
        "html_url": f"https://github.com/{REPO}/actions/runs/{RID}",
    }
    decision = {
        "workflow": {"id": 77, "path": ".github/workflows/ci.yml"},
        "runs": [copy.deepcopy(run_detail)],
        "run_details": {RID: run_detail},
        "jobs": {RID: jobs},
        "artifacts": {RID: artifacts},
        "downloads": downloads,
        "fail": set(),
    }
    return main_plan, decision


def verify(main_plan, decision, tmp, event="push", ref="refs/heads/main",
           main_inputs=None):
    return ci_reuse.verify_reuse(
        main_plan, tmp, REPO, CURRENT, api=FakeApi(decision),
        event=event, ref=ref, main_inputs=main_inputs,
    )


class ReuseVerifierTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self.tmp_obj.name)

    def tearDown(self):
        self.tmp_obj.cleanup()

    def test_exact_candidate_evidence_reuses_successfully(self):
        plan, decision = make_scenario(self.tmp)
        result = verify(plan, decision, self.tmp)
        self.assertTrue(result["reuse"], result)
        self.assertEqual(result["candidateRunId"], RID)
        self.assertEqual(result["candidateRunAttempt"], 1)
        self.assertEqual(result["selectedSuites"], ["demo"])
        self.assertEqual(result["riskJobs"], ["live-web:sqlite", "live-web:postgres"])
        self.assertEqual(result["candidateBinarySha256"], "e" * 64)

    def test_json_null_dispatch_inputs_are_treated_as_empty(self):
        self.assertEqual(ci_reuse._normalize_inputs("null"), {"formal_release_gate": False})
        self.assertEqual(ci_reuse._normalize_inputs(None), {"formal_release_gate": False})
        plan, decision = make_scenario(self.tmp)
        self.assertTrue(verify(plan, decision, self.tmp, main_inputs="null")["reuse"])
        # A candidate metrics artifact that recorded null is also normalized as {}.
        raw = zipfile.ZipFile(io.BytesIO(decision["downloads"][102])).read("ci-fast-metrics.json")
        metrics = json.loads(raw)
        metrics["dispatchInputs"] = None
        decision["downloads"][102] = zip_bytes({"ci-fast-metrics.json": json.dumps(metrics).encode()})
        self.assertTrue(verify(plan, decision, self.tmp, main_inputs="null")["reuse"])

    def test_changed_suites_json_hash_declines_same_sha(self):
        plan, decision = make_scenario(self.tmp)
        self.assertTrue(verify(plan, decision, self.tmp)["reuse"])
        table = self.tmp / ".github/ci/suites.json"
        table.write_text(table.read_text() + "\n", encoding="utf-8")
        result = verify(plan, decision, self.tmp)
        self.assertFalse(result["reuse"])
        self.assertIn("table digest mismatch", result["reason"])

    def test_candidate_dispatch_inputs_must_match_main(self):
        plan, decision = make_scenario(self.tmp)
        raw = zipfile.ZipFile(io.BytesIO(decision["downloads"][102])).read("ci-fast-metrics.json")
        metrics = json.loads(raw)
        metrics["dispatchInputs"] = {"formal_release_gate": True}
        decision["downloads"][102] = zip_bytes({"ci-fast-metrics.json": json.dumps(metrics).encode()})
        result = verify(plan, decision, self.tmp)
        self.assertFalse(result["reuse"])
        self.assertIn("dispatch inputs differ", result["reason"])

        plan, decision = make_scenario(self.tmp)
        raw = zipfile.ZipFile(io.BytesIO(decision["downloads"][102])).read("ci-fast-metrics.json")
        metrics = json.loads(raw)
        del metrics["dispatchInputs"]
        decision["downloads"][102] = zip_bytes({"ci-fast-metrics.json": json.dumps(metrics).encode()})
        result = verify(plan, decision, self.tmp)
        self.assertFalse(result["reuse"])
        self.assertIn("dispatch inputs missing", result["reason"])

        plan, decision = make_scenario(self.tmp)
        self.assertFalse(verify(plan, decision, self.tmp, main_inputs={"formal_release_gate": True})["reuse"])

    def test_fixture_manifest_is_required_and_bound_to_candidate(self):
        plan, decision = make_scenario(self.tmp, fixtures=["queue"])
        result = verify(plan, decision, self.tmp)
        self.assertTrue(result["reuse"], result)
        # Corrupt manifest candidate in both serialized zip and reload.
        bad = {
            "schemaVersion": 1, "candidate": "f" * 40, "fixture": "queue",
            "fixtures": {"queue": {"binary": "x", "helper": "y"}},
        }
        decision["downloads"][201] = zip_bytes({"manifest.json": json.dumps(bad).encode()})
        result = verify(plan, decision, self.tmp)
        self.assertFalse(result["reuse"])
        self.assertIn("manifest candidate mismatch", result["reason"])
        del decision["artifacts"][RID][-1]
        result = verify(plan, decision, self.tmp)
        self.assertFalse(result["reuse"])
        self.assertIn("missing or ambiguous", result["reason"])

    def test_plan_eligibility_failures_decline(self):
        cases = [
            ("fallback", True), ("docsOnly", True), ("runBuild", False),
            ("baseline", None), ("candidate", "not-a-sha"),
        ]
        for key, value in cases:
            with self.subTest(key=key):
                plan, decision = make_scenario(self.tmp)
                plan[key] = value
                result = verify(plan, decision, self.tmp)
                self.assertFalse(result["reuse"], result)

    def test_non_main_plan_is_never_reused(self):
        plan, decision = make_scenario(self.tmp)
        self.assertFalse(verify(plan, decision, self.tmp, event="workflow_dispatch")["reuse"])
        self.assertFalse(verify(plan, decision, self.tmp, ref="refs/heads/swarm/candidate-x")["reuse"])
        self.assertFalse(ci_reuse.verify_reuse(
            plan, self.tmp, REPO, RID, api=FakeApi(decision),
            event="push", ref="refs/heads/main",
        )["reuse"])

    def test_candidate_run_identity_failures_decline(self):
        mutations = {
            "repo": lambda d: d["run_details"][RID]["repository"].update(full_name="other/repo"),
            "head_repo": lambda d: d["run_details"][RID]["head_repository"].update(full_name="other/repo"),
            "workflow_id": lambda d: d["run_details"][RID].update(workflow_id=78),
            "path": lambda d: d["run_details"][RID].update(path=".github/workflows/other.yml"),
            "event": lambda d: d["run_details"][RID].update(event="pull_request"),
            "conclusion": lambda d: d["run_details"][RID].update(conclusion="failure"),
            "status": lambda d: d["run_details"][RID].update(status="in_progress"),
            "attempt": lambda d: d["run_details"][RID].update(run_attempt=2),
            "sha": lambda d: d["run_details"][RID].update(head_sha="f" * 40),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                plan, decision = make_scenario(self.tmp)
                mutate(decision)
                # Keep the summary list in sync where the filter sees it.
                decision["runs"] = [copy.deepcopy(decision["run_details"][RID])]
                result = verify(plan, decision, self.tmp)
                self.assertFalse(result["reuse"], (name, result))

    def test_run_attempt_not_one_is_rejected_even_with_green_evidence(self):
        plan, decision = make_scenario(self.tmp)
        decision["run_details"][RID]["run_attempt"] = 2
        decision["runs"][0]["run_attempt"] = 2
        result = verify(plan, decision, self.tmp)
        self.assertFalse(result["reuse"])
        self.assertIn("attempt", result["reason"].lower())

    def test_same_current_run_id_is_not_reused(self):
        plan, decision = make_scenario(self.tmp)
        result = ci_reuse.verify_reuse(plan, self.tmp, REPO, RID, api=FakeApi(decision))
        self.assertFalse(result["reuse"])

    def test_plan_mismatch_fields_decline(self):
        for key, value in (
            ("baseline", "c" * 40), ("selectedSuites", ["other"]),
            ("riskJobs", ["live-web:sqlite"]), ("fixtures", ["queue"]),
            ("nativeInputHash", "e" * 64), ("schemaVersion", 2), ("rules", "other"),
        ):
            with self.subTest(key=key):
                plan, decision = make_scenario(self.tmp)
                # Store a mismatching candidate plan without updating evidence planSha.
                cp = copy.deepcopy(plan)
                cp[key] = value
                decision["downloads"][101] = zip_bytes({
                    "ci-plan.json": json.dumps(cp, sort_keys=True).encode()
                })
                result = verify(plan, decision, self.tmp)
                self.assertFalse(result["reuse"], result)

    def test_metrics_mismatch_fields_decline(self):
        for key, value in (
            ("result", "blocked"), ("errors", ["bad"]), ("runId", RID + 1),
            ("runAttempt", 2), ("sha", "f" * 40), ("selectedSuites", ["other"]),
            ("riskJobs", ["live-web:sqlite"]), ("nativeInputHash", "e" * 64),
            ("binarySha256", "not-a-sha256"), ("dispatchInputs", {"formal_release_gate": True}),
        ):
            with self.subTest(key=key):
                plan, decision = make_scenario(self.tmp)
                # Extract metrics from zip.
                raw = zipfile.ZipFile(io.BytesIO(decision["downloads"][102])).read("ci-fast-metrics.json")
                metrics = json.loads(raw)
                metrics[key] = value
                decision["downloads"][102] = zip_bytes({
                    "ci-fast-metrics.json": json.dumps(metrics).encode()
                })
                result = verify(plan, decision, self.tmp)
                self.assertFalse(result["reuse"], (key, result))

    def test_job_failures_and_missing_jobs_decline(self):
        for target in ("fast-risk-live-web-sqlite / run", "fast-result", "plan"):
            with self.subTest(target=target):
                plan, decision = make_scenario(self.tmp)
                for job in decision["jobs"][RID]:
                    if job["name"] == target:
                        job["conclusion"] = "failure"
                result = verify(plan, decision, self.tmp)
                self.assertFalse(result["reuse"], result)
        plan, decision = make_scenario(self.tmp)
        del decision["jobs"][RID][5]
        result = verify(plan, decision, self.tmp)
        self.assertFalse(result["reuse"])
        self.assertIn("missing expected jobs", result["reason"])

    def test_evidence_missing_expired_or_wrong_attempt_declines(self):
        plan, decision = make_scenario(self.tmp)
        decision["artifacts"][RID][2]["expired"] = True
        result = verify(plan, decision, self.tmp)
        self.assertFalse(result["reuse"])
        self.assertIn("expired", result["reason"])

        plan, decision = make_scenario(self.tmp)
        del decision["artifacts"][RID][2]
        result = verify(plan, decision, self.tmp)
        self.assertFalse(result["reuse"])
        self.assertIn("missing or ambiguous", result["reason"])

        plan, decision = make_scenario(self.tmp)
        raw = zipfile.ZipFile(io.BytesIO(decision["downloads"][103])).read("ci-suite-evidence.json")
        ev = json.loads(raw)
        ev["runAttempt"] = 2
        decision["downloads"][103] = zip_bytes({"ci-suite-evidence.json": json.dumps(ev).encode()})
        result = verify(plan, decision, self.tmp)
        self.assertFalse(result["reuse"])
        self.assertIn("attempt", result["reason"].lower())

    def test_evidence_identity_and_suite_coverage_failures_decline(self):
        def mutate(mutator):
            plan, decision = make_scenario(self.tmp)
            raw = zipfile.ZipFile(io.BytesIO(decision["downloads"][103])).read("ci-suite-evidence.json")
            ev = json.loads(raw)
            mutator(ev)
            decision["downloads"][103] = zip_bytes({"ci-suite-evidence.json": json.dumps(ev).encode()})
            return verify(plan, decision, self.tmp)

        cases = {
            "wrong candidate": lambda e: e.update(candidate="f" * 40),
            "wrong runId": lambda e: e.update(runId=RID + 1),
            "wrong planSha": lambda e: e.update(planSha256="f" * 64),
            "wrong tableSha": lambda e: e.update(tableSha256="f" * 64),
            "wrong shard": lambda e: e.update(shard="other"),
            "wrong backend": lambda e: e.update(backend="postgres"),
            "selected mismatch": lambda e: e.update(selectedSuites=[]),
            "result fail": lambda e: e.update(result="fail"),
            "failed count": lambda e: e.update(failed=1),
            "failure record": lambda e: e.update(failure={"suite": "demo"}),
            "missing suite": lambda e: e["suites"].clear(),
            "skipped command": lambda e: e["suites"]["demo"]["commands"][0].update(status="skip"),
            "failed command": lambda e: e["suites"]["demo"]["commands"][0].update(status="fail"),
            "suite status": lambda e: e["suites"]["demo"].update(status="skip"),
            "skipped count": lambda e: e.update(skipped=1),
            "extra suite": lambda e: e["suites"].update(other={"status": "pass", "commands": [{"index": 1, "status": "pass"}]}),
        }
        for name, mutator in cases.items():
            with self.subTest(name=name):
                result = mutate(mutator)
                self.assertFalse(result["reuse"], (name, result))

    def test_evidence_dedupe_only_to_earlier_pass_in_same_job(self):
        plan, decision = make_scenario(
            self.tmp,
            demo_sqlite=[[sys.executable, "-c", "print('same')"], [sys.executable, "-c", "print('same')"]],
        )
        raw = zipfile.ZipFile(io.BytesIO(decision["downloads"][103])).read("ci-suite-evidence.json")
        ev = json.loads(raw)
        ev["suites"]["demo"]["commands"].append({"index": 2, "status": "pass", "exitCode": 0})
        ev["suites"]["demo"]["commands"][1] = {
            "index": 2, "status": "dedupe",
            "dedupedTo": {"suite": "demo", "index": 1},
        }
        ev["skipped"] = 1
        decision["downloads"][103] = zip_bytes({"ci-suite-evidence.json": json.dumps(ev).encode()})
        result = verify(plan, decision, self.tmp)
        self.assertTrue(result["reuse"], result)

        for target in ({"suite": "missing", "index": 1}, {"suite": "demo", "index": 2}):
            with self.subTest(target=target):
                bad = copy.deepcopy(ev)
                bad["suites"]["demo"]["commands"][1]["dedupedTo"] = target
                decision["downloads"][103] = zip_bytes({
                    "ci-suite-evidence.json": json.dumps(bad).encode()
                })
                result = verify(plan, decision, self.tmp)
                self.assertFalse(result["reuse"], result)

    def test_api_and_artifact_failures_decline_without_raising(self):
        for failure in ("get_workflow", "list_workflow_runs", "get_run",
                        "list_run_artifacts", "list_run_jobs", "download_artifact"):
            with self.subTest(failure=failure):
                plan, decision = make_scenario(self.tmp)
                decision["fail"].add(failure)
                result = verify(plan, decision, self.tmp)
                self.assertFalse(result["reuse"], result)
        plan, decision = make_scenario(self.tmp)
        decision["downloads"][101] = b"not a zip"
        result = verify(plan, decision, self.tmp)
        self.assertFalse(result["reuse"])
        plan, decision = make_scenario(self.tmp)
        decision["downloads"][101] = zip_bytes({"../ci-plan.json": b"{}"})
        result = verify(plan, decision, self.tmp)
        self.assertFalse(result["reuse"])


class ReuseResultValidationTests(unittest.TestCase):
    def base_needs(self, reuse=False):
        return {
            "plan": {"result": "success"},
            "native-root-build": {"result": "success"},
            "fresh-browser-build": {"result": "success"},
            "fresh-oci-build": {"result": "success"},
            "native-unit-tests": {"result": "skipped" if reuse else "success"},
            "fast-smoke": {"result": "success"},
            "fixture-queue": {"result": "skipped"},
            "fixture-intake": {"result": "skipped"},
            "fixture-keyring_http": {"result": "skipped"},
            "fixture-keyring_mcp": {"result": "skipped"},
            "fast-risk-live-web-sqlite": {"result": "skipped"},
            "fast-risk-live-web-postgres": {"result": "skipped"},
            "fast-risk-core-domain-sqlite": {"result": "skipped"},
            "fast-risk-core-domain-postgres": {"result": "skipped"},
        }

    def test_reuse_validation_requires_main_artifacts_and_skipped_duplicates(self):
        mod = ci_fast_result
        needs = self.base_needs(reuse=True)
        jobs = ["live-web:sqlite"]
        self.assertEqual(mod.validate(needs, True, False, True, True, True, [], jobs, reuse=True), [])
        needs["fast-smoke"] = {"result": "skipped"}
        errors = mod.validate(needs, True, False, True, True, True, [], jobs, reuse=True)
        self.assertTrue(any("reuse expected fast-smoke=success" in e for e in errors), errors)
        needs = self.base_needs(reuse=True)
        needs["fast-smoke"] = {"result": "failure"}
        errors = mod.validate(needs, True, False, True, True, True, [], jobs, reuse=True)
        self.assertTrue(any("reuse expected fast-smoke=success" in e for e in errors), errors)
        needs = self.base_needs(reuse=True)
        needs["native-root-build"] = {"result": "failure"}
        errors = mod.validate(needs, True, False, True, True, True, [], jobs, reuse=True)
        self.assertTrue(any("reuse expected native-root-build=success" in e for e in errors), errors)
        needs = self.base_needs(reuse=True)
        needs["fast-risk-live-web-sqlite"] = {"result": "success"}
        errors = mod.validate(needs, True, False, True, True, True, [], jobs, reuse=True)
        self.assertTrue(any("reuse expected fast-risk-live-web-sqlite=skipped" in e for e in errors), errors)
        self.assertTrue(mod.validate(self.base_needs(reuse=True), True, False, False, True, True, [], jobs, reuse=True))

    def test_reuse_decision_binding_and_attempt_one(self):
        mod = ci_fast_result
        decision = {
            "reuse": True,
            "candidate": SHA,
            "baseline": BASE,
            "candidateRunId": RID,
            "candidateRunAttempt": 1,
            "selectedSuites": ["demo"],
            "riskJobs": ["live-web:sqlite"],
            "fixtures": [],
            "planSha256": "1" * 64,
            "metricsSha256": "2" * 64,
            "candidateBinarySha256": "4" * 64,
            "artifacts": [{"id": 1, "name": "plasma-ci-plan", "sha256": "3" * 64}],
        }
        self.assertEqual(mod.validate_reuse_decision(
            decision, SHA, BASE, ["demo"], ["live-web:sqlite"], [], "success"), [])
        mutations = {
            "reuse false": lambda d: d.update(reuse=False),
            "candidate": lambda d: d.update(candidate="f" * 40),
            "baseline": lambda d: d.update(baseline="f" * 40),
            "attempt": lambda d: d.update(candidateRunAttempt=2),
            "run id": lambda d: d.update(candidateRunId=0),
            "suites": lambda d: d.update(selectedSuites=["x"]),
            "jobs": lambda d: d.update(riskJobs=["x"]),
            "fixtures": lambda d: d.update(fixtures=["queue"]),
            "plan hash": lambda d: d.update(planSha256="x"),
            "metrics hash": lambda d: d.update(metricsSha256="x"),
            "candidate binary hash": lambda d: d.update(candidateBinarySha256="x"),
            "artifacts": lambda d: d.update(artifacts=[]),
            "artifact row": lambda d: d.update(artifacts=[{"id": 1}]),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                bad = copy.deepcopy(decision)
                mutate(bad)
                errors = mod.validate_reuse_decision(
                    bad, SHA, BASE, ["demo"], ["live-web:sqlite"], [], "success")
                self.assertTrue(errors, (name, bad))

    def test_reuse_workflow_wiring_is_complete_and_fail_closed(self):
        ci = (ROOT / ".github/workflows/ci.yml").read_text()
        risk = (ROOT / ".github/workflows/risk-shard.yml").read_text()
        self.assertIn("ci_reuse.py", ci)
        self.assertIn("PLAN_REUSE", ci)
        self.assertIn("REUSE_DECISION_FILE", ci)
        self.assertIn("plasma-fixture-manifest-queue", ci)
        self.assertIn("plasma-fixture-manifest-intake", ci)
        self.assertIn("plasma-fixture-manifest-keyring_http", ci)
        self.assertIn("plasma-fixture-manifest-keyring_mcp", ci)
        self.assertIn("--evidence-out", risk)
        self.assertIn("Upload behavior-suite evidence", risk)
        self.assertIn("plasma-suite-evidence-${{ github.run_id }}-${{ github.run_attempt }}-${{ inputs.shard }}-${{ inputs.backend }}", risk)
        self.assertEqual(ci.count("needs.plan.outputs.reuse != 'true'"), 9)
        self.assertIn("continue-on-error: true", ci)
        plan_job = ci.split("  plan:", 1)[1].split("  fixture-queue:", 1)[0]
        self.assertIn("actions: read", plan_job)
        smoke_job = ci.split("  fast-smoke:", 1)[1].split("  fast-risk-live-web-sqlite:", 1)[0]
        self.assertNotIn("reuse != 'true'", smoke_job)
        self.assertIn("MAIN_DISPATCH_INPUTS: ${{ toJSON(inputs) }}", plan_job)
        fast_result = ci.split("  fast-result:", 1)[1]
        self.assertIn("actions: read", fast_result)
        self.assertIn("actions/download-artifact", fast_result)
        self.assertIn("GITHUB_TOKEN: ${{ github.token }}", fast_result)
        self.assertIn("DISPATCH_INPUTS: ${{ toJSON(inputs) }}", fast_result)


REAL_RUN_FIXTURE = pathlib.Path(__file__).resolve().parent / "fixtures/reuse-run-53193587087"


class RealRunFixtureApi:
    """API shim backed by the saved public answers and artifacts of run 53193587087."""

    def __init__(self, run=None, jobs=None, artifacts=None, workflow=None, downloads=None):
        self.run_data = copy.deepcopy(run) if run is not None else json.loads(
            (REAL_RUN_FIXTURE / "run.json").read_text(encoding="utf-8")
        )
        self.jobs = copy.deepcopy(jobs) if jobs is not None else json.loads(
            (REAL_RUN_FIXTURE / "jobs.json").read_text(encoding="utf-8")
        )["jobs"]
        if artifacts is not None:
            self.artifacts = copy.deepcopy(artifacts)
        else:
            self.artifacts = json.loads(
                (REAL_RUN_FIXTURE / "artifacts.json").read_text(encoding="utf-8")
            )["artifacts"]
        self.summary_data = copy.deepcopy(self.run_data)
        self.workflow = copy.deepcopy(workflow) if workflow is not None else json.loads(
            (REAL_RUN_FIXTURE / "workflow.json").read_text(encoding="utf-8")
        )
        if downloads is not None:
            self.downloads = dict(downloads)
        else:
            self.downloads = {
                int(path.stem): path.read_bytes()
                for path in sorted((REAL_RUN_FIXTURE / "artifacts").glob("*.zip"))
            }

    def get_workflow(self, path):
        return copy.deepcopy(self.workflow)

    def list_workflow_runs(self, path):
        return [copy.deepcopy(self.summary_data)]

    def get_run(self, rid):
        return copy.deepcopy(self.run_data)

    def list_run_jobs(self, rid):
        return copy.deepcopy(self.jobs)

    def list_run_artifacts(self, rid):
        return copy.deepcopy(self.artifacts)

    def download_artifact(self, aid):
        return self.downloads[aid]


class RealRunFixtureTests(unittest.TestCase):
    candidates = [53193587087]
    current_main_run = 53194878368

    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = pathlib.Path(self.tmp_obj.name)
        # Saved run 53193587087 was produced against this historical suites
        # table and tree layout; later repository changes must not rewrite it.
        self.root = self.tmp / "repo"
        table = self.root / ".github/ci/suites.json"
        table.parent.mkdir(parents=True)
        table.write_bytes((REAL_RUN_FIXTURE / "suites.json").read_bytes())
        self.downloads = {
            int(path.stem): path.read_bytes()
            for path in sorted((REAL_RUN_FIXTURE / "artifacts").glob("*.zip"))
        }
        artifacts = json.loads(
            (REAL_RUN_FIXTURE / "artifacts.json").read_text(encoding="utf-8")
        )["artifacts"]
        plan_artifact = next(a for a in artifacts if a["name"] == "plasma-ci-plan-53193587087-1")
        raw = self.downloads[plan_artifact["id"]]
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.plan = json.loads(archive.read("ci-plan.json"))
        self.metrics_artifact = next(
            a for a in artifacts if a["name"] == "plasma-ci-fast-metrics-53193587087-1"
        )

    def tearDown(self):
        self.tmp_obj.cleanup()

    def verify_real(self, api=None, plan=None, main_inputs="null"):
        return ci_reuse.verify_reuse(
            self.plan if plan is None else plan, self.root, REPO, self.current_main_run,
            api=api or RealRunFixtureApi(downloads=self.downloads),
            event="push", ref="refs/heads/main", main_inputs=main_inputs,
        )

    def mutate_job(self, name, **changes):
        jobs = json.loads((REAL_RUN_FIXTURE / "jobs.json").read_text(encoding="utf-8"))
        for job in jobs["jobs"]:
            if job.get("name") == name:
                job.update(changes)
        return RealRunFixtureApi(jobs=jobs["jobs"], downloads=self.downloads)

    def test_real_run_artifacts_and_api_reuse_for_cd13fe9(self):
        result = self.verify_real()
        self.assertTrue(result["reuse"], result)
        self.assertEqual(result["candidate"], "cd13fe941062a0e6f20f55a82ee6e6253d22efe0")
        self.assertEqual(result["candidateRunId"], 53193587087)
        self.assertEqual(result["candidateRunAttempt"], 1)
        self.assertEqual(result["candidateBinarySha256"], "8fd8b17a28cde644c3ebd932e66a71def9a7fb12018b7f79acac9560cf908482")
        self.assertEqual(len(result["artifacts"]), 6)

    def test_real_run_fast_result_failed_cancelled_or_running_declines(self):
        for label, changes in (
            ("failed", {"status": "completed", "conclusion": "failure"}),
            ("cancelled", {"status": "completed", "conclusion": "cancelled"}),
            ("running", {"status": "in_progress", "conclusion": None}),
        ):
            with self.subTest(label=label):
                result = self.verify_real(api=self.mutate_job("fast-result", **changes))
                self.assertFalse(result["reuse"], result)
                self.assertIn("fast-result", result["reason"])

    def test_real_run_later_failed_attempt_and_job_attempt_mismatch_decline(self):
        run = json.loads((REAL_RUN_FIXTURE / "run.json").read_text(encoding="utf-8"))
        run.update(run_attempt=2, conclusion="failure")
        result = self.verify_real(api=RealRunFixtureApi(run=run, downloads=self.downloads))
        self.assertFalse(result["reuse"], result)
        result = self.verify_real(
            api=self.mutate_job("fast-result", run_attempt=2)
        )
        self.assertFalse(result["reuse"], result)
        self.assertIn("run attempt", result["reason"])

    def test_real_run_wrong_sha_declines(self):
        run = json.loads((REAL_RUN_FIXTURE / "run.json").read_text(encoding="utf-8"))
        run["head_sha"] = "f" * 40
        api = RealRunFixtureApi(run=run, downloads=self.downloads)
        api.summary_data["head_sha"] = "f" * 40
        result = self.verify_real(api=api)
        self.assertFalse(result["reuse"], result)
        self.assertIn("no successful attempt-1 candidate run", result["reason"])
        # Summary says the right SHA but the run detail lookup is wrong.
        run_wrong_detail = RealRunFixtureApi(downloads=self.downloads)
        run_wrong_detail.run_data["head_sha"] = "f" * 40
        result = self.verify_real(api=run_wrong_detail)
        self.assertFalse(result["reuse"], result)
        self.assertIn("head SHA mismatch", result["reason"])

    def test_real_run_api_and_metrics_must_agree_on_other_jobs(self):
        result = self.verify_real(
            api=self.mutate_job("native-unit-tests", status="completed", conclusion="failure")
        )
        self.assertFalse(result["reuse"], result)
        self.assertIn("does not match candidate metrics", result["reason"])

        metrics = json.loads(
            zipfile.ZipFile(io.BytesIO(self.downloads[self.metrics_artifact["id"]])).read(
                "ci-fast-metrics.json"
            )
        )
        metrics["jobResults"]["fast-smoke"] = "failure"
        downloads = dict(self.downloads)
        downloads[self.metrics_artifact["id"]] = zip_bytes({
            "ci-fast-metrics.json": json.dumps(metrics).encode()
        })
        result = self.verify_real(api=RealRunFixtureApi(downloads=downloads))
        self.assertFalse(result["reuse"], result)
        self.assertIn("does not match candidate metrics", result["reason"])


class FailureSummaryTests(unittest.TestCase):
    def test_runner_writes_success_and_failure_evidence_with_error_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            table = {
                "schemaVersion": 1,
                "suites": [{
                    "id": "demo", "shard": "live-web",
                    "sqlite": [
                        [sys.executable, "-c", "print('PASS line')"],
                        [sys.executable, "-c", "import sys; print('AssertionError: boom'); sys.exit(1)"],
                    ],
                }],
            }
            (root / ".github/ci").mkdir(parents=True)
            table_path = root / ".github/ci/suites.json"
            table_path.write_text(json.dumps(table))
            plan_path = root / "plan.json"
            plan_path.write_text(json.dumps({"selectedSuites": ["demo"]}))
            evidence_path = root / "evidence.json"
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
                       GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="1", GITHUB_SHA=SHA)
            res = subprocess.run([
                sys.executable, str(SCRIPTS / "ci_run_suites.py"),
                "--plan", str(plan_path), "--table", str(table_path),
                "--backend", "sqlite", "--root", str(root),
                "--binary", str(table_path), "--venv", str(root), "--scratch", str(root),
                "--revision", SHA, "--shard", "live-web",
                "--evidence-out", str(evidence_path),
            ], env=env, text=True, capture_output=True)
            self.assertEqual(res.returncode, 1)
            evidence = json.loads(evidence_path.read_text())
            self.assertEqual(evidence["result"], "fail")
            self.assertEqual(evidence["failed"], 1)
            self.assertEqual(evidence["suites"]["demo"]["commands"][0]["status"], "pass")
            self.assertEqual(evidence["suites"]["demo"]["commands"][1]["status"], "fail")
            self.assertEqual(evidence["failure"]["suite"], "demo")
            self.assertIn("AssertionError: boom", evidence["failure"]["lastErrorLines"])
            self.assertEqual(evidence["failure"]["exitCode"], 1)

    def test_fast_result_summary_prints_failed_job_suite_command_and_tail(self):
        evidence = {
            "schemaVersion": 1, "candidate": SHA, "runId": RID, "runAttempt": 1,
            "shard": "core-domain", "backend": "sqlite", "planSha256": "x",
            "tableSha256": "y", "selectedSuites": ["core-domain"], "suites": {},
            "result": "fail", "ran": 1, "skipped": 0, "failed": 1,
            "failure": {
                "suite": "core-domain", "backend": "sqlite",
                "command": "sh tests/intake/run.sh",
                "exitCode": 1,
                "lastErrorLines": ["noise", "AssertionError: timestamp mismatch"],
            },
        }
        downloads = {501: zip_bytes({"ci-suite-evidence.json": json.dumps(evidence).encode()})}
        artifacts = [{
            "id": 501, "name": f"plasma-suite-evidence-{RID}-1-core-domain-sqlite",
            "expired": False, "size_in_bytes": len(downloads[501]), "workflow_run": {"id": RID},
        }]

        class Api:
            def list_run_artifacts(self, rid):
                return artifacts

            def download_artifact(self, aid):
                return downloads[aid]

        needs = {"fast-risk-core-domain-sqlite": {"result": "failure"},
                 "fast-result": {"result": "failure"}}
        details = ci_fast_result.collect_failure_details(needs, api=Api(), run_id=RID, attempt=1)
        text = "\n".join(ci_fast_result.failure_summary_lines(details))
        self.assertIn("fast-risk-core-domain-sqlite (failure)", text)
        self.assertIn("- suite: `core-domain`", text)
        self.assertIn("- command: `sh tests/intake/run.sh`", text)
        self.assertIn("AssertionError: timestamp mismatch", text)
        self.assertIn("fast-result (failure)", text)
        self.assertIn("not a behavior-suite shard job", text)

    def test_fast_result_summary_reports_not_used_and_records_both_binary_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            summary = root / "summary.md"
            output = root / "output"
            metrics_file = root / "metrics.json"
            decision_file = root / "decision.json"
            base_env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "PYTHONDONTWRITEBYTECODE": "1",
                "RUNNER_TEMP": str(root),
                "GITHUB_STEP_SUMMARY": str(summary),
                "GITHUB_OUTPUT": str(output),
                "GITHUB_WORKFLOW": "Plasma checks",
                "GITHUB_RUN_ID": "123",
                "GITHUB_RUN_ATTEMPT": "1",
                "GITHUB_EVENT_NAME": "push",
                "GITHUB_REF": "refs/heads/main",
                "GITHUB_SHA": SHA,
                "GITHUB_REPOSITORY": REPO,
                "GITHUB_TOKEN": "",
                "PLAN_RUN_BUILD": "true",
                "PLAN_DOCS_ONLY": "false",
                "MAIN_REF": "true",
                "PLAN_RISK_ANY": "false",
                "PLAN_HAS_POSTGRES": "false",
                "PLAN_FIXTURES": "",
                "PLAN_RISK_JOBS": "",
                "PLAN_SELECTED_SUITES": "",
                "PLAN_BASELINE": BASE,
                "PLAN_CHANGED": "1",
                "PLAN_HIGH_RISK": "false",
                "PLAN_FULL_OUTER": "false",
                "PLAN_NATIVE_HASH": "c" * 64,
                "PLAN_WEB_HASH": "d" * 64,
                "PLAN_TARGET_SCHEMA": "10",
                "REUSE_DECISION_FILE": str(decision_file),
            }

            def run(extra_env, needs):
                for path in (summary, output, metrics_file):
                    if path.exists():
                        path.unlink()
                env = dict(base_env, **extra_env, NEEDS_JSON=json.dumps(needs))
                res = subprocess.run(
                    [sys.executable, str(SCRIPTS / "ci_fast_result.py")],
                    env=env, text=True, capture_output=True,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                metrics = json.loads((root / "ci-fast-metrics.json").read_text())
                return metrics, summary.read_text()

            normal_needs = {
                "plan": {"result": "success"}, "native-root-build": {"result": "success"},
                "native-unit-tests": {"result": "success"}, "fresh-browser-build": {"result": "success"},
                "fresh-oci-build": {"result": "success"}, "fast-smoke": {"result": "success"},
                "fixture-queue": {"result": "skipped"}, "fixture-intake": {"result": "skipped"},
                "fixture-keyring_http": {"result": "skipped"}, "fixture-keyring_mcp": {"result": "skipped"},
                "fast-risk-live-web-sqlite": {"result": "skipped"},
                "fast-risk-live-web-postgres": {"result": "skipped"},
                "fast-risk-core-domain-sqlite": {"result": "skipped"},
                "fast-risk-core-domain-postgres": {"result": "skipped"},
            }
            decision_file.write_text(json.dumps({
                "reuse": False, "reason": "candidate dispatch inputs differ from main's",
            }))
            metrics, text = run({"PLAN_REUSE": "false", "BINARY_SHA": "b" * 64,
                                 "DISPATCH_INPUTS": "null"}, normal_needs)
            self.assertEqual(metrics["result"], "pass", metrics["errors"])
            self.assertEqual(metrics["dispatchInputs"], {})
            self.assertIn("exact-SHA reuse: not used: candidate dispatch inputs differ from main's", text)

            reuse_needs = dict(normal_needs,
                               **{"native-unit-tests": {"result": "skipped"},
                                  "fast-smoke": {"result": "success"}})
            decision_file.write_text(json.dumps({
                "reuse": True, "candidate": SHA, "baseline": BASE,
                "candidateRunId": RID, "candidateRunAttempt": 1,
                "selectedSuites": [], "riskJobs": [], "fixtures": [],
                "planSha256": "1" * 64, "metricsSha256": "2" * 64,
                "candidateBinarySha256": "a" * 64,
                "artifacts": [{"id": 1, "name": "plasma-ci-plan", "sha256": "3" * 64}],
            }))
            metrics, text = run({"PLAN_REUSE": "true", "BINARY_SHA": "b" * 64}, reuse_needs)
            self.assertEqual(metrics["result"], "pass", metrics["errors"])
            self.assertEqual(metrics["reuse"]["binarySha256"],
                             {"candidate": "a" * 64, "main": "b" * 64})
            self.assertEqual(metrics["reuseDecision"]["mainBinarySha256"], "b" * 64)
            self.assertIn("exact-SHA reuse binary sha256 (informational)", text)
            self.assertIn("candidate=`" + "a" * 64 + "`", text)

    def test_fast_result_summary_without_api_remains_visible(self):
        details = ci_fast_result.collect_failure_details(
            {"fast-risk-core-domain-sqlite": {"result": "failure"}},
            api=None, run_id=0, attempt=0,
        )
        text = "\n".join(ci_fast_result.failure_summary_lines(details))
        self.assertIn("fast-risk-core-domain-sqlite (failure)", text)
        self.assertIn("GitHub API unavailable", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
