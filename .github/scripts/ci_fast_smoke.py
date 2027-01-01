#!/usr/bin/env python3
"""Run the shared fast-smoke commands used by ci.yml and local ci-preflight."""
from __future__ import annotations

import argparse
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]

BENCH_ASSERT = (
    "import json,sys; p=json.load(open(sys.argv[1])); "
    "assert p['result']=='complete' and p['workload_errors_total']==0 and "
    "p['trials'][0]['persisted_thread_verified']; "
    "print('Fast native optimized signed-fixture listener persistence and HTTP readiness PASS')"
)

COMMANDS = (
    {
        "id": "native_cli",
        "phase": "cli",
        "argv": [
            "{python}", "tests/coordinator/native_cli.py",
            "--binary", "{binary}", "--scratch", "{scratch}",
        ],
    },
    {
        "id": "config_cli",
        "phase": "cli",
        "argv": ["{python}", "tests/coordinator/config_cli.py", "{binary}"],
    },
    {
        "id": "migrate_cli",
        "phase": "cli",
        "argv": ["{python}", "tests/coordinator/migrate_cli.py", "{binary}"],
    },
    {
        "id": "test_harness",
        "phase": "ready",
        "argv": ["{python}", "tests/perf/test_harness.py"],
    },
    {
        "id": "bench_board",
        "phase": "ready",
        "argv": [
            "{python}", "tests/perf/bench.py", "board",
            "--binary", "{binary}",
            "--revision", "{revision}",
            "--fixture-repo", "{repo}",
            "--fixture-venv", "{venv}",
            "--scratch-dir", "{scratch}",
            "--out", "{out}",
            "--build-command", "blood --frozen build",
            "--trials", "1",
            "--requests", "5",
            "--channels", "2",
            "--threads", "2",
            "--replies", "1",
            "--concurrency", "1", "4",
            "--idle-seconds", "1",
            "--recovery-seconds", "0.2",
            "--timeout", "20",
            "--startup-timeout", "60",
        ],
    },
    {
        "id": "bench_assert",
        "phase": "ready",
        "argv": ["{python}", "-c", BENCH_ASSERT, "{out}"],
    },
)


def substitute(value, mapping):
    text = str(value)
    for key, replacement in mapping.items():
        text = text.replace("{" + key + "}", str(replacement))
    return text


def commands_for_phase(phase: str, mapping: dict[str, str]) -> list[tuple[str, list[str]]]:
    selected = []
    for command in COMMANDS:
        if phase not in ("all", command["phase"]):
            continue
        selected.append((
            command["id"],
            [substitute(part, mapping) for part in command["argv"]],
        ))
    return selected


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("cli", "ready", "all"), default="all")
    parser.add_argument("--binary", required=True, type=pathlib.Path)
    parser.add_argument("--scratch", required=True, type=pathlib.Path)
    parser.add_argument("--repo", type=pathlib.Path, default=ROOT)
    parser.add_argument("--revision", default="")
    parser.add_argument("--venv", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path)
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    scratch = args.scratch.resolve()
    scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(scratch, 0o700)
    revision = args.revision
    if not revision:
        revision = subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True, timeout=10,
        ).strip()
    out = (args.out or (scratch / "fast-smoke.json")).resolve()
    if args.phase in ("ready", "all"):
        if args.venv is None:
            print("ci-fast-smoke: --venv is required for the ready phase", file=sys.stderr)
            return 2
        venv = args.venv.resolve()
    else:
        venv = (args.venv.resolve() if args.venv else pathlib.Path(""))
    mapping = {
        "python": sys.executable,
        "binary": str(args.binary.resolve()),
        "scratch": str(scratch),
        "repo": str(repo),
        "revision": revision,
        "venv": str(venv),
        "out": str(out),
    }
    env = dict(os.environ)
    env.pop("GITHUB_TOKEN", None)
    env.pop("GH_TOKEN", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    for command_id, command_argv in commands_for_phase(args.phase, mapping):
        print(f"FAST-SMOKE {command_id}: {' '.join(command_argv)}", flush=True)
        result = subprocess.run(command_argv, cwd=str(repo), env=env)
        if result.returncode != 0:
            print(
                f"ci-fast-smoke: {command_id} failed with exit {result.returncode}",
                file=sys.stderr,
            )
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
