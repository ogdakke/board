#!/usr/bin/env python3
"""Run deterministic hosted gates shared by ci.yml and local ci-preflight."""
from __future__ import annotations

import argparse
import os
import pathlib
import re
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]

LDD_CHECK = (
    "import os, pathlib, subprocess, sys\n"
    "artifact = pathlib.Path(sys.argv[1]).resolve()\n"
    "env = dict(os.environ)\n"
    "env['LD_LIBRARY_PATH'] = str(artifact)\n"
    "linked = subprocess.run(['ldd', str(artifact / 'plasma')], env=env,\n"
    "    capture_output=True, text=True)\n"
    "if linked.returncode != 0:\n"
    "    print(linked.stderr or linked.stdout or 'ldd failed', file=sys.stderr)\n"
    "    raise SystemExit(linked.returncode or 1)\n"
    "expected = str(artifact / 'libpq.so.5')\n"
    "lines = linked.stdout.splitlines()\n"
    "matched = [line for line in lines if expected in line]\n"
    "if not matched:\n"
    "    print('ldd output missing ' + expected, file=sys.stderr)\n"
    "    raise SystemExit(1)\n"
    "if any('not found' in line for line in lines):\n"
    "    print('ldd output reports a missing library', file=sys.stderr)\n"
    "    raise SystemExit(1)\n"
    "print('\\n'.join(matched))\n"
)

COMMANDS = (
    {
        "id": "schema_gate",
        "phase": "schema",
        "argv": ["{python}", ".github/scripts/schema_gate.py"],
    },
    {
        "id": "root_artifact_tests",
        "phase": "prebuild",
        "argv": ["{python}", "tests/coordinator/test_root_artifact.py"],
    },
    {
        "id": "consent_assets",
        "phase": "prebuild",
        "argv": ["{python}", "toolchain/gen-consent-assets.py", "--check"],
    },
    {
        "id": "root_artifact_pack",
        "phase": "pack",
        "argv": [
            "{python}", "tests/coordinator/root_artifact.py", "pack",
            "--checkout", "{checkout}",
            "--candidate", "{candidate}",
            "--run-id", "{run_id}",
            "--attempt", "{attempt}",
            "--binary", "{binary}",
            "--libpq", "{libpq}",
            "--out", "{bundle}",
        ],
    },
    {
        "id": "root_artifact_restore",
        "phase": "restore",
        "argv": [
            "{python}", "tests/coordinator/root_artifact.py", "restore",
            "--checkout", "{checkout}",
            "--candidate", "{candidate}",
            "--run-id", "{run_id}",
            "--attempt", "{attempt}",
            "--bundle", "{bundle}",
            "--sha256", "{sha256}",
            "--out", "{out}",
        ],
    },
    {
        "id": "root_artifact_ldd",
        "phase": "restore",
        "argv": ["{python}", "-c", LDD_CHECK, "{out}"],
    },
)

PLACEHOLDER = re.compile(r"\{[a-z0-9_]+\}")


def substitute(value, mapping):
    text = str(value)
    for key, replacement in mapping.items():
        text = text.replace("{" + key + "}", str(replacement))
    return text


def commands_for_phase(phase: str, mapping: dict[str, str]) -> list[tuple[str, list[str]]]:
    selected = []
    for command in COMMANDS:
        if command["phase"] != phase:
            continue
        selected.append((
            command["id"],
            [substitute(part, mapping) for part in command["argv"]],
        ))
    return selected


def path_arg(value: str) -> pathlib.Path:
    if value.strip() == "":
        raise argparse.ArgumentTypeError("must not be empty")
    return pathlib.Path(value)


def text_arg(value: str) -> str:
    if value.strip() == "":
        raise argparse.ArgumentTypeError("must not be empty")
    return value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("schema", "prebuild", "pack", "restore"),
                        required=True)
    parser.add_argument("--repo", type=path_arg, default=ROOT)
    parser.add_argument("--checkout", type=path_arg)
    parser.add_argument("--candidate", type=text_arg)
    parser.add_argument("--run-id", type=text_arg)
    parser.add_argument("--attempt", type=text_arg)
    parser.add_argument("--binary", type=path_arg)
    parser.add_argument("--libpq", type=path_arg)
    parser.add_argument("--bundle", type=path_arg)
    parser.add_argument("--sha256", type=text_arg)
    parser.add_argument("--out", type=path_arg)
    args = parser.parse_args(argv)
    required = {
        "pack": (("--binary", args.binary), ("--libpq", args.libpq),
                 ("--bundle", args.bundle)),
        "restore": (("--bundle", args.bundle), ("--sha256", args.sha256),
                    ("--out", args.out)),
    }
    missing = [flag for flag, value in required.get(args.phase, ()) if value is None]
    if missing:
        print(
            f"ci-cheap-gates: --phase {args.phase} missing required option "
            + ", ".join(missing),
            file=sys.stderr,
        )
        return 2
    repo = args.repo.resolve()
    checkout = args.checkout.resolve() if args.checkout else repo
    candidate = args.candidate or os.environ.get("GITHUB_SHA") or subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True, timeout=10,
    ).strip()
    run_id = args.run_id or os.environ.get("GITHUB_RUN_ID") or "1"
    attempt = args.attempt or os.environ.get("GITHUB_RUN_ATTEMPT") or "1"
    mapping = {
        "python": sys.executable,
        "repo": str(repo),
        "checkout": str(checkout),
        "candidate": candidate,
        "run_id": run_id,
        "attempt": attempt,
        "binary": str(args.binary.resolve()) if args.binary else "",
        "libpq": str(args.libpq.resolve()) if args.libpq else "",
        "bundle": str(args.bundle.resolve()) if args.bundle else "",
        "sha256": args.sha256 or os.environ.get("BUNDLE_SHA") or "",
        "out": str(args.out.resolve()) if args.out else "",
    }
    commands = commands_for_phase(args.phase, mapping)
    if not commands:
        print(f"ci-cheap-gates: no commands for phase {args.phase}", file=sys.stderr)
        return 2
    for command_id, command_argv in commands:
        unresolved = sorted(set(PLACEHOLDER.findall(" ".join(command_argv))))
        if unresolved:
            print(
                f"ci-cheap-gates: unresolved placeholders for {command_id}: {unresolved}",
                file=sys.stderr,
            )
            return 2
    env = dict(os.environ)
    env.pop("GITHUB_TOKEN", None)
    env.pop("GH_TOKEN", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    for command_id, command_argv in commands:
        print(
            f"CHEAP-GATE {command_id}: {' '.join(command_argv)}",
            file=sys.stderr, flush=True,
        )
        start = time.monotonic()
        result = subprocess.run(command_argv, cwd=str(repo), env=env)
        elapsed = time.monotonic() - start
        if result.returncode != 0:
            print(
                f"ci-cheap-gates: {command_id} failed with exit {result.returncode}",
                file=sys.stderr,
            )
            return result.returncode
        print(
            f"CHEAP-GATE {command_id}: pass ({elapsed:.3f}s)",
            file=sys.stderr, flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
