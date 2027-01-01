#!/usr/bin/env python3
"""Run path-selected behavior suites from the small .github/ci/suites.json table."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import subprocess
import sys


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


def command_key(argv: list[str]) -> tuple[str, ...]:
    """Normalize argv for dedupe, ignoring --out output paths only."""
    out: list[str] = []
    skip = False
    for value in argv:
        if skip:
            skip = False
            continue
        if value == "--out":
            out.append(value)
            skip = True
            continue
        out.append(value)
    return tuple(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", type=pathlib.Path, required=True)
    parser.add_argument("--table", type=pathlib.Path, default=pathlib.Path(".github/ci/suites.json"))
    parser.add_argument("--backend", choices=["sqlite", "postgres"], required=True)
    parser.add_argument("--root", type=pathlib.Path, default=pathlib.Path("."))
    parser.add_argument("--binary", type=pathlib.Path, required=True)
    parser.add_argument("--venv", type=pathlib.Path, required=True)
    parser.add_argument("--scratch", type=pathlib.Path, required=True)
    parser.add_argument("--pg-native", default="/bin/false")
    parser.add_argument("--weed", default="/bin/false")
    parser.add_argument("--libpq-include", default="/usr/include/postgresql")
    parser.add_argument("--libpq-so", default="/bin/false")
    parser.add_argument("--binary-sha256", default="")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    plan = json.loads(args.plan.read_text())
    selected = plan.get("selectedSuites", [])
    table_path = args.table if args.table.is_absolute() else root / args.table
    table = json.loads(table_path.read_text())
    suites = {row["id"]: row for row in table["suites"]}

    venv_python = str(args.venv / "bin" / "python")
    binary_sha = args.binary_sha256
    if not binary_sha and args.binary.is_file():
        binary_sha = hashlib.sha256(args.binary.read_bytes()).hexdigest()
    mapping = {
        "python": sys.executable,
        "venv_python": venv_python,
        "binary": str(args.binary.resolve()),
        "repo": str(root),
        "revision": os.environ.get("GITHUB_SHA", ""),
        "scratch": str(args.scratch.resolve()),
        "venv": str(args.venv.resolve()),
        "pg_native": args.pg_native,
        "weed": args.weed,
        "libpq_include": args.libpq_include,
        "libpq_so": args.libpq_so,
        "binary_sha256": binary_sha,
    }
    lines = [
        "## Selected behavior suites",
        f"- backend: `{args.backend}`",
        f"- selected suites: `{', '.join(selected) if selected else 'none'}`",
        f"- unmapped source fallback: `{plan.get('unmappedFallback', False)}`",
        "",
    ]
    ran = 0
    skipped = 0
    failed = 0
    seen: dict[tuple[str, ...], str] = {}
    base_env = dict(os.environ)
    base_env.pop("GITHUB_TOKEN", None)
    base_env["PYTHONDONTWRITEBYTECODE"] = "1"
    for suite_id in selected:
        suite = suites.get(suite_id)
        if suite is None:
            lines.append(f"- BLOCKED unknown suite id `{suite_id}`")
            failed += 1
            continue
        commands = suite.get(args.backend) or []
        if not commands:
            lines.append(f"- skip `{suite_id}` on `{args.backend}` (no backend command)")
            continue
        for index, command in enumerate(commands, 1):
            spec = command if isinstance(command, dict) else {"argv": command}
            if spec.get("if_file"):
                target = root / spec["if_file"]
                if not target.is_file():
                    lines.append(
                        f"- skip `{suite_id}` [{args.backend} {index}] missing optional lane test `{spec['if_file']}`"
                    )
                    print(f"SKIP suite={suite_id} backend={args.backend} missing={spec['if_file']}")
                    skipped += 1
                    continue
            argv = substitute(spec["argv"], mapping)
            key = command_key([str(v) for v in argv])
            if key in seen:
                lines.append(f"- dedupe `{suite_id}` [{args.backend} {index}] identical command already run by `{seen[key]}`")
                print(f"DEDUPE suite={suite_id} backend={args.backend} matches={seen[key]}")
                skipped += 1
                continue
            seen[key] = suite_id
            env = dict(base_env)
            env.update(substitute(spec.get("env") or {}, mapping))
            label = " ".join(argv)
            print(f"RUN suite={suite_id} backend={args.backend} cmd={label}", flush=True)
            result = subprocess.run(argv, cwd=root, env=env)
            if result.returncode != 0:
                failed += 1
                lines.append(f"- FAIL `{suite_id}` [{args.backend} {index}] exit={result.returncode}: `{label}`")
                print(f"FAIL suite={suite_id} exit={result.returncode}")
                break
            ran += 1
            lines.append(f"- PASS `{suite_id}` [{args.backend} {index}]: `{label}`")
    lines.append(f"- totals: ran={ran} skipped={skipped} failed={failed}")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
