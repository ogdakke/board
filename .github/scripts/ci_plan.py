#!/usr/bin/env python3
"""Trusted cumulative impact plan for Plasma fast/outer CI.

The plan compares the exact candidate checkout against the newest successful
main workflow run whose commit is an ancestor of the candidate. If no such
verified baseline is available, or the API/history is unavailable, it fails
conservatively: build and all changed-risk test flags are enabled.

Only explicit documentation paths are skipped. Source, skills, JSON fixtures,
workflow/toolchain files, generated assets and tests are always product/build
relevant; comment-only changes are conservatively treated as code.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW_REF = "ci.yml"
API_VERSION = "2022-11-28"

# Explicit allowlist: markdown documentation under docs/ and named root
# contributor/decision documents. Never skills/, JSON, workflow/toolchain,
# source pins, embedded/generated assets or tests.
ROOT_DOCS = frozenset({"README.md", "parity.md", "swarm.md", "verification.md", "AGENTS.md", "CONTRIBUTING.md"})
DOCS_MD = re.compile(r"^docs/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.md$")

RISK_FLAGS = {
    "auth": "riskAuth",
    "migration": "riskMigration",
    "protocol": "riskProtocol",
    "web": "riskWeb",
    "cli": "riskCli",
    "data_safety": "riskData",
}
DEFAULT_TABLE = ROOT / ".github/ci/suites.json"


def load_suites(root: pathlib.Path = ROOT) -> dict:
    path = root / ".github/ci/suites.json"
    return json.loads(path.read_text(encoding="utf-8"))


def select_suites(paths: list[str], table: dict) -> tuple[list[str], list[str]]:
    selected: set[str] = set()
    unmapped: list[str] = []
    for path in paths:
        if is_provably_docs_only(path):
            continue
        matched = False
        for suite in table["suites"]:
            if any(re.search(pattern, path) for pattern in suite.get("paths", [])):
                selected.add(suite["id"])
                matched = True
        if not matched:
            unmapped.append(path)
    if unmapped:
        selected = {suite["id"] for suite in table["suites"]}
    return sorted(selected), sorted(set(unmapped))


def classify_paths(paths: list[str], table: dict | None = None) -> dict:
    table = table or load_suites()
    selected, unmapped = select_suites(paths, table)
    flags = {
        flag
        for suite in table["suites"]
        if suite["id"] in selected
        for flag in suite.get("flags", [])
    }
    if unmapped:
        flags |= set(RISK_FLAGS)
    high_risk = bool(unmapped) or any(
        bool(suite.get("highRisk"))
        for suite in table["suites"]
        if suite["id"] in selected
    )
    has_pg = any(
        bool(suite.get("postgres"))
        for suite in table["suites"]
        if suite["id"] in selected
    )
    return {
        "selectedSuites": selected,
        "unmapped": unmapped,
        "unmappedFallback": bool(unmapped),
        "flags": sorted(flags),
        "highRisk": high_risk,
        "hasPostgresSuites": has_pg,
    }


def is_provably_docs_only(path: str) -> bool:
    if path in ROOT_DOCS:
        return True
    return DOCS_MD.fullmatch(path) is not None and not path.startswith("skills/")


def active_fixtures(root: pathlib.Path, selected: list[str], table: dict) -> list[dict]:
    selected_set = set(selected)
    active = []
    for fixture in table.get("fixtures", []):
        if fixture.get("suite") not in selected_set:
            continue
        rel = fixture.get("if_file")
        if not rel or not (root / rel).is_file():
            continue
        active.append(fixture)
    return active


def active_risk_jobs(selected: list[str], table: dict) -> list[str]:
    by_id = {suite["id"]: suite for suite in table["suites"]}
    jobs: set[str] = set()
    for suite_id in selected:
        suite = by_id.get(suite_id)
        if suite is None:
            raise ValueError(f"unknown selected suite id: {suite_id}")
        shard = suite.get("shard")
        if not isinstance(shard, str) or re.fullmatch(r"[a-z0-9][a-z0-9-]*", shard) is None:
            raise ValueError(f"suite {suite_id} missing valid shard")
        for backend in ("sqlite", "postgres"):
            if suite.get(backend):
                jobs.add(f"{shard}:{backend}")
    return sorted(jobs)


def run_git(root: pathlib.Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def is_ancestor(root: pathlib.Path, baseline: str, candidate: str) -> bool:
    proc = subprocess.run(
        ["git", "-C", str(root), "merge-base", "--is-ancestor", baseline, candidate],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return proc.returncode == 0


def changed_files(root: pathlib.Path, baseline: str | None) -> list[str]:
    if not baseline:
        return []
    raw = subprocess.check_output(
        ["git", "-C", str(root), "diff", "--name-only", "-z", f"{baseline}..HEAD"]
    )
    return sorted(p.decode("utf-8", "surrogateescape") for p in raw.split(b"\0") if p)


def digest_inputs(root: pathlib.Path, include) -> str:
    """Content digest of complete tracked build inputs (paths + exact bytes)."""
    raw = subprocess.check_output(["git", "-C", str(root), "ls-files", "-z"])
    paths = sorted(p.decode("utf-8", "surrogateescape") for p in raw.split(b"\0") if p)
    h = hashlib.sha256()
    for path in paths:
        if not include(path):
            continue
        full = root / path
        if not full.is_file() or full.is_symlink():
            continue
        h.update(path.encode("utf-8", "surrogateescape"))
        h.update(b"\0")
        with full.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        h.update(b"\n")
    return h.hexdigest()


def native_input_path(path: str) -> bool:
    return path in ("package.blood", "package.lock") or path.startswith(("src/", "toolchain/", "skills/"))


def web_input_path(path: str) -> bool:
    return path.startswith(("web/", "design/"))


def _request_json(url: str, token: str) -> dict:
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": "Bearer " + token,
        "X-GitHub-Api-Version": API_VERSION,
        "User-Agent": "plasma-ci-plan",
    })
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def find_trusted_baseline(repo: str, token: str, api_url: str, candidate: str,
                          root: pathlib.Path, fetch=None) -> str | None:
    if not repo or not token:
        return None
    if fetch is None:
        def fetch(url: str) -> dict:
            return _request_json(url, token)
    url = f"{api_url.rstrip('/')}/repos/{repo}/actions/workflows/{WORKFLOW_REF}/runs?branch=main&status=success&per_page=50"
    data = fetch(url)
    runs = data.get("workflow_runs", []) if isinstance(data, dict) else []
    for run in runs:
        sha = run.get("head_sha")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            continue
        if sha == candidate or run.get("conclusion") != "success" or run.get("head_branch") != "main":
            continue
        try:
            if is_ancestor(root, sha, candidate):
                return sha
        except Exception:
            continue
    return None


def build_plan(root: pathlib.Path, candidate: str, baseline: str | None,
               fallback_reason: str | None = None, table: dict | None = None) -> dict:
    table = table or load_suites()
    changed: list[str] = []
    if baseline:
        try:
            changed = changed_files(root, baseline)
        except Exception as exc:
            fallback_reason = f"diff unavailable: {type(exc).__name__}"
            baseline = None
    fallback = baseline is None
    if fallback:
        classification = {
            "selectedSuites": sorted(suite["id"] for suite in table["suites"]),
            "unmapped": ["<fallback: unknown cumulative impact>"],
            "unmappedFallback": True,
            "flags": sorted(RISK_FLAGS),
            "highRisk": True,
            "hasPostgresSuites": True,
        }
    else:
        classification = classify_paths(changed, table)
    docs_only = bool(baseline and changed and all(is_provably_docs_only(p) for p in changed))
    # Docs-only push/PR commits are skipped by the explicit workflow paths-ignore.
    # Any run that reaches this planner always builds and uploads the exact image.
    run_build = True
    flags = set(classification["flags"])
    selected = classification["selectedSuites"]
    risk_jobs = active_risk_jobs(selected, table)
    plan = {
        "schemaVersion": 1,
        "candidate": candidate,
        "baseline": baseline,
        "fallback": fallback,
        "fallbackReason": fallback_reason or (None if baseline else "no trusted successful main ancestor run"),
        "docsOnly": docs_only,
        "runBuild": run_build,
        "changedCount": len(changed),
        "changedFiles": changed[:200],
        "selectedSuites": selected,
        "riskJobs": risk_jobs,
        "unmapped": classification["unmapped"],
        "unmappedFallback": classification["unmappedFallback"],
        "flags": sorted(flags),
        "riskAuth": "auth" in flags,
        "riskMigration": "migration" in flags,
        "riskProtocol": "protocol" in flags,
        "riskWeb": "web" in flags,
        "riskCli": "cli" in flags,
        "riskData": "data_safety" in flags,
        "riskAny": bool(selected),
        "highRisk": bool(classification["highRisk"] or fallback),
        "fullOuterRecommended": bool(fallback or classification["highRisk"]),
        "hasPostgresSuites": bool(classification["hasPostgresSuites"] or fallback),
        "fixtures": [f["id"] for f in active_fixtures(root, selected, table)],
        "hasFixtures": bool(active_fixtures(root, selected, table)),
        "nativeInputHash": digest_inputs(root, native_input_path),
        "webInputHash": digest_inputs(root, web_input_path),
        "rules": "explicit-docs-md-allowlist-v1; cumulative-from-trusted-successful-main-ancestor; suites-table-v1; unmapped-source-all-risks; conservative-fallback",
    }
    return plan


def plan_outputs(plan: dict) -> list[str]:
    truth = lambda key: "true" if plan[key] else "false"
    return [
        f"run_build={truth('runBuild')}",
        f"docs_only={truth('docsOnly')}",
        f"fallback={truth('fallback')}",
        f"risk_auth={truth('riskAuth')}",
        f"risk_migration={truth('riskMigration')}",
        f"risk_protocol={truth('riskProtocol')}",
        f"risk_web={truth('riskWeb')}",
        f"risk_cli={truth('riskCli')}",
        f"risk_data={truth('riskData')}",
        f"risk_any={truth('riskAny')}",
        f"high_risk={truth('highRisk')}",
        f"full_outer_recommended={truth('fullOuterRecommended')}",
        f"has_postgres_suites={truth('hasPostgresSuites')}",
        f"has_fixtures={truth('hasFixtures')}",
        f"fixtures={','.join(plan['fixtures'])}",
        f"selected_suites={','.join(plan['selectedSuites'])}",
        f"risk_jobs={','.join(plan['riskJobs'])}",
        f"unmapped_count={len(plan['unmapped'])}",
        f"unmapped_fallback={truth('unmappedFallback')}",
        f"baseline={plan['baseline'] or ''}",
        f"changed_count={plan['changedCount']}",
        f"native_input_hash={plan['nativeInputHash']}",
        f"web_input_hash={plan['webInputHash']}",
    ]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=pathlib.Path, default=ROOT)
    parser.add_argument("--out", type=pathlib.Path, default=pathlib.Path("ci-plan.json"))
    parser.add_argument("--baseline", help="explicit baseline SHA for local verification; skips API lookup")
    parser.add_argument("--api-url", default=os.environ.get("GITHUB_API_URL", "https://api.github.com"))
    args = parser.parse_args(argv)
    root = args.root.resolve()
    candidate = run_git(root, "rev-parse", "HEAD")
    fallback_reason = None
    baseline = args.baseline or None
    if not baseline:
        try:
            baseline = find_trusted_baseline(
                os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", ""),
                args.api_url, candidate, root,
            )
        except Exception as exc:
            baseline = None
            fallback_reason = f"baseline lookup failed: {type(exc).__name__}"
        if baseline is None and fallback_reason is None:
            fallback_reason = "no trusted successful main ancestor run"
    plan = build_plan(root, candidate, baseline, fallback_reason)
    args.out.write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n")
    print("\n".join(plan_outputs(plan)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
