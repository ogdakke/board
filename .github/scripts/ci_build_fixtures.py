#!/usr/bin/env python3
"""Build one path-selected native test fixture once for fast CI lanes.

Fixture definitions live in `.github/ci/suites.json` under `fixtures`. Each
fixture is built by at most one job per run and reused by the SQLite and
PostgreSQL behavior jobs through an immutable same-run artifact.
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

PLACEHOLDER = re.compile(r"\{[a-z0-9_]+\}")


def substitute(value, mapping):
    if isinstance(value, str):
        for key, replacement in mapping.items():
            value = value.replace("{" + key + "}", str(replacement))
        return value
    if isinstance(value, list):
        return [substitute(v, mapping) for v in value]
    if isinstance(value, dict):
        return {k: substitute(v, mapping) for k, v in value.items()}
    return value


def unresolved(value) -> list[str]:
    if isinstance(value, str):
        return PLACEHOLDER.findall(value)
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            out.extend(unresolved(item))
        return out
    if isinstance(value, dict):
        out: list[str] = []
        for item in value.values():
            out.extend(unresolved(item))
        return out
    return []


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_fixture(root: pathlib.Path, table: dict, plan: dict, fixture_id: str,
                  out: pathlib.Path) -> dict:
    active = plan.get("fixtures") or []
    if fixture_id not in active:
        raise RuntimeError(
            f"fixture {fixture_id!r} is not active in plan fixtures {active!r}"
        )
    matches = [row for row in table.get("fixtures", []) if row.get("id") == fixture_id]
    if len(matches) != 1:
        raise RuntimeError(f"fixture {fixture_id!r} must have exactly one table row")
    spec = matches[0]
    if spec.get("suite") not in set(plan.get("selectedSuites") or []):
        raise RuntimeError(
            f"fixture {fixture_id!r} suite {spec.get('suite')!r} was not selected"
        )
    out.mkdir(parents=True, exist_ok=True)
    mapping = {
        "repo": str(root.resolve()),
        "fixture_out": str(out.resolve()),
    }
    argv = substitute(spec["argv"], mapping)
    fixture_env = substitute(spec.get("env") or {}, mapping)
    env = dict(os.environ)
    env.update(fixture_env)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    left = unresolved(argv) + unresolved(fixture_env)
    if left:
        raise RuntimeError(f"unresolved fixture placeholders: {sorted(set(left))}")
    print(f"BUILD fixture={fixture_id} cmd={' '.join(map(str, argv))}", flush=True)
    result = subprocess.run([str(v) for v in argv], cwd=root, env=env)
    if result.returncode != 0:
        raise RuntimeError(
            f"fixture {fixture_id!r} build failed with exit {result.returncode}"
        )
    outputs = spec.get("outputs") or {}
    if not outputs:
        raise RuntimeError(f"fixture {fixture_id!r} has no declared outputs")
    files = {}
    entries = {}
    for field, rel in outputs.items():
        target = out / rel
        if not target.is_file():
            raise RuntimeError(f"fixture {fixture_id!r} missing output {field}={rel}")
        files[field] = rel
        entries[field] = rel
    digest = sha256_file(out / files["binary"])
    entry = {"binary": files["binary"], "helper": files["helper"]}
    for field, rel in files.items():
        if field not in ("binary", "helper"):
            entry[field] = rel
    for field, rel in files.items():
        entry[f"{field}Sha256"] = sha256_file(out / rel)
    manifest = {
        "schemaVersion": 1,
        "candidate": plan.get("candidate"),
        "fixture": fixture_id,
        "suite": spec.get("suite"),
        "files": files,
        "fixtures": {fixture_id: entry},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(f"fixture {fixture_id} ready binarySha256={digest}", flush=True)
    return manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path("."))
    parser.add_argument("--plan", type=pathlib.Path, required=True)
    parser.add_argument("--table", type=pathlib.Path, default=pathlib.Path(".github/ci/suites.json"))
    parser.add_argument("--fixture", required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    table_path = args.table if args.table.is_absolute() else root / args.table
    table = json.loads(table_path.read_text())
    plan = json.loads(args.plan.read_text())
    try:
        build_fixture(root, table, plan, args.fixture, args.out.resolve())
    except Exception as exc:
        print(f"fixture build failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
