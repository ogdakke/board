#!/usr/bin/env python3
"""Validate a candidate branch/head and dispatch Plasma checks on it.

This runs only in the tiny candidate-ci.yml workflow on main, using the
built-in GITHUB_TOKEN (actions: write, contents: read). Inputs come from
environment variables; no input is ever interpolated into a shell command.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request

BRANCH_RE = re.compile(r"^swarm/candidate-[a-z0-9-]+$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
API_VERSION = "2022-11-28"


class DispatchError(RuntimeError):
    pass


class GitHubApi:
    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token

    def request(self, method: str, path: str, payload=None, expected=(200,)):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": "Bearer " + self.token,
                "X-GitHub-Api-Version": API_VERSION,
                "User-Agent": "plasma-candidate-dispatch",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                status = response.status
                body = response.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            body = exc.read()
        except urllib.error.URLError as exc:
            raise DispatchError(f"{method} {path} failed: {type(exc).__name__}") from exc
        if status not in expected:
            detail = body.decode("utf-8", "replace").strip().replace("\n", " ")[:400]
            raise DispatchError(f"{method} {path} -> HTTP {status}: {detail}")
        if not body:
            return None
        try:
            return json.loads(body.decode("utf-8"))
        except ValueError as exc:
            raise DispatchError(f"{method} {path} returned invalid JSON") from exc


def validate_inputs(branch: str, sha: str) -> None:
    if not isinstance(branch, str) or BRANCH_RE.fullmatch(branch) is None:
        raise DispatchError("candidate branch must match ^swarm/candidate-[a-z0-9-]+$")
    if not isinstance(sha, str) or SHA_RE.fullmatch(sha) is None:
        raise DispatchError("candidate SHA must be a full 40-character lowercase hex commit")


def dispatch_candidate(api: GitHubApi, repo: str, branch: str, sha: str) -> None:
    validate_inputs(branch, sha)
    if not repo or "/" not in repo:
        raise DispatchError("GITHUB_REPOSITORY is required")
    ref = api.request("GET", f"/repos/{repo}/git/ref/heads/{branch}")
    head = ref.get("object", {}).get("sha") if isinstance(ref, dict) else None
    if head != sha:
        raise DispatchError(f"branch {branch} head {head or 'unknown'} does not equal requested SHA {sha}")
    api.request(
        "POST",
        f"/repos/{repo}/actions/workflows/ci.yml/dispatches",
        {"ref": branch, "inputs": {"formal_release_gate": "false"}},
        expected=(204,),
    )


def main() -> int:
    branch = os.environ.get("CANDIDATE_BRANCH", "")
    sha = os.environ.get("CANDIDATE_SHA", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN", "")
    api_url = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    if not token:
        print("candidate dispatch refused: GITHUB_TOKEN is missing", file=sys.stderr)
        return 1
    try:
        api = GitHubApi(api_url, token)
        dispatch_candidate(api, repo, branch, sha)
    except DispatchError as exc:
        print(f"candidate dispatch refused: {exc}", file=sys.stderr)
        return 1
    print(f"dispatched ci.yml on {branch} at {sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
