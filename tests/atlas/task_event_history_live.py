#!/usr/bin/env python3
"""Failing handoff test for Queue: task.claimed event must carry its historical
message labels/task snapshot (board.task=claimed), not the current final state.

Run with disposable native server; expected to FAIL on current task feed event
projection because the message snapshot is rewritten to completed/final labels.
"""
import argparse, contextlib, json, os, pathlib, secrets, subprocess, sys, tempfile
from types import SimpleNamespace
repo = pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0, str(repo / "tests/coordinator")); sys.path.insert(0, str(repo / "tests/perf"))
import providers as fixtures  # noqa
import bench


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=pathlib.Path, required=True)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--venv", type=pathlib.Path, required=True)
    ap.add_argument("--scratch", type=pathlib.Path, required=True)
    ap.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    ap.add_argument("--pg-native", type=pathlib.Path)
    a = ap.parse_args(); os.umask(0o077)
    binary = a.binary.resolve(); venv = a.venv.resolve(); scratch = a.scratch.resolve(); scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=scratch, prefix="atlas-hist-pack-") as pack, tempfile.TemporaryDirectory(dir=scratch, prefix="atlas-hist-data-") as data:
        packs = pathlib.Path(pack); root = pathlib.Path(data)
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=a.revision), packs)
        port = bench.free_port(); browser = bench.Browser(port)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root), "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
               "BOARD_DATA_DIR": str(root / "data"), "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port), "BOARD_PUBLIC_URL": browser.origin,
               "BOARD_MODE": "single", "BOARD_AUTH_PROVIDER_ROOT": str(packs),
               "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com", "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
               "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32), "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
               "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "30", "BLOOD_WORKERS": "8",
               "BOARD_DB_DRIVER": "sqlite", "BOARD_STORAGE_DRIVER": "local"}
        bench.operator(binary, "migrate", root, env, 60)
        proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
        with bench.process([binary, "serve"], root, env, port, 60, grace=25) as (proc, *_):
            base, _ = browser.login(proof, 60); ws = base.rsplit("/", 1)[1]
            status, raw, _ = browser.call("/api/tokens/issue", "POST", {"workspaceId": ws, "name": "atlas-history", "access": "full", "days": 1})
            assert status == 201, (status, raw[:120]); token = json.loads(raw)["token"]
            def req(method, path, body=None):
                h = {"Authorization": "Bearer " + token}
                data = None
                if body is not None:
                    data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
                st, raw, _ = bench.request(port, base + path, method, data, h, 30)
                return st, raw
            st, raw = req("GET", "/events?wait=0"); assert st == 200, (st, raw[:200]); cursor = json.loads(raw)["cursor"]
            st, raw = req("POST", "/tasks", {"channel": "history", "text": "history task"}); assert st in (200, 201), (st, raw[:300])
            made = json.loads(raw); task = made["task"]; tid = task["id"]
            st, raw = req("POST", f"/tasks/{tid}/claim", {"lease": 30}); assert st == 200, (st, raw[:300])
            claim = json.loads(raw)["claim"]
            st, raw = req("POST", f"/tasks/{tid}/complete", {"epoch": claim["epoch"], "token": claim["token"], "result": "done"}); assert st == 200, (st, raw[:300])
            st, raw = req("GET", "/events?wait=0&after=" + cursor); assert st == 200, (st, raw[:300])
            events = json.loads(raw)["events"]
            claimed = [e for e in events if e.get("type") == "task.claimed"]
            assert claimed, [e.get("type") for e in events]
            msg = claimed[0]["message"]
            assert msg.get("labels", {}).get("board.task") == "claimed", ("task.claimed event carries final labels", msg.get("labels"), msg.get("task"))
            assert (msg.get("task") or {}).get("state") == "claimed", ("task.claimed event carries final task state", msg.get("task"))
            print(json.dumps({"ok": True, "event": "task.claimed", "labels": msg.get("labels"), "task_state": msg.get("task", {}).get("state")}))


if __name__ == "__main__":
    main()
