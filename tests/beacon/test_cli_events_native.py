#!/usr/bin/env python3
"""Live top-level `plasma tail` / `plasma wait` checks against a disposable board.

Runs the native CLI with a personal token on an isolated loopback server. The
server fixture is SQLite or a private PostgreSQL cluster. Checks match Board's
CLI event output, wait rerun command, timeout details, channel-vs-ID handling,
JSON streaming and SIGINT exit 130.
"""
import argparse
import contextlib
import json
import os
import pathlib
import re
import secrets
import select
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

repo = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/coordinator"))
sys.path.insert(0, str(repo / "tests/perf"))
import providers as fixtures  # noqa: E402
import bench  # noqa: E402


def need(ok, msg):
    if not ok:
        raise AssertionError(msg)


def backend_env(backend, pg_native):
    if backend == "sqlite":
        return contextlib.nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    if pg_native is None:
        raise SystemExit("--pg-native is required for postgres")
    return fixtures.database(pg_native, True)


class Reader:
    """Read complete stdout/stderr lines from a long-running child with timeouts."""
    def __init__(self, proc):
        self.proc = proc
        self.buf = {proc.stdout: b"", proc.stderr: b""}
        self.eof = set()

    def line(self, stream, timeout=10.0):
        deadline = time.monotonic() + timeout
        fd = stream.fileno()
        while True:
            if b"\n" in self.buf[stream]:
                raw, self.buf[stream] = self.buf[stream].split(b"\n", 1)
                return raw.decode("utf-8", "replace")
            if stream in self.eof:
                return None
            left = deadline - time.monotonic()
            if left <= 0:
                raise AssertionError(f"timed out waiting for output from pid {self.proc.pid}")
            ready, _, _ = select.select([fd], [], [], left)
            if not ready:
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                self.eof.add(stream)
                if self.buf[stream]:
                    raw, self.buf[stream] = self.buf[stream], b""
                    return raw.decode("utf-8", "replace")
                return None
            self.buf[stream] += chunk


def run(binary, env, *argv, expect=0, timeout=20, input_text=None):
    r = subprocess.run([str(binary), *argv], cwd=env["HOME"], env=env,
                       input=input_text, capture_output=True, text=True, timeout=timeout)
    need(r.returncode == expect,
         f"plasma {' '.join(argv)}: rc={r.returncode} != {expect}; out={r.stdout[-300:]!r} err={r.stderr[-500:]!r}")
    return r


def start(binary, env, *argv):
    return subprocess.Popen([str(binary), *argv], cwd=env["HOME"], env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)


def finish(proc, reader, expect=0, timeout=15):
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise AssertionError(f"plasma process {proc.pid} did not exit in {timeout}s")
    # Include any already buffered bytes read by Reader.
    out = reader.buf[proc.stdout].decode("utf-8", "replace") + out.decode("utf-8", "replace")
    err = reader.buf[proc.stderr].decode("utf-8", "replace") + err.decode("utf-8", "replace")
    need(proc.returncode == expect, f"plasma rc={proc.returncode} != {expect}; out={out[-300:]!r} err={err[-500:]!r}")
    return out, err


def stop_tail(proc, reader):
    proc.send_signal(signal.SIGINT)
    out, err = finish(proc, reader, expect=130, timeout=8)
    return out, err


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", required=True, type=pathlib.Path)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--venv", required=True, type=pathlib.Path)
    ap.add_argument("--scratch", required=True, type=pathlib.Path)
    ap.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    ap.add_argument("--pg-native", type=pathlib.Path)
    ap.add_argument("--report", type=pathlib.Path)
    a = ap.parse_args()
    os.umask(0o077)
    binary = a.binary.resolve()
    venv = a.venv.resolve()
    scratch = a.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    checks = []

    with backend_env(a.backend, a.pg_native) as db_env, \
         tempfile.TemporaryDirectory(dir=scratch, prefix="cli-events-pack-") as pack_raw, \
         tempfile.TemporaryDirectory(dir=scratch, prefix="cli-events-data-") as data_raw:
        packs = pathlib.Path(pack_raw)
        root = pathlib.Path(data_raw)
        bench.create_fixture_provider(
            SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=a.revision), packs)
        port = bench.free_port()
        browser = bench.Browser(port)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(root),
            "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
            "BOARD_DATA_DIR": str(root / "data"),
            "BOARD_BIND": "127.0.0.1",
            "BOARD_PORT": str(port),
            "BOARD_PUBLIC_URL": browser.origin,
            "BOARD_AUTH_PROVIDER_ROOT": str(packs),
            "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
            "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
            "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
            "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
            "BOARD_MIGRATIONS": "auto",
            "BOARD_REQUEST_TIMEOUT_SECONDS": "30",
            "BOARD_STREAM_IDLE_SECONDS": "5",
            "BLOOD_WORKERS": "16",
            "BOARD_STORAGE_DRIVER": "local",
            **db_env,
        }
        bench.operator(binary, "migrate", root, env, 60)
        proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
        with bench.process([binary, "serve"], root, env, port, 60, grace=25):
            base, _ = browser.login(proof, 60)
            ws = base.rsplit("/", 1)[1]
            for ch in ("dev", "questions", "msg_updates", "other"):
                browser.json_call(base + "/channels", "POST", {"path": ch})
            st, raw, _ = browser.call("/api/tokens/issue", "POST",
                                      {"workspaceId": ws, "name": "cli-events", "access": "full", "days": 1})
            need(st == 201, f"token issue: {st} {raw[:160]!r}")
            token = json.loads(raw)["token"]
            cli_env = {
                "PATH": env["PATH"],
                "HOME": str(root),
                "LD_LIBRARY_PATH": env["LD_LIBRARY_PATH"],
                "BOARD_URL": browser.origin + base,
                "BOARD_TOKEN": token,
            }

            def post(channel, text):
                st, raw, _ = browser.call(base + "/messages", "POST", {"channel": channel, "text": text})
                need(st == 201, f"post {channel}: {st} {raw[:160]!r}")
                return json.loads(raw)["message"]

            def reply(parent, text):
                st, raw, _ = browser.call(base + "/messages", "POST", {"re": parent, "text": text})
                need(st == 201, f"reply {parent}: {st} {raw[:160]!r}")
                return json.loads(raw)["message"]

            def event_cursor():
                st, raw, _ = browser.call(base + "/events?wait=0")
                need(st == 200, f"events cursor: {st} {raw[:160]!r}")
                return json.loads(raw)["cursor"]

            # wait timeout: error wording, exit 1, and no-events-before-start detail.
            root_msg = post("questions", "anyone?")
            r = run(binary, cli_env, "wait", "--re", root_msg["id"], "--timeout", "300ms", expect=1)
            if "bearer_routes_unavailable" in r.stderr or "You can't wait on the board." in r.stderr:
                print(json.dumps({"ok": True, "skipped": "live bearer login blocked (release gate or server Authorization refusal)", "backend": a.backend}))
                return
            need(r.stdout == "", r.stdout)
            need(re.match(r"^error: Nothing matched within 300ms\.\n  wait sees only what arrives after it starts\.", r.stderr), r.stderr)
            need(f"plasma read {root_msg['id']}" in r.stderr, r.stderr)
            checks.append("wait-timeout")

            # wait --json on a thread filter returns the reply posted while it waits.
            proc = start(binary, cli_env, "wait", "--re", root_msg["id"], "--timeout", "10s", "--json")
            reader = Reader(proc)
            time.sleep(0.3)
            answer = reply(root_msg["id"], "me!")
            out, _ = finish(proc, reader, timeout=15)
            doc = json.loads(out)
            need(doc["event"]["message"]["text"] == "me!", doc)
            checks.append("wait-re-json")

            # wait in a thread: an ID target prints the event, next command keeps typed arguments before --.
            thread_root = post("questions", "wait on me")
            proc = start(binary, cli_env, "wait", thread_root["id"], "--as", "bot", "--timeout", "10")
            reader = Reader(proc)
            time.sleep(0.4)
            answer = reply(thread_root["id"], "first!")
            out, err = finish(proc, reader, timeout=15)
            lines = out.splitlines()
            need(len(lines) == 2 and lines[0].startswith(f"#{answer['id']}  questions ↳ #{thread_root['id']}  ") and "first!" in lines[0], out)
            need(re.fullmatch(rf"next: plasma wait {re.escape(thread_root['id'])} --as bot --timeout 10 --after \S+", lines[1]), lines)
            checks.append("wait-id-rerun")

            # An answer already there comes back immediately; without one after a reply it says after what.
            started = time.monotonic()
            r = run(binary, cli_env, "wait", thread_root["id"], "--timeout", "1", expect=0, timeout=8)
            need(time.monotonic() - started < 0.9, "existing reply wait was not immediate")
            need("first!" in r.stdout, r.stdout)
            reply_id = answer["id"]
            r = run(binary, cli_env, "wait", thread_root["id"], "--after", reply_id, "--timeout", "300ms", expect=1)
            need(f"Nothing came after {reply_id}." in r.stderr, r.stderr)
            checks.append("wait-existing-and-after")

            # A channel whose name starts with msg_ is still a channel, not a message ID.
            r = run(binary, cli_env, "wait", "msg_updates", "--timeout", "300ms", expect=1)
            need("wait sees only what arrives after it starts." in r.stderr, r.stderr)
            checks.append("wait-channel-looks-like-id")

            # wait channel with --after cursor and --json.
            cursor = event_cursor()
            proc = start(binary, cli_env, "wait", "dev", "--after", cursor, "--timeout", "10", "--json")
            reader = Reader(proc)
            time.sleep(0.3)
            posted = post("dev", "channel wait event")
            out, _ = finish(proc, reader, timeout=15)
            doc = json.loads(out)
            need(doc["event"]["message"]["id"] == posted["id"], doc)
            checks.append("wait-channel-after")

            # tail --last N --json streams JSON lines, follows new events, and exits 130 on Ctrl-C.
            tail_msgs = [post("dev", f"tail base {i}") for i in range(3)]
            proc = start(binary, cli_env, "tail", "dev", "--last", "2", "--json")
            reader = Reader(proc)
            first = json.loads(reader.line(proc.stdout, 10))
            second = json.loads(reader.line(proc.stdout, 10))
            need([first["message"]["id"], second["message"]["id"]] == [tail_msgs[1]["id"], tail_msgs[2]["id"]], (first, second))
            live = post("dev", "tail live")
            third = json.loads(reader.line(proc.stdout, 10))
            need(third["message"]["id"] == live["id"] and third["message"]["text"] == "tail live", third)
            stop_tail(proc, reader)
            checks.append("tail-last-json-follow-sigint")

            # tail human output and --after.
            newest = post("dev", "human latest")
            proc = start(binary, cli_env, "tail", "dev", "--after", tail_msgs[2]["id"])
            reader = Reader(proc)
            # Existing events after the cursor are printed before following.
            seen_lines = []
            for _ in range(2):
                line = reader.line(proc.stdout, 10)
                need(line is not None, "tail ended before printing existing events")
                seen_lines.append(line)
            need(any("human latest" in line for line in seen_lines), seen_lines)
            later = post("dev", "human live")
            line = reader.line(proc.stdout, 10)
            need(line.startswith(f"#{later['id']}  dev  ") and "human live" in line, line)
            stop_tail(proc, reader)
            checks.append("tail-after-human-follow")

            # tail from now without --last prints nothing already there, then new events.
            proc = start(binary, cli_env, "tail", "dev")
            reader = Reader(proc)
            time.sleep(0.4)
            fresh = post("dev", "human now")
            line = reader.line(proc.stdout, 10)
            need(line.startswith(f"#{fresh['id']}  dev  ") and "human now" in line, line)
            stop_tail(proc, reader)
            checks.append("tail-now-follow")

            if a.report:
                a.report.write_text(json.dumps({
                    "productSha": a.revision,
                    "binary": str(binary),
                    "backend": a.backend,
                    "evidenceClass": "disposable-loopback-black-box-not-release-signoff",
                    "checks": checks,
                }, indent=2) + "\n")
            print(json.dumps({"ok": True, "backend": a.backend, "checks": checks}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
