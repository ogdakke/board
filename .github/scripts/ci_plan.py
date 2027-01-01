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

RISK_PATTERNS = {
    "auth": [
        r"^src/auth/",
        r"^src/api/admin/",
        r"^src/api/plasma/plasma\.blood$",
        r"^src/db/(?:sqlite|postgres)/board_grant_schema\.blood$",
        r"^src/contracts/auth/",
        r"^tests/coordinator/mcp_oauth_root\.py$",
        r"^tests/a[0-9]/",
    ],
    "migration": [
        r"^src/db/",
        r"^src/contracts/db/",
        r"^src/contracts/runtime/",
        r"^src/runtime/config\.blood$",
        r"^tests/coordinator/migrate_cli\.py$",
        r"^tests/d[0-9]/",
    ],
    "protocol": [
        r"^src/events/",
        r"^src/contracts/events/",
        r"^src/mcp/",
        r"^src/contracts/mcp/",
        r"^src/api/plasma/routes",
        r"^src/api/plasma/plasma\.blood$",
        r"^src/runtime/http/",
        r"^tests/coordinator/live_web\.py$",
    ],
    "web": [
        r"^web/",
        r"^design/",
        r"^tests/ui/",
        r"^tests/coordinator/live_web\.py$",
    ],
    "cli": [
        r"^src/cli/",
        r"^src/mcp/tools/",
        r"^tests/coordinator/(?:native_cli|config_cli|migrate_cli|u4_cli)\.py$",
        r"^tests/gauge/cli_",
    ],
    "data_safety": [
        r"^src/attachments/",
        r"^src/storage/",
        r"^src/schemas/",
        r"^src/contracts/blob/",
        r"^deploy/oci/",
        r"^tests/c5/",
        r"^tests/s3/",
        r"^tests/d1/",
    ],
}
HIGH_RISK = ("auth", "migration", "protocol", "data_safety")


def is_provably_docs_only(path: str) -> bool:
    if path in ROOT_DOCS:
        return True
    return DOCS_MD.fullmatch(path) is not None and not path.startswith("skills/")


def classify_paths(paths: list[str]) -> dict:
    risks = {name: [] for name in RISK_PATTERNS}
    for path in paths:
        if is_provably_docs_only(path):
            continue
        for name, patterns in RISK_PATTERNS.items():
            if any(re.search(pattern, path) for pattern in patterns):
                risks[name].append(path)
    risks["high_risk"] = sorted({p for name in HIGH_RISK for p in risks[name]})
    return risks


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


def build_plan(root: pathlib.Path, candidate: str, baseline: str | None, fallback_reason: str | None = None) -> dict:
    changed: list[str] = []
    if baseline:
        try:
            changed = changed_files(root, baseline)
        except Exception as exc:
            fallback_reason = f"diff unavailable: {type(exc).__name__}"
            baseline = None
    fallback = baseline is None
    if fallback:
        risks = {name: ["<fallback: unknown cumulative impact>"] for name in RISK_PATTERNS}
        risks["high_risk"] = ["<fallback: unknown cumulative impact>"]
    else:
        risks = classify_paths(changed)
    docs_only = bool(baseline and changed and all(is_provably_docs_only(p) for p in changed))
    run_build = not docs_only
    if fallback:
        run_build = True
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
        "risks": risks,
        "riskAuth": bool(risks["auth"]),
        "riskMigration": bool(risks["migration"]),
        "riskProtocol": bool(risks["protocol"]),
        "riskWeb": bool(risks["web"]),
        "riskCli": bool(risks["cli"]),
        "riskData": bool(risks["data_safety"]),
        "highRisk": bool(risks["high_risk"]),
        "fullOuterRecommended": bool(fallback or risks["high_risk"]),
        "nativeInputHash": digest_inputs(root, native_input_path),
        "webInputHash": digest_inputs(root, web_input_path),
        "rules": "explicit-docs-md-allowlist-v1; cumulative-from-trusted-successful-main-ancestor; conservative-fallback",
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
        f"risk_any={'true' if any(plan[k] for k in ('riskAuth','riskMigration','riskProtocol','riskWeb','riskCli','riskData')) else 'false'}",
        f"high_risk={truth('highRisk')}",
        f"full_outer_recommended={truth('fullOuterRecommended')}",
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
