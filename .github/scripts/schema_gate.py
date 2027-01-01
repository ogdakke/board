#!/usr/bin/env python3
"""Fail-closed target schema version check for the fast CI path.

Production is on schema 10. Any different target schema version requires an
explicit repository approval marker at deploy/schema-approval.json naming the
exact target version. The target is parsed from both SQLite and PostgreSQL
migration manifests and must agree.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
PRODUCTION_SCHEMA_VERSION = 10
MARKER_PATH = "deploy/schema-approval.json"
MANIFESTS = (
    "src/db/migrate/migrate.blood",
    "src/db/migrate/postgres/runner.blood",
)
VERSION_RE = re.compile(r"\bversion\s*:\s*([0-9]+)\b")


def parse_target(root: pathlib.Path) -> tuple[int, dict[str, int]]:
    found: dict[str, int] = {}
    for rel in MANIFESTS:
        text = (root / rel).read_text(encoding="utf-8")
        versions = sorted({int(m.group(1)) for m in VERSION_RE.finditer(text)})
        if not versions:
            raise ValueError(f"no migration versions found in {rel}")
        if versions != list(range(1, versions[-1] + 1)):
            raise ValueError(f"migration versions are not contiguous in {rel}: {versions}")
        found[rel] = versions[-1]
    if len(set(found.values())) != 1:
        raise ValueError("SQLite/PostgreSQL target migration versions disagree: " + json.dumps(found, sort_keys=True))
    return next(iter(found.values())), found


def marker_approved(root: pathlib.Path, target: int) -> tuple[bool, str]:
    path = root / MARKER_PATH
    if not path.is_file() or path.is_symlink():
        return False, f"missing explicit approval marker {MARKER_PATH}"
    try:
        row = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, f"invalid approval marker JSON: {type(exc).__name__}"
    if not isinstance(row, dict):
        return False, "approval marker must be a JSON object"
    if row.get("targetSchemaVersion") != target:
        return False, f"approval marker targetSchemaVersion={row.get('targetSchemaVersion')!r} does not equal target {target}"
    for field in ("approvedBy", "reason"):
        if not isinstance(row.get(field), str) or not row[field].strip():
            return False, f"approval marker missing non-empty {field}"
    return True, f"approved by {row['approvedBy']}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=pathlib.Path, default=ROOT)
    parser.add_argument("--production-schema", type=int, default=PRODUCTION_SCHEMA_VERSION)
    args = parser.parse_args(argv)
    lines = []
    try:
        target, manifests = parse_target(args.root.resolve())
        changed = target != args.production_schema
        approved = True
        detail = "production baseline (no change)"
        if changed:
            approved, detail = marker_approved(args.root.resolve(), target)
        lines = [
            "## Schema approval gate",
            f"- target schema version: `{target}`",
            f"- production schema version: `{args.production_schema}`",
            f"- manifests: `{json.dumps(manifests, sort_keys=True)}`",
            f"- schema changed: `{changed}`; approved: `{approved}` ({detail})",
        ]
        print(f"TARGET_SCHEMA_VERSION={target}")
        print(f"PRODUCTION_SCHEMA_VERSION={args.production_schema}")
        print(f"SCHEMA_CHANGED={'true' if changed else 'false'}")
        print(f"SCHEMA_APPROVED={'true' if approved else 'false'}")
        if changed and not approved:
            print(f"Schema gate refused target schema {target}: production is {args.production_schema}; {detail}")
            raise SystemExit(1)
        if changed:
            print("Schema change has explicit repository approval marker")
        else:
            print("Schema target equals approved production schema")
        out = __import__("os").environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a", encoding="utf-8") as fh:
                fh.write(f"schema_target={target}\n")
                fh.write(f"schema_changed={'true' if changed else 'false'}\n")
                fh.write(f"schema_approved={'true' if approved else 'false'}\n")
        return 0
    except SystemExit:
        raise
    except Exception as exc:
        lines = ["## Schema approval gate", f"- refused: `{type(exc).__name__}: {exc}`"]
        print(f"Schema gate refused: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        summary_path = __import__("os").environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            with open(summary_path, "a", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
