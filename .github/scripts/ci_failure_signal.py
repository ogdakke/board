#!/usr/bin/env python3
"""Visible failure signal for Plasma CI: step summary + assigned triage issue.

Only job names, results, run URL and commit SHA are published. No logs,
tokens, credentials, payloads or private configuration are included.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

API_VERSION = "2022-11-28"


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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--needs-json", default=os.environ.get("NEEDS_JSON", "{}"))
    parser.add_argument("--workflow", default=os.environ.get("WORKFLOW_NAME", "CI"))
    parser.add_argument("--run-id", default=os.environ.get("GITHUB_RUN_ID", ""))
    parser.add_argument("--sha", default=os.environ.get("GITHUB_SHA", ""))
    parser.add_argument("--event", default=os.environ.get("GITHUB_EVENT_NAME", ""))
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
    if not failed:
        print("ci_failure_signal: no failed jobs; nothing to publish")
        return 0
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    server = (os.environ.get("GITHUB_SERVER_URL") or "https://github.com").rstrip("/")
    run_url = f"{server}/{repo}/actions/runs/{args.run_id}"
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
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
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
    api_url = (os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
    base = f"{api_url}/repos/{repo}"
    try:
        issues = api("GET", f"{base}/issues?state=open&per_page=100", token)
        existing = next((i for i in issues if i.get("title") == title and "pull_request" not in i), None)
        if existing:
            api("POST", f"{base}/issues/{existing['number']}/comments", token, {"body": body})
            print(f"ci_failure_signal: updated issue #{existing['number']}")
            return 0
        owner = repo.split("/", 1)[0]
        payload = {"title": title, "body": body, "assignees": [owner]}
        try:
            issue = api("POST", f"{base}/issues", token, payload)
        except urllib.error.HTTPError as error:
            if error.code not in (403, 422):
                raise
            payload.pop("assignees", None)
            issue = api("POST", f"{base}/issues", token, payload)
        print(f"ci_failure_signal: created issue #{issue.get('number')}")
    except Exception as error:
        print(f"ci_failure_signal: issue publish skipped: {type(error).__name__}: {error}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
