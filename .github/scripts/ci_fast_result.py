#!/usr/bin/env python3
"""Validate fast CI job results and write metrics/summary for the result job."""
from __future__ import annotations

import json
import os
import pathlib
import re


def as_bool(value) -> bool:
    return str(value).strip().lower() == "true"


FIXTURE_JOBS = {
    "queue": "fixture-queue",
    "intake": "fixture-intake",
}
RISK_JOB_PREFIX = "fast-risk-"


def risk_job_name(key: str) -> str:
    shard, backend = key.rsplit(":", 1)
    return f"{RISK_JOB_PREFIX}{shard}-{backend}"


def validate(needs: dict, run_build: bool, docs_only: bool, main_ref: bool,
             risk_any: bool, has_postgres: bool, fixtures: list[str] | None = None,
             risk_jobs: list[str] | None = None) -> list[str]:
    errors: list[str] = []
    fixtures = list(fixtures or [])
    risk_jobs = list(risk_jobs or [])
    plan_result = needs.get("plan", {}).get("result")
    if plan_result != "success":
        errors.append(f"plan={plan_result}")
    if not run_build:
        if docs_only:
            expected = "skipped"
            for name in ("fixture-queue", "fixture-intake", "native-root-build",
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


def main() -> int:
    needs = json.loads(os.environ["NEEDS_JSON"])
    run_build = as_bool(os.environ.get("PLAN_RUN_BUILD", ""))
    docs_only = as_bool(os.environ.get("PLAN_DOCS_ONLY", ""))
    main_ref = as_bool(os.environ.get("MAIN_REF", ""))
    risk_any = as_bool(os.environ.get("PLAN_RISK_ANY", ""))
    has_postgres = as_bool(os.environ.get("PLAN_HAS_POSTGRES", ""))
    fixtures = [f for f in os.environ.get("PLAN_FIXTURES", "").split(",") if f]
    risk_jobs = [r for r in os.environ.get("PLAN_RISK_JOBS", "").split(",") if r]
    errors = validate(needs, run_build, docs_only, main_ref, risk_any, has_postgres, fixtures, risk_jobs)
    metrics = {
        "schemaVersion": 1,
        "workflow": os.environ["GITHUB_WORKFLOW"],
        "runId": int(os.environ["GITHUB_RUN_ID"]),
        "runAttempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
        "event": os.environ["GITHUB_EVENT_NAME"],
        "ref": os.environ["GITHUB_REF"],
        "sha": os.environ["GITHUB_SHA"],
        "runBuild": run_build,
        "docsOnly": docs_only,
        "mainRef": main_ref,
        "riskAny": risk_any,
        "hasPostgresSuites": has_postgres,
        "hasFixtures": as_bool(os.environ.get("PLAN_HAS_FIXTURES", "")),
        "fixtures": fixtures,
        "targetSchemaVersion": int(os.environ.get("PLAN_TARGET_SCHEMA") or 0),
        "selectedSuites": [s for s in os.environ.get("PLAN_SELECTED_SUITES", "").split(",") if s],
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
        "errors": errors,
        "result": "pass" if not errors else "blocked",
    }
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
        if errors:
            lines.append(f"- blockers: `{'; '.join(errors)}`")
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    print(json.dumps(metrics, sort_keys=True))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
        fh.write("failed=" + ("true" if errors else "false") + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
