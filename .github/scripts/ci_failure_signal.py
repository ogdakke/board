#!/usr/bin/env python3
"""Visible failure signal for Plasma CI: step summary + assigned triage issue.

Only job names, results, categorical gate blocker reasons, run URL and commit
SHA are published. No logs, tokens, credentials, payloads or private
configuration are included.

Outer formal-gate failures are classified against the documented known missing
evidence baseline. Known missing evidence updates one open issue in place
(never a new hourly issue); any other failed job, changed missing-slot set or
unexpected gate blocker opens/updates a separate regression signal.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

API_VERSION = "2022-11-28"
OUTER_WORKFLOW = "Plasma outer checks"
KNOWN_MISSING_SLOTS = frozenset({"f12", "f13", "f14", "replay"})
KNOWN_MISSING_CAPTURE_REASON = "required fresh release capture missing"
RERUN_REASON = "origin/main moved; rerun"
KNOWN_PRODUCT_QA_REASON = "mandatory product QA missing"


def api(method: str, url: str, token: str, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": "Bearer " + token,
        "X-GitHub-Api-Version": API_VERSION,
        "Content-Type": "application/json",
        "User-Agent": "plasma-ci-triage",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


def load_required_captures(path: str = "verification/fresh/policy.json") -> set[str]:
    try:
        policy = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        return set((policy.get("requiredCaptures") or {}).keys())
    except Exception:
        return set()


def classify_outer_failure(failed: list[str], verdict_path: str, required_captures: set[str]) -> dict:
    """Separate documented known missing evidence from a new regression."""
    other_failed = [name for name in failed if name != "formal-release-gate"]
    if other_failed:
        return {
            "classification": "regression",
            "reason": "non-formal outer job(s) failed: " + ", ".join(other_failed),
            "other_failed": other_failed,
            "missing_slots": [],
            "unexpected_blockers": [],
            "rerun_required": False,
        }
    if "formal-release-gate" not in failed:
        return {
            "classification": "regression",
            "reason": "outer failure without formal-release-gate in failed jobs",
            "other_failed": other_failed,
            "missing_slots": [],
            "unexpected_blockers": [],
            "rerun_required": False,
        }
    path = pathlib.Path(verdict_path) if verdict_path else pathlib.Path("")
    if not verdict_path or not path.is_file():
        return {
            "classification": "regression",
            "reason": "formal-release-gate failed but its verdict artifact is unavailable",
            "other_failed": [],
            "missing_slots": [],
            "unexpected_blockers": [],
            "rerun_required": False,
        }
    try:
        verdict = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {
            "classification": "regression",
            "reason": "formal-release-gate verdict is not valid JSON",
            "other_failed": [],
            "missing_slots": [],
            "unexpected_blockers": [],
            "rerun_required": False,
        }
    blockers = verdict.get("blockers") if isinstance(verdict, dict) else None
    if not isinstance(blockers, list) or not blockers:
        return {
            "classification": "regression",
            "reason": "formal-release-gate verdict has no blocker records",
            "other_failed": [],
            "missing_slots": [],
            "unexpected_blockers": [],
            "rerun_required": False,
        }
    missing_slots: set[str] = set()
    known_captures: list[str] = []
    product_qa_missing = False
    rerun_required = False
    unexpected: list[dict] = []
    for blocker in blockers:
        if not isinstance(blocker, dict):
            unexpected.append({"reason": "malformed blocker record"})
            continue
        reason = blocker.get("reason")
        slot = blocker.get("slot")
        case = blocker.get("case")
        if reason == "mandatory producer artifact missing" and slot in KNOWN_MISSING_SLOTS:
            missing_slots.add(slot)
        elif reason == KNOWN_PRODUCT_QA_REASON and slot == "product":
            product_qa_missing = True
        elif reason == KNOWN_MISSING_CAPTURE_REASON and case in required_captures:
            known_captures.append(case)
        elif reason == RERUN_REASON and slot == "candidate":
            rerun_required = True
        else:
            unexpected.append({
                "slot": slot,
                "case": case,
                "reason": str(reason)[:240],
            })
    missing_set_changed = missing_slots != set(KNOWN_MISSING_SLOTS)
    if missing_set_changed:
        unexpected.append({
            "slot": "missing-slot-set",
            "reason": "observed missing producer slots "
                      + (", ".join(sorted(missing_slots)) or "none")
                      + "; documented baseline is f12, f13, f14, replay",
        })
    if unexpected:
        return {
            "classification": "regression",
            "reason": "formal gate blockers differ from the known missing-evidence baseline",
            "other_failed": [],
            "missing_slots": sorted(missing_slots),
            "product_qa_missing": product_qa_missing,
            "known_capture_count": len(set(known_captures)),
            "unexpected_blockers": unexpected[:20],
            "rerun_required": rerun_required,
        }
    return {
        "classification": "known_missing_evidence",
        "reason": "only documented missing F12/F13/F14/replay evidence, the partial product QA set and missing captures remain",
        "other_failed": [],
        "missing_slots": sorted(missing_slots),
        "product_qa_missing": product_qa_missing,
        "known_capture_count": len(set(known_captures)),
        "unexpected_blockers": [],
        "rerun_required": rerun_required,
        "verificationVerdict": verdict.get("verificationVerdict"),
    }


def known_issue_body(args, result: dict, failed: list[str], run_url: str) -> str:
    lines = [
        "Workflow: " + args.workflow,
        "Latest run: " + run_url,
        "Candidate: " + args.sha,
        "Event: " + args.event,
        "Classification: known missing evidence (not a regression)",
        "Failed jobs: " + ", ".join(failed) + " (formal-release-gate stays visibly red while required evidence is absent)",
        "Missing producer slots: " + ", ".join(result["missing_slots"]),
        "Missing required capture cases: " + str(result.get("known_capture_count", 0))
        + " (F12 8 + F13 8 + F14 36; no F12/F13/F14 capture artifacts exist)",
        "Product QA coverage gap: fresh-product emits 5 of 21 policy requiredQa cases (16 missing)",
    ]
    if result.get("rerun_required"):
        lines.append("Rerun note: origin/main advanced during the run; a new run on current main is required.")
    lines += [
        "",
        "Root cause and required evidence: docs/ci/formal-gate.md",
        "F12 needs a same-S sqlite-release-service adapter/producer for 8 scenarios plus reviewed handlers; "
        "F13 needs the same for PostgreSQL; F14 has 24 registered replay handlers and 12 unsupported cases, "
        "with raw captures restricted to the private verification repository; replay needs reviewed handlers "
        "and same-run captures for every case. No fake artifact, skipped check or weakened gate is permitted.",
        "",
        "This issue is updated in place for hourly known-missing runs instead of opening duplicates. "
        "Any other failed job, changed missing-slot set or unexpected formal-gate blocker raises a separate regression signal.",
        "",
        "Required triage: identify root cause and fix at source; confirm whether any release from this commit reached production. "
        "If it did and safety is affected, stop further deploys and coordinate rollback with Sol (sole deploy writer); "
        "never perform an unreviewed migration or weaken a gate.",
        "Quarantine a confirmed flake only with an owner, expiry and visible status; the full matrix remains required on the hourly outer path and high-risk on-demand runs.",
    ]
    return "\n".join(lines)


def regression_body(args, result: dict, failed: list[str], run_url: str) -> str:
    lines = [
        "Workflow: " + args.workflow,
        "Run: " + run_url,
        "Commit: " + args.sha,
        "Event: " + args.event,
        "Classification: NEW REGRESSION / evidence-set change",
        "Failed jobs: " + (", ".join(failed) or "none"),
        "Reason: " + result.get("reason", "unknown"),
        "Observed missing producer slots: " + (", ".join(result.get("missing_slots") or []) or "none"),
    ]
    if result.get("unexpected_blockers"):
        lines.append("Unexpected blockers: " + json.dumps(result["unexpected_blockers"], sort_keys=True)[:2000])
    lines += [
        "",
        "Required triage: identify root cause and fix at source; confirm whether any release from this commit reached production. "
        "If it did and safety is affected, stop further deploys and coordinate rollback with Sol (sole deploy writer); "
        "never perform an unreviewed migration or weaken a gate.",
        "The known-missing formal-gate tracking issue remains open; this separate issue is the new signal requested for a changed failure set.",
    ]
    return "\n".join(lines)


def publish_issue(repo: str, token: str, kind: str, title: str, body: str, match) -> int:
    api_url = (os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
    base = f"{api_url}/repos/{repo}"
    issues = api("GET", f"{base}/issues?state=open&per_page=100", token)
    existing = next((i for i in issues if "pull_request" not in i and match(i)), None)
    if existing:
        api("PATCH", f"{base}/issues/{existing['number']}", token, {"body": body})
        print(f"ci_failure_signal: updated {kind} issue #{existing['number']}")
        return existing["number"]
    owner = repo.split("/", 1)[0]
    payload = {"title": title, "body": body, "assignees": [owner]}
    try:
        issue = api("POST", f"{base}/issues", token, payload)
    except urllib.error.HTTPError as error:
        if error.code not in (403, 422):
            raise
        payload.pop("assignees", None)
        issue = api("POST", f"{base}/issues", token, payload)
    print(f"ci_failure_signal: created {kind} issue #{issue.get('number')}")
    return issue.get("number")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--needs-json", default=os.environ.get("NEEDS_JSON", "{}"))
    parser.add_argument("--workflow", default=os.environ.get("WORKFLOW_NAME", "CI"))
    parser.add_argument("--run-id", default=os.environ.get("GITHUB_RUN_ID", ""))
    parser.add_argument("--sha", default=os.environ.get("GITHUB_SHA", ""))
    parser.add_argument("--event", default=os.environ.get("GITHUB_EVENT_NAME", ""))
    parser.add_argument("--verdict", default=os.environ.get("FORMAL_VERDICT", ""))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        needs = json.loads(args.needs_json)
    except Exception:
        needs = {}
    failed = sorted(
        name for name, info in needs.items()
        if isinstance(info, dict) and info.get("result") == "failure"
    )
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if not failed:
        print("ci_failure_signal: no failed jobs; nothing to publish")
        return 0
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    server = (os.environ.get("GITHUB_SERVER_URL") or "https://github.com").rstrip("/")
    run_url = f"{server}/{repo}/actions/runs/{args.run_id}"
    outer = args.workflow == OUTER_WORKFLOW
    if outer:
        result = classify_outer_failure(failed, args.verdict, load_required_captures())
        if result["classification"] == "known_missing_evidence":
            title = f"[ci-triage] Plasma outer checks failed for {args.sha[:12]}"
            body = known_issue_body(args, result, failed, run_url)
            match = lambda issue: str(issue.get("title", "")).startswith("[ci-triage] Plasma outer checks failed")
            kind = "known-missing"
        else:
            title = f"[ci-triage] Plasma outer checks regression for {args.sha[:12]}"
            body = regression_body(args, result, failed, run_url)
            match = lambda issue: str(issue.get("title", "")).startswith("[ci-triage] Plasma outer checks regression")
            kind = "regression"
        print(f"ci_failure_signal: failed jobs={failed} run={run_url}")
        print(f"ci_failure_signal: outer classification={result['classification']} reason={result['reason']}")
        if summary:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write(
                    "## CI failure triage\n\n"
                    f"- classification: `{result['classification']}`\n"
                    f"- reason: {result['reason']}\n"
                    f"- missing producer slots: `{', '.join(result.get('missing_slots') or []) or 'none'}`\n"
                    f"- run: {run_url}\n\n{body}\n"
                )
    else:
        title = f"[ci-triage] {args.workflow} failed for {args.sha[:12]}"
        lines = [
            f"Workflow: {args.workflow}",
            f"Run: {run_url}",
            f"Commit: {args.sha}",
            f"Event: {args.event}",
            f"Failed jobs: {', '.join(failed)}",
            "",
            "Required triage: identify root cause and fix at source; confirm whether any "
            "release from this commit reached production. If it did and safety is affected, "
            "stop further deploys and coordinate rollback with Sol (sole deploy writer); "
            "never perform an unreviewed migration or weaken a gate.",
            "Quarantine a confirmed flake only with an owner, expiry and visible status; "
            "the full matrix remains required on the hourly outer path and high-risk on-demand runs.",
        ]
        body = "\n".join(lines)
        match = lambda issue: issue.get("title") == title
        kind = "ci"
        if summary:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write(f"## CI failure triage\n\n{body}\n")
        print(f"ci_failure_signal: failed jobs={failed} run={run_url}")
    token = os.environ.get("GITHUB_TOKEN", "")
    allow_issues = os.environ.get("ALLOW_ISSUES", "true").strip().lower() == "true"
    if not allow_issues:
        print("ci_failure_signal: triage issues disabled for non-main branch; summary only")
        return 0
    if args.dry_run or not token or not repo:
        print("ci_failure_signal: dry-run or missing token; issue not published")
        return 0
    try:
        publish_issue(repo, token, kind, title, body, match)
    except Exception as error:
        print(f"ci_failure_signal: issue publish skipped: {type(error).__name__}: {error}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
