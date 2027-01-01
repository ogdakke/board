#!/usr/bin/env python3
"""Verified exact-SHA reuse of an earlier candidate CI result.

The verifier is intentionally fail-closed: every unmet condition, missing or
corrupt artifact, unexpected API shape, timeout or lookup error returns
reuse=False so the caller runs the normal full CI path.  It never raises to
the caller.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile

WORKFLOW_PATH = ".github/workflows/ci.yml"
WORKFLOW_REF = "ci.yml"
API_VERSION = "2022-11-28"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
RISK_KEY_RE = re.compile(r"^([a-z0-9][a-z0-9-]*):(sqlite|postgres)$")
WORKFLOW_INPUT_DEFAULTS = {"formal_release_gate": False}
RISK_JOB_PREFIX = "fast-risk-"
PLAN_ARTIFACT_PREFIX = "plasma-ci-plan-"
METRICS_ARTIFACT_PREFIX = "plasma-ci-fast-metrics-"
EVIDENCE_ARTIFACT_PREFIX = "plasma-suite-evidence-"
FIXTURE_MANIFEST_PREFIX = "plasma-fixture-manifest-"
JSON_ARTIFACT_MAX_BYTES = 4 * 1024 * 1024
JSON_FILE_MAX_BYTES = 2 * 1024 * 1024
FAILURE_CONCLUSIONS = frozenset({"failure", "timed_out", "action_required", "startup_failure"})
PLAN_MATCH_KEYS = (
    "schemaVersion", "candidate", "baseline", "fallback", "docsOnly",
    "runBuild", "changedCount", "selectedSuites", "riskJobs", "fixtures",
    "hasFixtures", "hasPostgresSuites", "unmappedFallback", "unmapped",
    "flags", "riskAuth", "riskMigration", "riskProtocol", "riskWeb",
    "riskCli", "riskData", "riskAny", "highRisk", "fullOuterRecommended",
    "nativeInputHash", "webInputHash", "rules",
)


class ReuseRejected(Exception):
    """A strict reuse precondition was not met."""


class GitHubReuseApi:
    """Small read-only GitHub REST client used by the reuse verifier."""

    def __init__(self, repo: str, token: str, api_url: str | None = None,
                 timeout: float = 20.0):
        self.repo = repo
        self.token = token
        self.api_url = (api_url or os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
        self.timeout = timeout

    def _open(self, method: str, path: str, accept: str = "application/vnd.github+json"):
        req = urllib.request.Request(
            self.api_url + path,
            method=method,
            headers={
                "Accept": accept,
                "Authorization": "Bearer " + self.token,
                "X-GitHub-Api-Version": API_VERSION,
                "User-Agent": "plasma-ci-reuse",
            },
        )
        opener = urllib.request.build_opener(_SafeRedirectHandler())
        return opener.open(req, timeout=self.timeout)

    def _json(self, method: str, path: str):
        with self._open(method, path) as response:
            raw = response.read(JSON_ARTIFACT_MAX_BYTES + 1)
        if len(raw) > JSON_ARTIFACT_MAX_BYTES:
            raise ReuseRejected("GitHub response exceeded size limit")
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ReuseRejected(f"GitHub response is not valid JSON: {type(exc).__name__}")

    def get_workflow(self, workflow_path: str) -> dict:
        ref = urllib.parse.quote(pathlib.PurePosixPath(workflow_path).name)
        return self._json("GET", f"/repos/{self.repo}/actions/workflows/{ref}")

    def list_workflow_runs(self, workflow_path: str) -> list:
        ref = urllib.parse.quote(pathlib.PurePosixPath(workflow_path).name)
        rows = []
        for page in range(1, 6):
            data = self._json(
                "GET",
                f"/repos/{self.repo}/actions/workflows/{ref}/runs"
                f"?status=completed&per_page=100&page={page}",
            )
            batch = data.get("workflow_runs") if isinstance(data, dict) else None
            if not isinstance(batch, list):
                raise ReuseRejected("workflow runs API returned an unexpected shape")
            rows.extend(batch)
            if len(batch) < 100:
                break
        return rows

    def get_run(self, run_id: int) -> dict:
        return self._json("GET", f"/repos/{self.repo}/actions/runs/{run_id}")

    def list_run_jobs(self, run_id: int) -> list:
        jobs = []
        for page in range(1, 11):
            data = self._json(
                "GET",
                f"/repos/{self.repo}/actions/runs/{run_id}/jobs?per_page=100&page={page}",
            )
            batch = data.get("jobs") if isinstance(data, dict) else None
            if not isinstance(batch, list):
                raise ReuseRejected("run jobs API returned an unexpected shape")
            jobs.extend(batch)
            if len(batch) < 100:
                break
        return jobs

    def list_run_artifacts(self, run_id: int) -> list:
        artifacts = []
        for page in range(1, 11):
            data = self._json(
                "GET",
                f"/repos/{self.repo}/actions/runs/{run_id}/artifacts?per_page=100&page={page}",
            )
            batch = data.get("artifacts") if isinstance(data, dict) else None
            if not isinstance(batch, list):
                raise ReuseRejected("run artifacts API returned an unexpected shape")
            artifacts.extend(batch)
            if len(batch) < 100:
                break
        return artifacts

    def download_artifact(self, artifact_id: int) -> bytes:
        with self._open(
            "GET",
            f"/repos/{self.repo}/actions/artifacts/{artifact_id}/zip",
            accept="application/vnd.github+json",
        ) as response:
            chunks = []
            total = 0
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > JSON_ARTIFACT_MAX_BYTES:
                    raise ReuseRejected("artifact download exceeded size limit")
                chunks.append(chunk)
        return b"".join(chunks)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is None:
            return None
        if urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            try:
                new.remove_header("Authorization")
            except Exception:
                pass
        return new


def _decline(reason: str, candidate: str | None = None) -> dict:
    return {"reuse": False, "reason": str(reason)[:500], "candidate": candidate}


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise ReuseRejected(reason)


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _normalize_inputs(value) -> dict:
    if value is None or (isinstance(value, str) and not value.strip()):
        raw = {}
    elif isinstance(value, str):
        try:
            raw = json.loads(value)
        except Exception as exc:
            raise ReuseRejected(f"dispatch inputs are not valid JSON: {type(exc).__name__}")
    elif isinstance(value, dict):
        raw = dict(value)
    else:
        raise ReuseRejected("dispatch inputs have an unexpected shape")
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ReuseRejected("dispatch inputs are not a JSON object")
    normalized = dict(WORKFLOW_INPUT_DEFAULTS)
    for key, item in raw.items():
        if (key in WORKFLOW_INPUT_DEFAULTS
                and isinstance(WORKFLOW_INPUT_DEFAULTS[key], bool)
                and isinstance(item, str)
                and item.lower() in ("true", "false")):
            item = item.lower() == "true"
        normalized[str(key)] = item
    return normalized


def _artifact_for(artifacts: list, name: str, run_id: int) -> dict:
    matches = [a for a in artifacts if isinstance(a, dict) and a.get("name") == name]
    _require(len(matches) == 1, f"artifact {name} missing or ambiguous")
    artifact = matches[0]
    _require(not artifact.get("expired"), f"artifact {name} is expired")
    size = artifact.get("size_in_bytes")
    _require(not isinstance(size, (int, float)) or size <= JSON_ARTIFACT_MAX_BYTES,
             f"artifact {name} exceeds size limit")
    run_info = artifact.get("workflow_run")
    if isinstance(run_info, dict) and run_info.get("id") is not None:
        _require(str(run_info.get("id")) == str(run_id),
                 f"artifact {name} belongs to another run")
    _require(isinstance(artifact.get("id"), int), f"artifact {name} has no numeric id")
    return artifact


def _artifact_json(api, artifacts: list, name: str, member: str, run_id: int) -> tuple[dict, str, dict]:
    artifact = _artifact_for(artifacts, name, run_id)
    raw = api.download_artifact(artifact["id"])
    _require(isinstance(raw, (bytes, bytearray)), f"artifact {name} download is not bytes")
    _require(len(raw) <= JSON_ARTIFACT_MAX_BYTES, f"artifact {name} exceeds size limit")
    _require(zipfile.is_zipfile(io.BytesIO(raw)), f"artifact {name} is not a zip archive")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = archive.namelist()
            _require(len(names) <= 256, f"artifact {name} has too many members")
            for entry in names:
                _require(not entry.startswith("/") and ".." not in pathlib.PurePosixPath(entry).parts,
                         f"artifact {name} contains an unsafe path")
            _require(member in names, f"artifact {name} is missing {member}")
            info = archive.getinfo(member)
            _require(info.file_size <= JSON_FILE_MAX_BYTES, f"artifact {name} member too large")
            payload = archive.read(member)
    except ReuseRejected:
        raise
    except Exception as exc:
        raise ReuseRejected(f"artifact {name} could not be read: {type(exc).__name__}")
    _require(len(payload) <= JSON_FILE_MAX_BYTES, f"artifact {name} member too large")
    try:
        parsed = json.loads(payload.decode("utf-8"))
    except Exception as exc:
        raise ReuseRejected(f"artifact {name} is not valid JSON: {type(exc).__name__}")
    _require(isinstance(parsed, dict), f"artifact {name} is not a JSON object")
    return parsed, _sha256(payload), {"id": artifact["id"], "name": name, "sha256": _sha256(raw)}


def _table_for(root: pathlib.Path) -> tuple[dict, str]:
    table_path = root.resolve() / ".github/ci/suites.json"
    raw = table_path.read_bytes()
    table = json.loads(raw.decode("utf-8"))
    _require(isinstance(table, dict) and isinstance(table.get("suites"), list),
             "local suites table is invalid")
    return table, _sha256(raw)


def _api_job_base(job_name) -> str:
    if isinstance(job_name, str) and " / " in job_name:
        return job_name.split(" / ", 1)[0]
    return job_name


def _api_jobs_by_name(jobs: list) -> dict:
    _require(isinstance(jobs, list), "run jobs API returned invalid data")
    mapped = {}
    for job in jobs:
        _require(isinstance(job, dict) and isinstance(job.get("name"), str),
                 "run jobs API contains a malformed job")
        base = _api_job_base(job["name"])
        _require(isinstance(base, str) and bool(base), "run jobs API job name is invalid")
        _require(base not in mapped, f"run jobs API has duplicate job {base}")
        mapped[base] = job
    return mapped


def _require_job_attempt_completed(job: dict, name: str, attempt: int) -> dict:
    _require(job.get("status") == "completed", f"job {name} is not completed")
    _require(job.get("run_attempt") == attempt,
             f"job {name} run attempt is {job.get('run_attempt')}, require {attempt}")
    return job


def _require_job_success(job: dict, name: str, attempt: int) -> dict:
    _require_job_attempt_completed(job, name, attempt)
    _require(job.get("conclusion") == "success", f"job {name} did not succeed")
    return job


def _verify_evidence(evidence: dict, plan: dict, table: dict, table_sha: str,
                     plan_sha: str, sha: str, rid: int, shard: str,
                     backend: str, expected_table: dict,
                     root: pathlib.Path) -> dict:
    _require(isinstance(evidence, dict), "suite evidence is not an object")
    _require(evidence.get("schemaVersion") == 1, "suite evidence schema mismatch")
    _require(evidence.get("candidate") == sha, "suite evidence candidate mismatch")
    _require(evidence.get("runId") == rid, "suite evidence run id mismatch")
    _require(evidence.get("runAttempt") == 1, "suite evidence run attempt is not 1")
    _require(evidence.get("shard") == shard, "suite evidence shard mismatch")
    _require(evidence.get("backend") == backend, "suite evidence backend mismatch")
    _require(evidence.get("planSha256") == plan_sha, "suite evidence plan digest mismatch")
    _require(evidence.get("tableSha256") == table_sha, "suite evidence table digest mismatch")
    suites = evidence.get("suites")
    _require(isinstance(suites, dict), "suite evidence has no suites map")
    selected = plan.get("selectedSuites")
    _require(isinstance(selected, list), "plan selectedSuites invalid")
    expected_shard_selected = [
        suite_id for suite_id in selected
        if isinstance(expected_table.get(suite_id), dict)
        and expected_table[suite_id].get("shard") == shard
    ]
    _require(evidence.get("selectedSuites") == expected_shard_selected,
             "suite evidence selected suites mismatch")
    expected = {
        suite_id: expected_table[suite_id]
        for suite_id in expected_shard_selected
        if expected_table[suite_id].get(backend)
    }
    _require(bool(expected), f"no expected suites for {shard}:{backend}")
    _require(evidence.get("result") == "pass", "suite evidence result is not pass")
    _require(evidence.get("failed") == 0, "suite evidence failed count is not zero")
    _require(evidence.get("failure") is None, "suite evidence records a failure")
    dedupes = 0
    optional_skips = 0
    for suite_id, suite in expected.items():
        row = suites.get(suite_id)
        _require(isinstance(row, dict), f"suite evidence missing selected suite {suite_id}")
        commands = row.get("commands")
        expected_commands = suite.get(backend) or []
        _require(isinstance(commands, list) and len(commands) == len(expected_commands),
                 f"suite {suite_id} command evidence count mismatch")
        _require(len(expected_commands) > 0, f"suite {suite_id} has no commands")
        suite_skips = 0
        for index, command in enumerate(commands, 1):
            _require(isinstance(command, dict) and command.get("index") == index,
                     f"suite {suite_id} command {index} evidence malformed")
            status = command.get("status")
            if status == "pass":
                continue
            if status == "skip":
                spec = expected_commands[index - 1]
                _require(isinstance(spec, dict) and isinstance(spec.get("if_file"), str)
                         and bool(spec["if_file"]),
                         f"suite {suite_id} command {index} was skipped without optional if_file")
                _require(command.get("missing") == spec["if_file"],
                         f"suite {suite_id} command {index} skip path mismatch")
                _require(not (root / spec["if_file"]).is_file(),
                         f"suite {suite_id} command {index} skipped although {spec['if_file']} exists")
                optional_skips += 1
                suite_skips += 1
                continue
            _require(status == "dedupe", f"suite {suite_id} command {index} was {status!r}, not pass")
            target = command.get("dedupedTo")
            _require(isinstance(target, dict), f"suite {suite_id} dedupe target missing")
            target_suite = target.get("suite")
            target_index = target.get("index")
            _require(target_suite in expected and isinstance(target_index, int),
                     f"suite {suite_id} dedupe target invalid")
            target_row = suites.get(target_suite)
            _require(isinstance(target_row, dict), f"dedupe target {target_suite} missing")
            _require(target_row.get("status") in ("pass", "skip"),
                     f"dedupe target {target_suite} evidence status is not pass")
            target_commands = target_row.get("commands")
            _require(isinstance(target_commands, list) and 1 <= target_index <= len(target_commands),
                     f"dedupe target {target_suite} index invalid")
            target_command = target_commands[target_index - 1]
            _require(isinstance(target_command, dict) and target_command.get("status") == "pass",
                     f"dedupe target {target_suite}:{target_index} did not pass")
            dedupes += 1
        expected_status = "skip" if suite_skips else "pass"
        _require(row.get("status") == expected_status,
                 f"suite {suite_id} evidence status is {row.get('status')!r}, expected {expected_status!r}")
    for suite_id, row in suites.items():
        if not isinstance(row, dict):
            raise ReuseRejected("suite evidence row malformed")
        if suite_id not in expected:
            _require(not row.get("commands"), f"unexpected suite evidence row {suite_id}")
    _require(evidence.get("skipped") == dedupes + optional_skips,
             "suite evidence skipped count mismatch")
    return {"shard": shard, "backend": backend, "suites": sorted(expected)}


def _verify_candidate(main_plan: dict, root: pathlib.Path, repo: str, workflow_id: int,
                      api, detail: dict, table: dict, table_sha: str,
                      main_inputs: dict) -> dict:
    sha = main_plan["candidate"]
    rid = detail["id"]
    attempt = detail["run_attempt"]
    _require(attempt == 1, f"candidate run attempt is {attempt}, require 1")
    artifacts = api.list_run_artifacts(rid)
    jobs = api.list_run_jobs(rid)
    _require(isinstance(artifacts, list), "run artifacts API returned invalid data")
    api_jobs = _api_jobs_by_name(jobs)

    plan_artifact_name = f"{PLAN_ARTIFACT_PREFIX}{rid}-{attempt}"
    candidate_plan, plan_sha, plan_meta = _artifact_json(
        api, artifacts, plan_artifact_name, "ci-plan.json", rid
    )
    _require(candidate_plan.get("schemaVersion") == 1, "candidate plan schema mismatch")
    for key in PLAN_MATCH_KEYS:
        _require(candidate_plan.get(key) == main_plan.get(key),
                 f"candidate plan differs from main plan on {key}")

    metrics_artifact_name = f"{METRICS_ARTIFACT_PREFIX}{rid}-{attempt}"
    metrics, metrics_sha, metrics_meta = _artifact_json(
        api, artifacts, metrics_artifact_name, "ci-fast-metrics.json", rid
    )
    _require(metrics.get("schemaVersion") == 1, "candidate metrics schema mismatch")
    _require(metrics.get("runId") == rid, "candidate metrics run id mismatch")
    _require(metrics.get("runAttempt") == 1, "candidate metrics run attempt is not 1")
    _require(metrics.get("sha") == sha, "candidate metrics sha mismatch")
    _require(metrics.get("result") == "pass", "candidate metrics result is not pass")
    _require(metrics.get("errors") == [], "candidate metrics contain blockers")
    _require(metrics.get("selectedSuites") == main_plan.get("selectedSuites"),
             "candidate metrics selected suites mismatch")
    _require(metrics.get("riskJobs") == main_plan.get("riskJobs"),
             "candidate metrics risk jobs mismatch")
    _require(metrics.get("fixtures") == main_plan.get("fixtures"),
             "candidate metrics fixtures mismatch")
    _require(metrics.get("nativeInputHash") == main_plan.get("nativeInputHash"),
             "candidate metrics native input hash mismatch")
    _require(metrics.get("webInputHash") == main_plan.get("webInputHash"),
             "candidate metrics web input hash mismatch")
    _require("dispatchInputs" in metrics, "candidate metrics dispatch inputs missing or invalid")
    dispatch_inputs = metrics.get("dispatchInputs")
    _require(dispatch_inputs is None or isinstance(dispatch_inputs, dict),
             "candidate metrics dispatch inputs missing or invalid")
    _require(_normalize_inputs(dispatch_inputs) == main_inputs,
             "candidate dispatch inputs differ from main's")
    candidate_binary_sha = metrics.get("binarySha256")
    _require(isinstance(candidate_binary_sha, str)
             and bool(SHA256_RE.fullmatch(candidate_binary_sha)),
             "candidate metrics binary sha256 missing or invalid")
    job_results = metrics.get("jobResults")
    _require(isinstance(job_results, dict), "candidate metrics job results missing")
    for key, value in job_results.items():
        _require(isinstance(key, str) and isinstance(value, str),
                 "candidate metrics job results are malformed")
    # fast-result writes this metrics artifact while that job is still running;
    # its own status comes only from the jobs API (completed + success + attempt).
    metric_other = {key: value for key, value in job_results.items() if key != "fast-result"}
    expected_jobs = set(metric_other) | {"fast-result"}
    missing_jobs = sorted(expected_jobs - set(api_jobs))
    unexpected_jobs = sorted(set(api_jobs) - expected_jobs)
    _require(not missing_jobs, f"jobs API missing expected jobs: {', '.join(missing_jobs)}")
    _require(not unexpected_jobs, f"jobs API has unexpected jobs: {', '.join(unexpected_jobs)}")
    _require_job_success(api_jobs["fast-result"], "fast-result", attempt)
    for job_name, expected_value in sorted(metric_other.items()):
        job = _require_job_attempt_completed(api_jobs[job_name], job_name, attempt)
        _require(job.get("conclusion") == expected_value,
                 f"job {job_name} API conclusion {job.get('conclusion')!r} "
                 f"does not match candidate metrics {expected_value!r}")

    required_jobs = ["plan", "native-root-build", "native-unit-tests", "fast-smoke"]
    for job_name in required_jobs:
        _require(metric_other.get(job_name) == "success",
                 f"candidate metrics job {job_name} is not success")
    for fixture_id in main_plan.get("fixtures") or []:
        _require(isinstance(fixture_id, str) and fixture_id in (
            "queue", "intake", "keyring_http", "keyring_mcp",
        ), f"invalid planned fixture {fixture_id!r}")
        job_name = f"fixture-{fixture_id}"
        _require(metric_other.get(job_name) == "success",
                 f"candidate metrics job {job_name} is not success")
        manifest_name = f"{FIXTURE_MANIFEST_PREFIX}{fixture_id}-{rid}-{attempt}"
        manifest, _, _ = _artifact_json(api, artifacts, manifest_name, "manifest.json", rid)
        _require(manifest.get("schemaVersion") == 1,
                 f"fixture {fixture_id} manifest schema mismatch")
        _require(manifest.get("candidate") == sha,
                 f"fixture {fixture_id} manifest candidate mismatch")
        _require(manifest.get("fixture") == fixture_id,
                 f"fixture {fixture_id} manifest fixture mismatch")
        if fixture_id in ("keyring_http", "keyring_mcp") or "toolchainId" in manifest:
            _require(isinstance(manifest.get("toolchainId"), str)
                     and bool(manifest["toolchainId"].strip()),
                     f"fixture {fixture_id} manifest toolchain id mismatch")

    table_suites = {
        row.get("id"): row for row in table.get("suites", [])
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }
    risk_jobs = main_plan.get("riskJobs")
    _require(isinstance(risk_jobs, list) and bool(risk_jobs), "plan has no risk jobs")
    evidence_records = []
    for key in risk_jobs:
        _require(isinstance(key, str) and bool(RISK_KEY_RE.fullmatch(key)),
                 f"invalid planned risk job key {key!r}")
        shard, backend = key.split(":", 1)
        caller = f"{RISK_JOB_PREFIX}{shard}-{backend}"
        _require(metric_other.get(caller) == "success",
                 f"candidate metrics job {caller} is not success")
        evidence_name = f"{EVIDENCE_ARTIFACT_PREFIX}{rid}-{attempt}-{shard}-{backend}"
        evidence, _, meta = _artifact_json(
            api, artifacts, evidence_name, "ci-suite-evidence.json", rid
        )
        _verify_evidence(
            evidence, main_plan, table, table_sha, plan_sha, sha, rid,
            shard, backend, table_suites, root,
        )
        evidence_records.append({**meta, "shard": shard, "backend": backend})

    return {
        "reuse": True,
        "reason": "verified exact-SHA candidate evidence",
        "candidate": sha,
        "baseline": main_plan.get("baseline"),
        "candidateRunId": rid,
        "candidateRunAttempt": attempt,
        "planSha256": plan_sha,
        "metricsSha256": metrics_sha,
        "candidateBinarySha256": candidate_binary_sha,
        "candidateDispatchInputs": _normalize_inputs(dispatch_inputs),
        "artifacts": [plan_meta, metrics_meta, *evidence_records],
        "fixtures": list(main_plan.get("fixtures") or []),
        "selectedSuites": list(main_plan.get("selectedSuites") or []),
        "riskJobs": list(risk_jobs),
    }


def verify_reuse(main_plan: dict, root: pathlib.Path, repo: str, current_run_id,
                 api=None, workflow_path: str = WORKFLOW_PATH,
                 event: str | None = None, ref: str | None = None,
                 main_inputs=None) -> dict:
    """Return a reuse decision. Never raise; any failure declines reuse."""
    candidate = main_plan.get("candidate") if isinstance(main_plan, dict) else None
    if event is None:
        event = os.environ.get("GITHUB_EVENT_NAME", "")
    if ref is None:
        ref = os.environ.get("GITHUB_REF", "")
    if main_inputs is None:
        main_inputs = os.environ.get("MAIN_DISPATCH_INPUTS")
    try:
        _require(event == "push", "reuse is only valid for main push runs")
        _require(ref == "refs/heads/main", "reuse is only valid on refs/heads/main")
        normalized_main_inputs = _normalize_inputs(main_inputs)
        _require(isinstance(main_plan, dict), "main plan is not an object")
        _require(isinstance(candidate, str) and bool(SHA_RE.fullmatch(candidate)),
                 "main plan candidate SHA is invalid")
        _require(bool(main_plan.get("runBuild")), "main plan does not authorize build")
        _require(not main_plan.get("docsOnly"), "main plan is docs-only")
        _require(not main_plan.get("fallback"), "main plan is a conservative fallback")
        baseline = main_plan.get("baseline")
        _require(isinstance(baseline, str) and bool(SHA_RE.fullmatch(baseline)),
                 "main plan baseline is missing")
        _require(isinstance(main_plan.get("selectedSuites"), list),
                 "main plan selectedSuites is invalid")
        _require(isinstance(main_plan.get("riskJobs"), list) and bool(main_plan["riskJobs"]),
                 "main plan riskJobs is invalid")
        _require(isinstance(main_plan.get("fixtures"), list),
                 "main plan fixtures is invalid")
        _require(root is not None, "repository root missing")
        if api is None:
            token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
            _require(bool(token), "GitHub token is unavailable")
            _require(bool(repo), "GitHub repository is unavailable")
            api = GitHubReuseApi(repo, token)
        table, table_sha = _table_for(pathlib.Path(root))

        workflow = api.get_workflow(workflow_path)
        _require(isinstance(workflow, dict) and isinstance(workflow.get("id"), int),
                 "workflow lookup did not return a numeric id")
        workflow_id = workflow["id"]
        if workflow.get("path") is not None:
            _require(workflow.get("path") == workflow_path,
                     "workflow lookup path mismatch")

        runs = api.list_workflow_runs(workflow_path)
        _require(isinstance(runs, list), "workflow runs API returned invalid data")
        candidates = []
        for run in runs:
            if not isinstance(run, dict):
                continue
            if run.get("head_sha") != candidate:
                continue
            if run.get("status") != "completed" or run.get("conclusion") != "success":
                continue
            if run.get("run_attempt") != 1:
                continue
            event = run.get("event")
            if event not in ("workflow_dispatch", "push"):
                continue
            rid = run.get("id")
            if not isinstance(rid, int) or str(rid) == str(current_run_id):
                continue
            candidates.append(run)
        _require(bool(candidates), f"no successful attempt-1 candidate run for {candidate}")
        candidates.sort(key=lambda r: (str(r.get("created_at") or ""), r.get("id") or 0),
                        reverse=True)
        reasons = []
        for summary in candidates[:5]:
            rid = summary["id"]
            try:
                detail = api.get_run(rid)
                _require(isinstance(detail, dict), "candidate run detail is not an object")
                _require(detail.get("id") == rid, "candidate run detail id mismatch")
                _require(detail.get("head_sha") == candidate, "candidate run head SHA mismatch")
                _require(detail.get("status") == "completed", "candidate run is not completed")
                _require(detail.get("conclusion") == "success",
                         "candidate run conclusion is not success")
                _require(detail.get("run_attempt") == 1,
                         f"candidate run attempt is {detail.get('run_attempt')}, require 1")
                _require(detail.get("path") == workflow_path,
                         "candidate run workflow path mismatch")
                _require(detail.get("workflow_id") == workflow_id,
                         "candidate run workflow id mismatch")
                repository = detail.get("repository")
                head_repository = detail.get("head_repository")
                _require(isinstance(repository, dict)
                         and repository.get("full_name") == repo,
                         "candidate run repository mismatch")
                _require(isinstance(head_repository, dict)
                         and head_repository.get("full_name") == repo,
                         "candidate run head repository mismatch")
                _require(detail.get("event") in ("workflow_dispatch", "push"),
                         "candidate run event is not workflow_dispatch/push")
                decision = _verify_candidate(
                    main_plan, pathlib.Path(root), repo, workflow_id,
                    api, detail, table, table_sha, normalized_main_inputs,
                )
                decision["candidateRunUrl"] = detail.get("html_url")
                return decision
            except ReuseRejected as exc:
                reasons.append(f"run {rid}: {exc}")
            except Exception as exc:
                reasons.append(f"run {rid}: verification error {type(exc).__name__}")
        return _decline("; ".join(reasons[:3]), candidate)
    except ReuseRejected as exc:
        return _decline(str(exc), candidate if isinstance(candidate, str) else None)
    except Exception as exc:
        return _decline(f"reuse lookup failed: {type(exc).__name__}",
                        candidate if isinstance(candidate, str) else None)


def main(argv=None) -> int:
    """Local CLI for checking a saved plan/decision without mutating anything."""
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=pathlib.Path, required=True)
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path("."))
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--current-run-id", default=os.environ.get("GITHUB_RUN_ID", ""))
    parser.add_argument("--out", type=pathlib.Path)
    parser.add_argument("--github-output", type=pathlib.Path)
    args = parser.parse_args(argv)
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    decision = verify_reuse(plan, args.root, args.repo, args.current_run_id)
    text = json.dumps(decision, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    if args.github_output:
        reason = str(decision.get("reason") or "").replace("\n", " ")[:400]
        values = {
            "reuse": "true" if decision.get("reuse") is True else "false",
            "reuse_reason": reason or "not reused",
            "reuse_candidate_run_id": str(decision.get("candidateRunId") or ""),
            "reuse_candidate_run_attempt": str(decision.get("candidateRunAttempt") or ""),
        }
        with args.github_output.open("a", encoding="utf-8") as fh:
            for key, value in values.items():
                fh.write(f"{key}={value}\n")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
