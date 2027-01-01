#!/usr/bin/env python3
"""Actual listener connection/body-budget regression for attachment GET.

Runs the real served binary on SQLite/local and optionally PostgreSQL/local.
Never contacts a real service. Covers:
- idle keep-alive connections do not reset a fresh attachment GET;
- the listener cap (16 ordinary + 16 SSE + 8 headroom = 40) queues the next
  connection in the accept queue instead of resetting it;
- an in-progress attachment response is not reset while the connection cap fills;
- health probes queue (not reset) behind a full 40-slot listener and answer after a slot frees;
- early check_head replies release a reserved body budget;
- five stalled 100 MiB bodies reserve most of the 512 MiB budget while small concurrent
  uploads and ordinary POSTs still succeed, a sixth large body gets clean 503 Retry-After,
  and capacity recovers after the request deadline;
- six small concurrent uploads succeed under the remaining budget.
"""
import argparse
import base64
import contextlib
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from urllib.parse import quote, urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "perf"))
import bench


def read_head(sock):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("connection closed before response head")
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    lines = head.split(b"\r\n")
    status = int(lines[0].split()[1])
    headers = {}
    for line in lines[1:]:
        if b":" in line:
            k, v = line.split(b":", 1)
            headers[k.decode().lower()] = v.strip().decode()
    length = int(headers.get("content-length", "0"))
    return status, headers, rest, length


def read_response(sock, timeout=10):
    sock.settimeout(timeout)
    status, headers, rest, length = read_head(sock)
    while len(rest) < length:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("connection closed before response body")
        rest += chunk
    return status, headers, rest[:length]


def keepalive(port, route="/health/live"):
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.settimeout(5)
    s.sendall(f"GET {route} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: keep-alive\r\n\r\n".encode())
    status, _, body = read_response(s)
    assert status == 200 and body == b'{"state":"live"}', (status, body)
    return s


def request_ok(port, path, cookie, timeout=10):
    sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    sock.settimeout(timeout)
    try:
        sock.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nCookie: {cookie}\r\nConnection: close\r\n\r\n".encode())
        status, headers, body = read_response(sock, timeout)
        return status, headers.get("retry-after"), body
    finally:
        sock.close()


def header_response(port, path, headers, timeout=5):
    """Send request head only (intentionally no body) and read one response."""
    s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    s.settimeout(timeout)
    try:
        lines = [f"POST {path} HTTP/1.1", f"Host: 127.0.0.1:{port}"]
        for k, v in headers.items():
            lines.append(f"{k}: {v}")
        s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        status, response_headers, _, _ = read_head(s)
        return status, response_headers
    finally:
        s.close()


def head_only_waits(port, path, headers, wait=0.35):
    """True when the server accepts the head and waits for the declared body."""
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.settimeout(wait)
    try:
        lines = [f"POST {path} HTTP/1.1", f"Host: 127.0.0.1:{port}"]
        for k, v in headers.items():
            lines.append(f"{k}: {v}")
        s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        try:
            data = s.recv(4096)
        except socket.timeout:
            return True
        if not data:
            raise ConnectionError("connection closed after accepted head")
        status = int(data.split(b" ", 2)[1])
        raise AssertionError(f"server answered {status} instead of waiting for body: {data[:200]!r}")
    finally:
        s.close()


def rss_kib(pid):
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    except OSError:
        pass
    return None


@contextlib.contextmanager
def database(pg_native, postgres):
    if not postgres:
        yield {"BOARD_DB_DRIVER": "sqlite"}, None
        return
    import psycopg
    from psycopg import sql
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "d2"))
    from fixture import cluster
    with cluster(pg_native) as (admin, _datadir):
        runtime = dict(admin, user="attachment_conn_runtime", database="attachment_conn_fixture", password=secrets.token_urlsafe(36))
        for attempt in range(30):
            try:
                conn = psycopg.connect(
                    host=admin["host"], hostaddr=admin["hostaddr"], port=admin["port"],
                    dbname=admin["database"], user=admin["user"], password=admin["password"],
                    sslmode="verify-full", sslrootcert=admin["ca"],
                    channel_binding="require", autocommit=True, connect_timeout=3,
                )
                break
            except psycopg.OperationalError as exc:
                if "the database system is starting up" not in str(exc) or attempt == 29:
                    raise
                time.sleep(0.1)
        with conn as db:
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(runtime["user"]), sql.Literal(runtime["password"])))
            db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(runtime["database"]), sql.Identifier(runtime["user"])))
            db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(runtime["database"])))
        dsn = "postgresql://" + quote(runtime["user"], safe="") + ":" + quote(runtime["password"], safe="") + "@" + runtime["host"] + ":" + str(runtime["port"]) + "/" + runtime["database"] + "?" + urlencode({"hostaddr": runtime["hostaddr"], "sslmode": "verify-full", "sslrootcert": runtime["ca"]})
        yield {"BOARD_DB_DRIVER": "postgres", "BOARD_DB_URL": dsn}, runtime


def run_engine(repo, binary, venv, scratch, revision, pg_native, postgres):
    with database(pg_native, postgres) as (db_env, _pg):
        with tempfile.TemporaryDirectory(dir=scratch, prefix="attachment-conn-") as raw:
            root = Path(raw)
            providers = root / "providers"
            providers.mkdir()
            bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=revision), providers)
            port = bench.free_port()
            browser = bench.Browser(port)
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root),
                "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
                "BOARD_DATA_DIR": str(root / "data"), "BOARD_STORAGE_DRIVER": "local",
                "BOARD_MODE": "single", "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port),
                "BOARD_PUBLIC_URL": browser.origin, "BOARD_AUTH_PROVIDER_ROOT": str(providers),
                "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
                "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
                "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
                "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
                "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "2",
                "BLOOD_WORKERS": "8", **db_env,
            }
            bench.operator(binary, "migrate", root, env, 60)
            proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
            held = []
            metrics = {}
            try:
                with bench.serve(binary, root, env, port, 60, grace=25) as (proc, *_, port, origin):
                    browser.port, browser.origin = port, origin
                    base, _ = browser.login(proof, 60)
                    browser.json_call(base + "/channels", "POST", {"path": "integration"})
                    cookie = "; ".join(k + "=" + v for k, v in browser.cookies.items())
                    upload_headers = {
                        **browser.headers(True), "Content-Type": "text/plain",
                        "X-Board-Channel": "integration", "X-Board-Filename": "evidence.txt",
                    }
                    expected = b"real bytes"
                    status, raw_body, _ = bench.request(port, base + "/attachments", "POST", expected, upload_headers, 10)
                    assert status == 201, (status, raw_body[:200])
                    attachment = json.loads(raw_body)["attachment"]
                    path = base + "/attachments/" + attachment["id"]

                    listener_cap = 40  # 16 ordinary + 16 streams + 8 headroom
                    # Holding idle keep-alives must not reset a fresh attachment GET.
                    for _ in range(5):
                        held.append(keepalive(port))
                    status, _, data = request_ok(port, path, cookie)
                    assert status == 200 and data == expected, ("five held keepalives", status, data)

                    # One response already in flight must not be reset when the
                    # remaining connection slots fill behind it.
                    in_flight = socket.create_connection(("127.0.0.1", port), timeout=5)
                    in_flight.settimeout(10)
                    in_flight.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nCookie: {cookie}\r\nConnection: close\r\n\r\n".encode())
                    status, headers, rest, length = read_head(in_flight)
                    assert status == 200 and length == len(expected), (status, headers)
                    while len(held) < listener_cap - 1:
                        held.append(keepalive(port))
                    body = rest
                    while len(body) < length:
                        chunk = in_flight.recv(4096)
                        if not chunk:
                            raise ConnectionError("in-flight attachment response reset")
                        body += chunk
                    assert body[:length] == expected, body[:length]
                    in_flight.close()
                    while len(held) < listener_cap:
                        held.append(keepalive(port))
                    metrics["rss_kib_40_idle_connections"] = rss_kib(proc.pid)

                    # The next connection waits for a slot instead of being reset.
                    result = {}

                    def waiting_get():
                        try:
                            result["value"] = request_ok(port, path, cookie, timeout=15)
                        except Exception as exc:
                            result["error"] = f"{type(exc).__name__}:{exc}"

                    thread = threading.Thread(target=waiting_get, daemon=True)
                    thread.start()
                    time.sleep(0.35)
                    assert thread.is_alive(), ("over-cap connection did not wait", result)
                    held.pop().close()
                    thread.join(10)
                    assert not thread.is_alive(), "waiting connection did not finish"
                    assert result.get("value", (None, None, None))[:1] == (200,), result
                    assert result["value"][2] == expected, result

                    # Health probes behind all 40 listener slots must queue and then answer after a slot frees.
                    probes = []

                    def timed_probe(route):
                        started = time.monotonic()
                        out = {"route": route, "started": started}
                        try:
                            status, _, body = request_ok(port, route, cookie, timeout=15)
                            out.update(status=status, body=body.decode(errors="replace"))
                        except Exception as exc:
                            out["error"] = f"{type(exc).__name__}:{exc}"
                        out["finished"] = time.monotonic()
                        probes.append(out)

                    # held still has 39 sockets after the closed one above; restore the full 40.
                    assert len(held) == listener_cap - 1
                    held.append(keepalive(port))
                    assert len(held) == listener_cap
                    probe_threads = [
                        threading.Thread(target=timed_probe, args=("/health/live",), daemon=True),
                        threading.Thread(target=timed_probe, args=("/health/ready",), daemon=True),
                    ]
                    for t in probe_threads:
                        t.start()
                    time.sleep(0.35)
                    assert all(t.is_alive() for t in probe_threads), ("health probe did not queue", probes)
                    released = time.monotonic()
                    held.pop().close()
                    deadline = time.time() + 5
                    while time.time() < deadline and len(probes) < 2:
                        if len(probes) >= 1 and any(t.is_alive() for t in probe_threads):
                            # The first probe's completed connection frees its slot;
                            # the queued second probe should be accepted without a reset.
                            pass
                        time.sleep(0.01)
                    if len(probes) == 1 and any(t.is_alive() for t in probe_threads):
                        held.pop().close()
                        deadline = time.time() + 5
                        while time.time() < deadline and len(probes) < 2:
                            time.sleep(0.01)
                    for t in probe_threads:
                        t.join(5)
                        assert not t.is_alive(), ("health probe stuck", probes)
                    assert len(probes) == 2, probes
                    for p in probes:
                        assert p.get("status") == 200, p
                        assert p["finished"] > released, p
                        assert p["finished"] - p["started"] >= 0.30, ("health probe did not wait", p)
                    metrics["health_queue_after_slot_free_ms"] = {
                        p["route"]: round((p["finished"] - released) * 1000.0, 1) for p in probes
                    }
                    for s in held:
                        s.close()
                    held = []

                    # Early check_head reply (missing cookie -> 401 after Gate reserves 100 MiB)
                    # must release through on_close; six sequential heads prove no leak.
                    large_headers = {
                        "Cookie": cookie, "Origin": browser.origin, "X-Board-CSRF": browser.csrf,
                        "Content-Type": "application/octet-stream", "X-Board-Channel": "integration",
                        "X-Board-Filename": "stall.bin", "Content-Length": "104857600",
                    }
                    unauth_headers = {k: v for k, v in large_headers.items() if k != "Cookie"}
                    for attempt in range(6):
                        status, response_headers = header_response(port, base + "/attachments", unauth_headers)
                        assert status == 401, ("early reply release", attempt, status, response_headers)

                    # Body-budget gate: five stalled 100 MiB route reservations fill
                    # 500 MiB of the 512 MiB budget; ~12 MiB remains for small work.
                    stalled = []
                    stalled_at = time.monotonic()
                    try:
                        for _ in range(5):
                            s = socket.create_connection(("127.0.0.1", port), timeout=5)
                            s.settimeout(5)
                            lines = [f"POST {base}/attachments HTTP/1.1", f"Host: 127.0.0.1:{port}"]
                            for k, v in large_headers.items():
                                lines.append(f"{k}: {v}")
                            s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
                            stalled.append(s)
                        time.sleep(0.25)
                        status, _, body = request_ok(port, "/health/ready", cookie)
                        assert status == 200, ("health during body budget", status)
                        status, _, body = request_ok(port, path, cookie)
                        assert status == 200 and body == expected, ("GET during body budget", status, body)
                        # An ordinary small POST succeeds with ~12 MiB budget left.
                        msg_status, msg_body, _ = bench.request(port, base + "/messages", "POST",
                                      json.dumps({"channel": "integration", "text": "small during reserved budget", "id": "budget-small"}).encode(),
                                      browser.headers(True), 10)
                        assert msg_status in (200, 201), ("small ordinary POST during body budget", msg_status, msg_body[:200])
                        # Six small concurrent uploads fit in the remaining budget.
                        small_results = []

                        def small_upload(i):
                            hdr = {**upload_headers, "X-Board-Filename": f"small-{i}.txt"}
                            try:
                                st, raw, _ = bench.request(port, base + "/attachments", "POST", f"small-{i}".encode(), hdr, 10)
                                small_results.append((i, st, raw[:120]))
                            except Exception as exc:
                                small_results.append((i, type(exc).__name__, str(exc)))

                        workers = [threading.Thread(target=small_upload, args=(i,), daemon=True) for i in range(6)]
                        for w in workers:
                            w.start()
                        for w in workers:
                            w.join(10)
                        assert len(small_results) == 6 and all(r[1] == 201 for r in small_results), ("six small concurrent uploads", small_results)
                        # A sixth large body request is refused cleanly without a reset.
                        too_big_headers = {**large_headers, "X-Board-Filename": "stall-6.bin"}
                        status, response_headers = header_response(port, base + "/attachments", too_big_headers)
                        assert status == 503 and response_headers.get("retry-after") == "1", ("sixth large body", status, response_headers)
                        metrics["body_budget"] = {
                            "reserved_bytes": 5 * 104857600,
                            "remaining_bytes": 536870912 - 5 * 104857600,
                            "sixth_large_status": status,
                            "six_small_concurrent": "pass",
                        }
                    finally:
                        for s in stalled:
                            s.close()
                    # Mid-body peer disconnect has no native close hook; capacity
                    # expires with the two-second request deadline and self-recovers.
                    remaining = max(0.0, stalled_at + 2.25 - time.monotonic())
                    time.sleep(remaining)
                    metrics["deadline_wait_seconds"] = round(remaining, 3)
                    status, raw_body, _ = bench.request(port, base + "/attachments", "POST", b"x", {**upload_headers, "X-Board-Filename": "after.txt"}, 10)
                    assert status == 201, ("reservation did not recover after deadline", status, raw_body[:200])
                    # A fresh large head is accepted again after expiry (it waits for its body).
                    head_only_waits(port, base + "/attachments", {**large_headers, "X-Board-Filename": "after-large.bin"})
                    metrics["body_budget"]["recovered_after_deadline"] = "pass"
                    for s in held:
                        s.close()
                    held = []
                    assert proc.returncode is None or proc.returncode == 0
                assert proc.returncode == 0, ("server exit", proc.returncode)
            finally:
                for s in held:
                    try:
                        s.close()
                    except OSError:
                        pass
    return {"engine": "postgres" if postgres else "sqlite", "status": "pass", "metrics": metrics}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--binary", required=True, type=Path)
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--venv", required=True, type=Path)
    ap.add_argument("--scratch", required=True, type=Path)
    ap.add_argument("--pg-native", type=Path)
    ap.add_argument("--engine", choices=("sqlite", "postgres", "both"), default=None)
    args = ap.parse_args()
    repo = args.repo.resolve()
    binary = args.binary.resolve()
    os.umask(0o077)
    assert subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip() == args.revision
    assert not subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain"], text=True).strip()
    args.scratch.mkdir(parents=True, exist_ok=True)
    engine = args.engine or ("both" if args.pg_native else "sqlite")
    results = []
    if engine in ("sqlite", "both"):
        results.append(run_engine(repo, binary, args.venv.resolve(), args.scratch.resolve(), args.revision, args.pg_native, False))
    if engine in ("postgres", "both"):
        assert args.pg_native, "--pg-native is required for postgres"
        results.append(run_engine(repo, binary, args.venv.resolve(), args.scratch.resolve(), args.revision, args.pg_native.resolve(), True))
    print(json.dumps({"productSha": args.revision, "results": results}))


if __name__ == "__main__":
    main()
