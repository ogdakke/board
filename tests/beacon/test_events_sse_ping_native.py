#!/usr/bin/env python3
"""Verify Board SSE bytes flush promptly and a 15 s ping arrives on the
pinned pull transport. Runs SQLite and optional isolated PostgreSQL."""
import argparse, contextlib, importlib.util, os, pathlib, secrets, sys, tempfile
from types import SimpleNamespace

repo = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/coordinator"))
import bench
import providers as fixtures

spec = importlib.util.spec_from_file_location("events_sse_native", pathlib.Path(__file__).with_name("test_events_sse_native.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def run_backend(binary, venv, revision, scratch, pg_native, backend):
    tag = "postgres" if backend == "postgres" else "sqlite"
    with mod.setup_backend(binary, venv, revision, scratch, pg_native, backend, stream_max_seconds=20) as (port, origin, proof, sql_exec, sql_query, proc):
        owner = bench.Browser(port)
        base, _ = owner.login(proof, 60)
        owner.json_call(base + "/channels", "POST", {"path": "general"})
        mod.case_flush_and_ping(port, base, owner, {"owner": mod.cookie_of(owner)})
        print(f"PASS {tag} events-sse flush-ping")
    assert proc.returncode == 0, f"server did not stop cleanly: {proc.returncode}"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--binary", required=True, type=pathlib.Path)
    p.add_argument("--venv", required=True, type=pathlib.Path)
    p.add_argument("--revision", required=True)
    p.add_argument("--scratch", required=True, type=pathlib.Path)
    p.add_argument("--pg-native", type=pathlib.Path)
    p.add_argument("--backend", choices=["sqlite", "postgres", "both"], default="sqlite")
    a = p.parse_args()
    a.binary = a.binary.resolve(); a.venv = a.venv.resolve(); a.scratch = a.scratch.resolve()
    if a.backend in ("postgres", "both"):
        assert a.pg_native, "--pg-native is required for postgres"
        a.pg_native = a.pg_native.resolve()
    os.umask(0o077); a.scratch.mkdir(parents=True, exist_ok=True)
    for backend in (["sqlite", "postgres"] if a.backend == "both" else [a.backend]):
        run_backend(a.binary, a.venv, a.revision, a.scratch, a.pg_native, backend)


if __name__ == "__main__":
    main()
