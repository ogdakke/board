#!/usr/bin/env python3
"""Validate fast CI job results and write metrics/summary for the result job."""
from __future__ import annotations

import json
import os
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import ci_reuse


def as_bool(value) -> bool:
    return str(value).strip().lower() == "true"


FIXTURE_JOBS = {
    "queue": "fixture-queue",
    "intake": "fixture-intake",
    "keyring_http": "fixture-keyring_http",
    "keyring_mcp": "fixture-keyring_mcp",
}
RISK_JOB_PREFIX = "fast-risk-"


def risk_job_name(key: str) -> str:
    shard, backend = key.rsplit(":", 1)
    return f"{RISK_JOB_PREFIX}{shard}-{backend}"


def risk_job_parts(job_name: str) -> tuple[str, str] | None:
    if not job_name.startswith(RISK_JOB_PREFIX):
        return None
    rest = job_name[len(RISK_JOB_PREFIX):]
    for backend in ("sqlite", "postgres"):
        suffix = "-" + backend
        if rest.endswith(suffix) and len(rest) > len(suffix):
            return rest[:-len(suffix)], backend
    return None


def failed_job_names(needs: dict) -> list[str]:
    return sorted(
        name for name, info in needs.items()
        if isinstance(info, dict) and info.get("result") == "failure"
    )


def collect_failure_details(needs: dict, api=None, run_id=None, attempt=None) -> list[dict]:
    """Read bounded failure evidence for failed jobs for the run summary."""
    failed = failed_job_names(needs)
    if not failed:
        return []
    run_id = run_id if run_id is not None else int(os.environ.get("GITHUB_RUN_ID") or 0)
    attempt = attempt if attempt is not None else int(os.environ.get("GITHUB_RUN_ATTEMPT") or 0)
    if api is None:
        token = os.environ.get("GITHUB_TOKEN") or ""
        repo = os.environ.get("GITHUB_REPOSITORY") or ""
        if token and repo and run_id and attempt:
            api = ci_reuse.GitHubReuseApi(repo, token)
    artifacts = None
    artifacts_error = None
    if api is not None and run_id:
        try:
            artifacts = api.list_run_artifacts(run_id)
        except Exception as exc:
            artifacts_error = f"artifact lookup failed: {type(exc).__name__}"
    else:
        artifacts_error = "GitHub API unavailable"
    details = []
    for job in failed:
        row = {"job": job, "suite": None, "command": None, "exitCode": None,
               "lastErrorLines": [], "note": None}
        parts = risk_job_parts(job)
        if parts is None:
            row["note"] = "not a behavior-suite shard job"
            details.append(row)
            continue
        if artifacts_error:
            row["note"] = artifacts_error
            details.append(row)
            continue
        shard, backend = parts
        name = f"{ci_reuse.EVIDENCE_ARTIFACT_PREFIX}{run_id}-{attempt}-{shard}-{backend}"
        try:
            evidence, _, _ = ci_reuse._artifact_json(
                api, artifacts, name, "ci-suite-evidence.json", run_id
            )
            failure = evidence.get("failure")
            if isinstance(failure, dict):
                row["suite"] = failure.get("suite")
                row["command"] = failure.get("command")
                row["exitCode"] = failure.get("exitCode")
                lines = failure.get("lastErrorLines")
                if isinstance(lines, list):
                    row["lastErrorLines"] = [str(line)[:500] for line in lines[-20:]]
            else:
                row["note"] = "evidence has no failure record"
        except Exception as exc:
            reason = exc.args[0] if getattr(exc, "args", None) else type(exc).__name__
            row["note"] = f"failure evidence unavailable: {reason}"
        details.append(row)
    return details


def failure_summary_lines(details: list[dict]) -> list[str]:
    if not details:
        return []
    lines = ["## Fast CI failure details", ""]
    for row in details:
        lines.append(f"### {row['job']} (failure)")
        lines.append(f"- suite: `{row.get('suite') or 'unknown'}`")
        lines.append(f"- command: `{row.get('command') or 'unknown'}`")
        if row.get("exitCode") is not None:
            lines.append(f"- exit code: `{row['exitCode']}`")
        last = row.get("lastErrorLines") or []
        if last:
            lines.append("- last error lines:")
            lines.append("```text")
            lines.extend(last[-20:])
            lines.append("```")
        if row.get("note"):
            lines.append(f"- details: {row['note']}")
        lines.append("")
    return lines


def validate(needs: dict, run_build: bool, docs_only: bool, main_ref: bool,
             risk_any: bool, has_postgres: bool, fixtures: list[str] | None = None,
             risk_jobs: list[str] | None = None, reuse: bool = False) -> list[str]:
    errors: list[str] = []
    fixtures = list(fixtures or [])
    risk_jobs = list(risk_jobs or [])
    plan_result = needs.get("plan", {}).get("result")
    if plan_result != "success":
        errors.append(f"plan={plan_result}")
    if reuse:
        if not main_ref:
            errors.append("reuse is only valid on main")
        if docs_only or not run_build:
            errors.append("reuse requires a building non-docs run")
        for name in ("native-root-build", "fresh-browser-build", "fresh-oci-build", "fast-smoke"):
            result = needs.get(name, {}).get("result")
            if result != "success":
                errors.append(f"reuse expected {name}=success, got {result}")
        for name in ("native-unit-tests", *FIXTURE_JOBS.values()):
            result = needs.get(name, {}).get("result")
            if result != "skipped":
                errors.append(f"reuse expected {name}=skipped, got {result}")
        for name, info in needs.items():
            if not name.startswith(RISK_JOB_PREFIX):
                continue
            result = info.get("result") if isinstance(info, dict) else None
            if result != "skipped":
                errors.append(f"reuse expected {name}=skipped, got {result}")
        return errors
    if not run_build:
        if docs_only:
            expected = "skipped"
            for name in (*FIXTURE_JOBS.values(), "native-root-build",
                         "native-unit-tests", "fresh-browser-build", "fresh-oci-build",
                         "fast-smoke"):
                result = needs.get(name, {}).get("result")
                if result != expected:
                    errors.append(f"docs-only expected {name}={expected}, got {result}")
            for name, info in needs.items():
                if name.startswith(RISK_JOB_PREFIX):
                    result = info.get("result") if isinstance(info, dict) else None
                    if result != expected:
                        errors.append(f"docs-only expected {name}={expected}, got {result}")
            return errors
        errors.append("plan did not authorize build")
        return errors
    required = ["native-root-build", "native-unit-tests", "fast-smoke"]
    if main_ref:
        required += ["fresh-browser-build", "fresh-oci-build"]
    for name in required:
        result = needs.get(name, {}).get("result")
        if result != "success":
            errors.append(f"{name}={result}")
    if not main_ref:
        for name in ("fresh-browser-build", "fresh-oci-build"):
            result = needs.get(name, {}).get("result")
            if result != "skipped":
                errors.append(f"non-main expected {name}=skipped, got {result}")
    expected_risk: set[str] = set()
    for key in risk_jobs:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*:(sqlite|postgres)", key):
            errors.append(f"invalid planned risk shard key {key!r}")
            continue
        job = risk_job_name(key)
        expected_risk.add(job)
        info = needs.get(job)
        if not isinstance(info, dict) or "result" not in info:
            errors.append(f"risk shard {job} missing from needs")
            continue
        result = info.get("result")
        if result != "success":
            errors.append(f"risk shard {job} required by plan but got {result}")
    if risk_any and not risk_jobs:
        errors.append("plan selected suites but no risk shard jobs")
    for name, info in needs.items():
        if not name.startswith(RISK_JOB_PREFIX) or name in expected_risk:
            continue
        result = info.get("result") if isinstance(info, dict) else None
        if result != "skipped":
            errors.append(f"unselected risk shard {name} expected skipped, got {result}")
    for fixture_id, job in FIXTURE_JOBS.items():
        result = needs.get(job, {}).get("result")
        if fixture_id in fixtures:
            if result != "success":
                errors.append(f"{job} required by plan but got {result}")
        elif result != "skipped":
            errors.append(f"fixture {fixture_id} not selected but {job}={result}")
    for fixture_id in fixtures:
        if fixture_id not in FIXTURE_JOBS:
            errors.append(f"no fixture build job for {fixture_id}")
    return errors


def load_reuse_decision(path: str) -> tuple[dict | None, str | None]:
    if not path:
        return None, "reuse decision file is not configured"
    try:
        value = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"reuse decision file unavailable: {type(exc).__name__}"
    if not isinstance(value, dict):
        return None, "reuse decision is not a JSON object"
    return value, None


def validate_reuse_decision(decision: dict | None, sha: str, baseline: str | None,
                            selected_suites: list[str], risk_jobs: list[str],
                            fixtures: list[str], plan_result: str) -> list[str]:
    errors: list[str] = []
    if plan_result != "success":
        errors.append(f"reuse plan={plan_result}")
    if not isinstance(decision, dict):
        errors.append("reuse decision missing or invalid")
        return errors
    if decision.get("reuse") is not True:
        errors.append(f"reuse decision is false: {decision.get('reason', 'unknown')}")
        return errors
    if not re.fullmatch(r"[0-9a-f]{40}", str(sha or "")):
        errors.append("reuse current SHA is invalid")
    if not re.fullmatch(r"[0-9a-f]{40}", str(baseline or "")):
        errors.append("reuse baseline is invalid")
    if decision.get("candidate") != sha:
        errors.append("reuse decision candidate does not match run SHA")
    if decision.get("baseline") != baseline:
        errors.append("reuse decision baseline does not match plan baseline")
    rid = decision.get("candidateRunId")
    if not isinstance(rid, int) or rid <= 0:
        errors.append("reuse decision candidate run id is invalid")
    if decision.get("candidateRunAttempt") != 1:
        errors.append("reuse decision candidate run attempt is not 1")
    if decision.get("selectedSuites") != selected_suites:
        errors.append("reuse decision selected suites mismatch")
    if decision.get("riskJobs") != risk_jobs:
        errors.append("reuse decision risk jobs mismatch")
    if decision.get("fixtures") != fixtures:
        errors.append("reuse decision fixtures mismatch")
    for key in ("planSha256", "metricsSha256", "candidateBinarySha256"):
        if not re.fullmatch(r"[0-9a-f]{64}", str(decision.get(key) or "")):
            errors.append(f"reuse decision {key} is invalid")
    artifacts = decision.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        errors.append("reuse decision has no artifact records")
    else:
        for row in artifacts:
            if (not isinstance(row, dict)
                    or not isinstance(row.get("id"), int)
                    or not isinstance(row.get("name"), str)
                    or not re.fullmatch(r"[0-9a-f]{64}", str(row.get("sha256") or ""))):
                errors.append("reuse decision artifact record is invalid")
                break
    return errors


def main() -> int:
    needs = json.loads(os.environ["NEEDS_JSON"])
    run_build = as_bool(os.environ.get("PLAN_RUN_BUILD", ""))
    docs_only = as_bool(os.environ.get("PLAN_DOCS_ONLY", ""))
    main_ref = as_bool(os.environ.get("MAIN_REF", ""))
    risk_any = as_bool(os.environ.get("PLAN_RISK_ANY", ""))
    has_postgres = as_bool(os.environ.get("PLAN_HAS_POSTGRES", ""))
    fixtures = [f for f in os.environ.get("PLAN_FIXTURES", "").split(",") if f]
    risk_jobs = [r for r in os.environ.get("PLAN_RISK_JOBS", "").split(",") if r]
    selected_suites = [s for s in os.environ.get("PLAN_SELECTED_SUITES", "").split(",") if s]
    reuse = as_bool(os.environ.get("PLAN_REUSE", ""))
    decision = None
    decision_error = None
    decision_path = os.environ.get("REUSE_DECISION_FILE", "")
    if reuse or decision_path:
        decision, decision_error = load_reuse_decision(decision_path)
    errors = validate(needs, run_build, docs_only, main_ref, risk_any, has_postgres, fixtures, risk_jobs, reuse)
    if reuse:
        if decision_error:
            errors.append(decision_error)
        else:
            errors.extend(validate_reuse_decision(
                decision, os.environ.get("GITHUB_SHA", ""),
                os.environ.get("PLAN_BASELINE") or None, selected_suites,
                risk_jobs, fixtures, needs.get("plan", {}).get("result"),
            ))
    elif isinstance(decision, dict) and decision.get("reuse") is True:
        errors.append("reuse decision true while plan output reuse is not true")
    raw_dispatch_inputs = os.environ.get("DISPATCH_INPUTS")
    dispatch_inputs = None
    if raw_dispatch_inputs is not None:
        try:
            parsed_inputs = json.loads(raw_dispatch_inputs) if raw_dispatch_inputs.strip() else {}
            dispatch_inputs = {} if parsed_inputs is None else parsed_inputs
        except Exception:
            dispatch_inputs = {"invalid": raw_dispatch_inputs[:200]}
    main_binary_sha = os.environ.get("BINARY_SHA") or None
    decision_record = None
    if isinstance(decision, dict):
        decision_record = dict(decision)
        decision_record["mainBinarySha256"] = main_binary_sha
    metrics = {
        "schemaVersion": 1,
        "workflow": os.environ["GITHUB_WORKFLOW"],
        "runId": int(os.environ["GITHUB_RUN_ID"]),
        "runAttempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
        "event": os.environ["GITHUB_EVENT_NAME"],
        "ref": os.environ["GITHUB_REF"],
        "sha": os.environ["GITHUB_SHA"],
        "dispatchInputs": dispatch_inputs,
        "runBuild": run_build,
        "docsOnly": docs_only,
        "mainRef": main_ref,
        "riskAny": risk_any,
        "hasPostgresSuites": has_postgres,
        "hasFixtures": as_bool(os.environ.get("PLAN_HAS_FIXTURES", "")),
        "fixtures": fixtures,
        "targetSchemaVersion": int(os.environ.get("PLAN_TARGET_SCHEMA") or 0),
        "selectedSuites": selected_suites,
        "riskJobs": risk_jobs,
        "unmappedFallback": as_bool(os.environ.get("PLAN_UNMAPPED_FALLBACK", "")),
        "binarySha256": os.environ.get("BINARY_SHA") or None,
        "rootArtifactId": os.environ.get("ROOT_ARTIFACT_ID") or None,
        "rootArtifactDigest": os.environ.get("ROOT_ARTIFACT_DIGEST") or None,
        "rootBundleSha256": os.environ.get("ROOT_BUNDLE_SHA") or None,
        "fallback": as_bool(os.environ.get("PLAN_FALLBACK", "")),
        "baseline": os.environ.get("PLAN_BASELINE") or None,
        "changedCount": int(os.environ.get("PLAN_CHANGED") or 0),
        "highRisk": as_bool(os.environ.get("PLAN_HIGH_RISK", "")),
        "fullOuterRecommended": as_bool(os.environ.get("PLAN_FULL_OUTER", "")),
        "nativeInputHash": os.environ.get("PLAN_NATIVE_HASH"),
        "webInputHash": os.environ.get("PLAN_WEB_HASH"),
        "cache": {
            "bloodPackages": os.environ.get("BLOOD_CACHE") or "miss/not-recorded",
            "playwright": os.environ.get("PLAYWRIGHT_CACHE") or "not-run",
            "pip": os.environ.get("PIP_CACHE") or "miss/not-recorded",
        },
        "jobResults": {k: v.get("result") for k, v in needs.items()},
        "reuse": {
            "used": bool(reuse and not errors),
            "candidateRunId": decision.get("candidateRunId") if isinstance(decision, dict) else None,
            "candidateRunAttempt": decision.get("candidateRunAttempt") if isinstance(decision, dict) else None,
            "reason": decision.get("reason") if isinstance(decision, dict) else decision_error,
            "binarySha256": {
                "candidate": decision.get("candidateBinarySha256") if isinstance(decision, dict) else None,
                "main": main_binary_sha,
            },
        },
        "reuseDecision": decision_record,
        "errors": errors,
        "result": "pass" if not errors else "blocked",
    }
    failure_details = collect_failure_details(needs)
    metrics["failureDetails"] = failure_details
    out = pathlib.Path(os.environ.get("RUNNER_TEMP", ".")) / "ci-fast-metrics.json"
    out.write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        lines = [
            "## Fast CI result",
            f"- result: `{metrics['result']}`; runBuild=`{metrics['runBuild']}` docsOnly=`{metrics['docsOnly']}` mainRef=`{metrics['mainRef']}`",
            f"- target schema version: `{metrics['targetSchemaVersion']}` (production baseline 10; approval gate ran in plan)",
            f"- selected behavior suites: `{', '.join(metrics['selectedSuites'])}` (unmappedFallback=`{metrics['unmappedFallback']}`, riskAny=`{metrics['riskAny']}`, postgresSuites=`{metrics['hasPostgresSuites']}`, fixtures=`{', '.join(metrics['fixtures']) or 'none'}`)",
            f"- risk shard jobs: `{', '.join(metrics['riskJobs']) or 'none'}`",
            f"- exact native artifact: `{metrics['rootArtifactId']}` digest=`{metrics['rootArtifactDigest']}` bundleSha256=`{metrics['rootBundleSha256']}` binarySha256=`{metrics['binarySha256']}`",
            f"- cache hit: bloodPackages=`{metrics['cache']['bloodPackages']}` playwright=`{metrics['cache']['playwright']}` pip=`{metrics['cache']['pip']}`",
            f"- job results: `{json.dumps(metrics['jobResults'], sort_keys=True)}`",
        ]
        reuse_info = metrics["reuse"]
        if reuse_info.get("used"):
            lines.append(
                f"- exact-SHA reuse: used candidateRunId=`{reuse_info.get('candidateRunId')}` "
                f"candidateRunAttempt=`{reuse_info.get('candidateRunAttempt')}`"
            )
            binary_info = reuse_info.get("binarySha256") or {}
            if binary_info.get("candidate") or binary_info.get("main"):
                lines.append(
                    f"- exact-SHA reuse binary sha256 (informational): "
                    f"candidate=`{binary_info.get('candidate') or 'unknown'}` "
                    f"main=`{binary_info.get('main') or 'unknown'}`"
                )
        else:
            lines.append(
                f"- exact-SHA reuse: not used: {reuse_info.get('reason') or 'no verified candidate result'}"
            )
        if errors:
            lines.append(f"- blockers: `{'; '.join(errors)}`")
        lines.extend(failure_summary_lines(failure_details))
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    print(json.dumps(metrics, sort_keys=True))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
        fh.write("failed=" + ("true" if errors else "false") + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
