#!/usr/bin/env python3
"""Actual listener connection/body-budget regression for attachment GET.

Runs the real served binary on SQLite/local and optionally PostgreSQL/local.
Never contacts a real service. Covers:
- idle keep-alive connections do not reset a fresh attachment GET;
- the listener cap (16 ordinary + 16 SSE + 8 headroom = 40) queues the next
  connection in the accept queue instead of resetting it;
- an in-progress attachment response is not reset while the connection cap fills;
- overloaded large-body reservations return a clean 503 with Retry-After and release.
"""
import argparse
import contextlib
import base64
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
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", path, headers={"Cookie": cookie})
        response = conn.getresponse()
        return response.status, response.getheader("Retry-After"), response.read()
    finally:
        conn.close()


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
            try:
                with bench.process([binary, "serve"], root, env, port, 60, grace=25) as (proc, *_):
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
                    for s in held:
                        s.close()
                    held = []

                    # Body-budget gate: five stalled 100 MiB route reservations
                    # fill the same 512 MiB budget; the sixth gets clean 503.
                    stalled = []
                    try:
                        for _ in range(5):
                            s = socket.create_connection(("127.0.0.1", port), timeout=5)
                            s.settimeout(5)
                            hdr = (
                                f"POST {base}/attachments HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                                f"Cookie: {cookie}\r\nOrigin: {browser.origin}\r\nX-Board-CSRF: {browser.csrf}\r\n"
                                "Content-Type: application/octet-stream\r\nX-Board-Channel: integration\r\n"
                                "X-Board-Filename: stall.bin\r\nContent-Length: 104857600\r\n\r\n"
                            ).encode()
                            s.sendall(hdr)
                            stalled.append(s)
                        time.sleep(0.25)
                        status, retry, body = request_ok(port, "/health/ready", cookie)
                        assert status == 200, ("health during body budget", status)
                        status, retry, body = request_ok(port, path, cookie)
                        assert status == 200 and body == expected, ("GET during body budget", status, body)
                        small_headers = {**upload_headers, "X-Board-Filename": "small.txt"}
                        status, raw_body, response_headers = bench.request(port, base + "/attachments", "POST", b"", small_headers, 10)
                        assert status == 503 and dict((k.lower(), v) for k, v in response_headers).get("retry-after") == "1", ("body budget response", status, raw_body, response_headers)
                    finally:
                        for s in stalled:
                            s.close()
                    # A mid-body peer close has no native exchange close hook; the
                    # reservation expires at the two-second request deadline.
                    deadline = time.time() + 5
                    while True:
                        status, raw_body, _ = bench.request(port, base + "/attachments", "POST", b"x", {**upload_headers, "X-Board-Filename": "after.txt"}, 10)
                        if status == 201 or time.time() > deadline:
                            break
                        time.sleep(0.05)
                    assert status == 201, ("reservation did not release", status, raw_body[:200])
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
    return {"engine": "postgres" if postgres else "sqlite", "status": "pass"}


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
