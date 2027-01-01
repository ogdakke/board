#!/usr/bin/env python3
"""Default-config native capacity check: streams never starve ordinary requests.

Uses the actual default server limits (16 ordinary + 16 stream + 8 headroom
connections and a 512 MiB request-body budget), opens the full allowed stream
set, then runs concurrent reads, writes and an attachment upload/download
while every stream stays open. Also proves the over-limit stream answer is 429
with Retry-After. SQLite and optional isolated PostgreSQL only; disposable
data and fixture auth.
"""
import argparse, contextlib, json, os, pathlib, secrets, socket, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

repo = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/coordinator"))
import bench
import providers as fixtures

STREAM_TOTAL = 16
STREAM_PER_USER = 8
REQ_CONNECTIONS = 16
HEADROOM = 8
BODY_BUDGET_BYTES = 536_870_912


class Stream:
    def __init__(self, port, path, cookie=None, headers=None, timeout=5):
        import http.client
        self.conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        h = {"Accept": "text/event-stream"}
        if cookie:
            h["Cookie"] = cookie
        if headers:
            h.update(headers)
        self.conn.request("GET", path, headers=h)
        self.res = self.conn.getresponse()
        self.status = self.res.status
        self.sock = self.conn.sock
        if self.sock is None:
            try:
                self.sock = self.res.fp.raw._sock
            except Exception:
                self.sock = None
        if self.sock:
            self.sock.settimeout(timeout)

    def close(self):
        for action in (self.res.close, self.conn.close):
            try:
                action()
            except Exception:
                pass
        try:
            if self.sock is not None:
                self.sock.close()
        except Exception:
            pass


def header_status(port, method, path, headers):
    s = socket.create_connection(("127.0.0.1", port), timeout=10)
    s.settimeout(10)
    try:
        lines = [f"{method} {path} HTTP/1.1", f"Host: 127.0.0.1:{port}"]
        lines.extend(f"{k}: {v}" for k, v in headers.items())
        s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = s.recv(4096)
            if not chunk:
                raise ConnectionError("closed before response head")
            data += chunk
        head = data.split(b"\r\n\r\n", 1)[0].decode("iso-8859-1")
        lines = head.split("\r\n")
        status = int(lines[0].split()[1])
        out = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                out[k.lower()] = v.strip()
        return status, out
    finally:
        s.close()


def login_invite(port, ws, token, code):
    b = bench.Browser(port)
    s = b.json_call("/api/session")
    b.csrf = s["csrf"]
    start = b.json_call("/auth/google/start", "POST",
                        {"enrollment": "invite", "token": token, "workspaceId": ws})
    state = parse_qs(urlsplit(start["authorizationUrl"]).query)["state"][0]
    status, _, headers = b.call("/auth/google/callback?" + urlencode({"state": state, "code": code}))
    assert status == 303 and any(k.lower() == "location" and v == "/board/workspaces" for k, v in headers)
    me = b.json_call("/api/session")
    assert me["state"] == "signedIn" and me["workspaces"][0]["id"] == ws
    b.csrf = me["csrf"]
    return b, me["workspaces"][0]["apiBase"]


def peak_memory(pid):
    state = {"rss": 0, "pss": 0, "stop": False}

    def sample():
        while not state["stop"]:
            try:
                for line in pathlib.Path(f"/proc/{pid}/status").read_text().splitlines():
                    if line.startswith(("VmRSS:", "VmHWM:")):
                        state["rss"] = max(state["rss"], int(line.split()[1]))
                for line in pathlib.Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
                    if line.startswith("Pss:"):
                        state["pss"] = max(state["pss"], int(line.split()[1]))
            except OSError:
                pass
            time.sleep(0.03)

    thread = threading.Thread(target=sample, daemon=True)
    thread.start()

    def finish():
        state["stop"] = True
        thread.join(timeout=1)
        return {"peak_rss_kib": state["rss"], "peak_pss_kib": state["pss"]}

    return finish


def run_backend(binary, venv, revision, scratch, pg_native, backend):
    tag = "postgres" if backend == "postgres" else "sqlite"
    db_ctx = fixtures.database(pg_native, True) if backend == "postgres" else contextlib.nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    with tempfile.TemporaryDirectory(dir=scratch, prefix=f"beacon-capacity-{tag}-") as raw:
        root = pathlib.Path(raw)
        providers = root / "providers"
        providers.mkdir()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=revision), providers)
        port = bench.free_port()
        origin = f"http://127.0.0.1:{port}"
        with db_ctx as db_env:
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root),
                "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
                "BOARD_DATA_DIR": str(root / "data"), "BOARD_STORAGE_DRIVER": "local",
                "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port), "BOARD_PUBLIC_URL": origin,
                "BOARD_AUTH_PROVIDER_ROOT": str(providers),
                "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
                "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
                "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
                "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
                "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "5",
                "BLOOD_WORKERS": "8", **db_env,
            }
            bench.operator(binary, "migrate", root, env, 60)
            proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
            with bench.serve(binary, root, env, port, 60, grace=25) as (proc, *_, port, origin):
                finish_memory = peak_memory(proc.pid)
                owner_tabs = []
                member_tabs = []
                try:
                    owner = bench.Browser(port)
                    base, _ = owner.login(proof, 60)
                    ws = base.rsplit("/", 1)[1]
                    owner_cookie = "; ".join(k + "=" + v for k, v in owner.cookies.items())
                    owner.json_call(base + "/channels", "POST", {"path": "general"})
                    root_msg = owner.json_call(base + "/messages", "POST",
                                               {"channel": "general", "text": "capacity root", "id": "capacity-root"})["message"]
                    inv = owner.json_call("/api/invitations/issue", "POST",
                                          {"workspaceId": ws, "email": "member@example.invalid", "role": "member"})
                    member, member_base = login_invite(port, ws, inv["token"], "member")
                    assert member_base == base
                    member_cookie = "; ".join(k + "=" + v for k, v in member.cookies.items())
                    inv2 = owner.json_call("/api/invitations/issue", "POST",
                                           {"workspaceId": ws, "email": "member@example.invalid", "role": "member"})
                    extra, _ = login_invite(port, ws, inv2["token"], "same-member-email")
                    extra_cookie = "; ".join(k + "=" + v for k, v in extra.cookies.items())

                    def open_group(cookie, count):
                        tabs = [Stream(port, base + "/events/stream", cookie) for _ in range(count)]
                        assert all(t.status == 200 for t in tabs), [t.status for t in tabs]
                        return tabs

                    owner_tabs = open_group(owner_cookie, STREAM_PER_USER)
                    member_tabs = open_group(member_cookie, STREAM_PER_USER)
                    assert len(owner_tabs) + len(member_tabs) == STREAM_TOTAL
                    for cookie, label in ((owner_cookie, "per-user"), (member_cookie, "member"),
                                          (extra_cookie, "total")):
                        status, body, headers = bench.request(
                            port, base + "/events/stream", "GET", None,
                            {"Accept": "text/event-stream", "Cookie": cookie}, 10)
                        assert status == 429, (label, status, body[:100])
                        retry = next((v for k, v in headers if k.lower() == "retry-after"), None)
                        assert retry == "1", (label, retry)

                    up_headers = {**owner.headers(True), "Content-Type": "application/octet-stream",
                                  "X-Board-Channel": "general", "X-Board-Filename": "capacity.bin"}
                    payload = bytes(range(256)) * 256
                    read_headers = {**owner.headers(), "Accept": "application/json"}

                    def ordinary(i):
                        kind = i % 4
                        if kind == 0:
                            st, raw, _ = bench.request(port, base + "/channels", "GET", None, read_headers, 30)
                            assert st == 200, ("read channels", st, raw[:120])
                        elif kind == 1:
                            st, raw, _ = bench.request(port, base + "/messages?channel=general", "GET", None, read_headers, 30)
                            assert st == 200, ("read messages", st, raw[:120])
                        elif kind == 2:
                            body = json.dumps({"re": root_msg["id"], "text": f"ordinary {i}", "id": f"ordinary-{i}"}).encode()
                            st, raw, _ = bench.request(port, base + "/messages", "POST", body, owner.headers(True), 30)
                            # Main's CREATE_MESSAGE returns 201 Created (plasma.blood:503),
                            # matching pinned Board serve.ts CREATED 'post' -> 201.
                            assert st == 201, ("write message", st, raw[:120])
                        else:
                            st, raw, _ = bench.request(port, base + "/attachments", "POST", payload, up_headers, 30)
                            assert st == 201, ("upload", st, raw[:120])
                            attachment = json.loads(raw)["attachment"]
                            url = base + "/attachments/" + attachment["id"]
                            st, raw, _ = bench.request(port, url, "GET", None, owner.headers(), 30)
                            assert st == 200 and raw == payload, ("download", st, len(raw))
                        return kind

                    with ThreadPoolExecutor(max_workers=4) as pool:
                        results = list(pool.map(ordinary, range(12)))
                    assert results == [i % 4 for i in range(12)], results

                    # With all streams open, five worst-case upload reservations fill the
                    # 512 MiB body budget; ordinary reads continue and the next upload gets
                    # 503 + Retry-After. Closing mid-body holds release at the deadline.
                    stalled = []
                    try:
                        for _ in range(5):
                            s = socket.create_connection(("127.0.0.1", port), timeout=5)
                            s.settimeout(5)
                            s.sendall((
                                f"POST {base}/attachments HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                                f"Cookie: {owner_cookie}\r\nOrigin: {origin}\r\nX-Board-CSRF: {owner.csrf}\r\n"
                                "Content-Type: application/octet-stream\r\nX-Board-Channel: general\r\n"
                                "X-Board-Filename: stall.bin\r\nContent-Length: 104857600\r\n\r\n"
                            ).encode())
                            stalled.append(s)
                        time.sleep(0.25)
                        st, raw, _ = bench.request(port, base + "/channels", "GET", None, read_headers, 10)
                        assert st == 200, ("read during body budget", st, raw[:120])
                        st, raw, _ = bench.request(port, base + "/attachments", "POST", b"ok", up_headers, 10)
                        assert st == 201, ("small upload during body budget", st, raw[:120])
                        large_headers = {
                            "Cookie": owner_cookie, "Origin": origin, "X-Board-CSRF": owner.csrf,
                            "Content-Type": "application/octet-stream", "X-Board-Channel": "general",
                            "X-Board-Filename": "stall-6.bin", "Content-Length": "104857600",
                        }
                        st, resp_headers = header_status(port, "POST", base + "/attachments", large_headers)
                        assert st == 503 and resp_headers.get("retry-after") == "1", \
                            ("body budget refusal", st, resp_headers)
                    finally:
                        for s in stalled:
                            s.close()
                    deadline = time.monotonic() + 8
                    while True:
                        st, raw, _ = bench.request(port, base + "/attachments", "POST", b"ok", up_headers, 10)
                        if st == 201:
                            break
                        assert time.monotonic() < deadline, ("body budget did not release", st, raw[:120])
                        time.sleep(0.1)

                    # Rejecting one more stream remains graceful after ordinary activity.
                    status, _, headers = bench.request(
                        port, base + "/events/stream", "GET", None,
                        {"Accept": "text/event-stream", "Cookie": extra_cookie}, 10)
                    assert status == 429
                    assert next((v for k, v in headers if k.lower() == "retry-after"), None) == "1"
                finally:
                    for tab in owner_tabs + member_tabs:
                        tab.close()
                mem = finish_memory()
            print(f"PASS {tag} capacity: limits ordinary_connections={REQ_CONNECTIONS} "
                  f"stream_connections={STREAM_TOTAL} per_user_streams={STREAM_PER_USER} "
                  f"headroom={HEADROOM} total_connections={REQ_CONNECTIONS + STREAM_TOTAL + HEADROOM} "
                  f"max_request_bytes=104857600 body_budget={BODY_BUDGET_BYTES}; "
                  f"opened={STREAM_TOTAL} streams + 12 concurrent reads/writes/upload/download all expected statuses (reads/downloads 200, writes/uploads 201); "
                  f"over-limit stream 429 Retry-After; 5 stalled uploads -> next 503 Retry-After "
                  f"and release after deadline; peak_rss={mem['peak_rss_kib']}KiB "
                  f"peak_pss={mem['peak_pss_kib']}KiB")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--binary", required=True, type=pathlib.Path)
    p.add_argument("--venv", required=True, type=pathlib.Path)
    p.add_argument("--revision", required=True)
    p.add_argument("--scratch", required=True, type=pathlib.Path)
    p.add_argument("--pg-native", type=pathlib.Path)
    p.add_argument("--backend", choices=["sqlite", "postgres", "both"], default="sqlite")
    a = p.parse_args()
    a.binary = a.binary.resolve()
    a.venv = a.venv.resolve()
    a.scratch = a.scratch.resolve()
    if a.backend in ("postgres", "both"):
        assert a.pg_native, "--pg-native is required for postgres"
        a.pg_native = a.pg_native.resolve()
    os.umask(0o077)
    a.scratch.mkdir(parents=True, exist_ok=True)
    backends = ["sqlite", "postgres"] if a.backend == "both" else [a.backend]
    for backend in backends:
        run_backend(a.binary, a.venv, a.revision, a.scratch, a.pg_native, backend)


if __name__ == "__main__":
    main()
