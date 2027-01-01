#!/usr/bin/env python3
"""Native black-box browser event stream checks over real loopback TCP.

Uses only disposable local data, the established signed A2 fixture provider,
SQLite and optional isolated PostgreSQL. No production host, account or data.
"""
import argparse, contextlib, http.client, json, os, pathlib, secrets, socket, sqlite3, sys, tempfile, time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

repo = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/coordinator"))
import bench
import providers as fixtures

STREAM_TOTAL = 16
STREAM_PER_USER = 8


class Stream:
    """Small SSE client that keeps the socket open and reports exact frames."""
    def __init__(self, port, path, cookie=None, headers=None, timeout=5):
        self.conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        h = {"Accept": "text/event-stream"}
        if cookie:
            h["Cookie"] = cookie
        if headers:
            h.update(headers)
        self.conn.request("GET", path, headers=h)
        self.res = self.conn.getresponse()
        self.status = self.res.status
        self.headers = {k.lower(): v for k, v in self.res.getheaders()}
        self.error_body = ""
        if self.status != 200:
            try:
                self.error_body = self.res.read(300).decode("utf-8", "replace")
            except Exception:
                pass
        self.sock = self.conn.sock
        if self.sock is None:
            try:
                self.sock = self.res.fp.raw._sock
            except Exception:
                self.sock = None
        if self.sock:
            self.sock.settimeout(timeout)
        self.content_type = self.headers.get("content-type", "")
        self.cache_control = self.headers.get("cache-control", "")
        self.vary = self.headers.get("vary", "")

    def close(self):
        try:
            self.res.close()
        except Exception:
            pass
        try:
            self.conn.close()
        except Exception:
            pass
        try:
            if self.sock is not None:
                self.sock.close()
        except Exception:
            pass

    def frame(self, timeout=5):
        """Read one SSE block; returns {event,data,id,comment} or None at EOF."""
        if self.sock:
            self.sock.settimeout(timeout)
        event = "message"
        data = []
        ident = None
        comment = []
        while True:
            raw = self.res.readline()
            if raw == b"":
                return None
            line = raw.decode("utf-8").rstrip("\r\n")
            if line == "":
                if not data and ident is None and not comment and event == "message":
                    continue
                return {"event": event, "data": "\n".join(data), "id": ident,
                        "comment": comment}
            if line.startswith(":"):
                comment.append(line[1:].strip())
            elif line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].strip())
            elif line.startswith("id:"):
                ident = line[3:].strip()
            elif line.startswith("retry:"):
                pass

    def frame_with(self, predicate, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            left = max(0.05, deadline - time.monotonic())
            f = self.frame(timeout=left)
            if f is None:
                raise AssertionError("stream closed before matching frame")
            if predicate(f):
                return f
        raise AssertionError("timed out waiting for matching stream frame")


def reject_check(port, path, headers, want, label):
    status, body, out = bench.request(port, path, "GET", None, headers, 10)
    assert status == want, f"{label}: expected {want}, got {status} {body[:200]!r}"
    if want in (429, 503):
        retry = next((v for k, v in out if k.lower() == "retry-after"), None)
        assert retry and retry.isdigit() and int(retry) >= 1, \
            f"{label}: missing/valid Retry-After on {status}: {out!r}"


def header_status(port, method, path, headers):
    """Send a request head only and read the response status/headers."""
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


def login_invite(port, ws, inviter_ws, token, code):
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


def run_backend(binary, venv, revision, scratch, pg_native, backend):
    tag = "postgres" if backend == "postgres" else "sqlite"
    db_ctx = fixtures.database(pg_native, True) if backend == "postgres" else contextlib.nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    with tempfile.TemporaryDirectory(dir=scratch, prefix=f"beacon-sse-{tag}-") as raw:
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
                "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "30",
                "BOARD_STREAM_IDLE_SECONDS": "5",
                "BLOOD_WORKERS": "8", **db_env,
            }
            bench.operator(binary, "migrate", root, env, 60)
            proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
            if backend == "postgres":
                import psycopg
                def db_exec(sql, params=()):
                    with psycopg.connect(db_env["BOARD_DB_URL"], autocommit=True) as c:
                        c.execute(sql.replace("?", "%s"), params)
                def db_query(sql, params=()):
                    with psycopg.connect(db_env["BOARD_DB_URL"], autocommit=True) as c:
                        return c.execute(sql.replace("?", "%s"), params).fetchall()
            else:
                sqlite_path = root / "data" / "board.sqlite3"
                def db_exec(sql, params=()):
                    with sqlite3.connect(sqlite_path, timeout=5) as c:
                        c.execute(sql, params)
                def db_query(sql, params=()):
                    with sqlite3.connect(sqlite_path, timeout=5) as c:
                        return c.execute(sql, params).fetchall()
            with bench.serve(binary, root, env, port, 60, grace=25) as (proc, *_, port, origin):
                owner = bench.Browser(port)
                base, _ = owner.login(proof, 60)
                ws = base.rsplit("/", 1)[1]
                owner_cookie = "; ".join(k + "=" + v for k, v in owner.cookies.items())
                owner_actor = owner.json_call("/api/session")["actor"]["id"]
                owner.json_call(base + "/channels", "POST", {"path": "general"})
                owner.json_call(base + "/channels", "POST", {"path": "secret"})
                db_exec("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path='secret'", (ws,))
                secret_channel = db_query("SELECT channel_id FROM channels WHERE workspace_id=? AND path='secret'", (ws,))[0][0]
                db_exec("INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)",
                        (ws, secret_channel, owner_actor))
                root_msg = owner.json_call(base + "/messages", "POST",
                                           {"channel": "general", "text": "seed thread", "id": "seed-root"})["message"]

                inv = owner.json_call("/api/invitations/issue", "POST",
                                      {"workspaceId": ws, "email": "member@example.invalid", "role": "member"})
                member, member_base = login_invite(port, ws, ws, inv["token"], "member")
                member_cookie = "; ".join(k + "=" + v for k, v in member.cookies.items())
                assert member_base == base

                # Preconditions and origin/narrowing checks.
                reject_check(port, base + "/events/stream", {"Accept": "text/event-stream"}, 401, "no session")
                reject_check(port, base + "/events/stream",
                             {"Accept": "text/event-stream", "Cookie": owner_cookie,
                              "Origin": "https://evil.example"}, 403, "foreign origin")
                reject_check(port, base + "/events/stream",
                             {"Accept": "text/event-stream", "Cookie": owner_cookie,
                              "Sec-Fetch-Site": "cross-site"}, 403, "cross-site fetch")
                reject_check(port, base + "/events/stream",
                             {"Accept": "text/event-stream", "Cookie": owner_cookie,
                              "X-Board-Can": "general=read"}, 403, "narrowed caller")
                reject_check(port, base + "/events/stream",
                             {"Accept": "text/event-stream", "Cookie": owner_cookie,
                              "X-Board-Profile": "beacon"}, 403, "profile caller")

                # Fresh stream opens at exact connect time; events after that arrive.
                owner_stream = Stream(port, base + "/events/stream", owner_cookie)
                assert owner_stream.status == 200
                assert owner_stream.content_type.startswith("text/event-stream")
                assert owner_stream.cache_control == "no-store, no-transform", owner_stream.cache_control
                assert owner_stream.headers.get("x-accel-buffering") == "no", owner_stream.headers
                assert owner_stream.headers.get("content-encoding") is None, owner_stream.headers
                assert "Cookie" in owner_stream.vary
                member_stream = Stream(port, base + "/events/stream", member_cookie)
                assert member_stream.status == 200
                msg = owner.json_call(base + "/messages", "POST",
                                      {"re": root_msg["id"], "text": "visible reply", "id": "visible-1"})["message"]
                ev = owner_stream.frame_with(lambda f: f["event"] == "envelope")
                env = json.loads(ev["data"])
                assert env["schemaVersion"] == 1 and env["kind"] == "message.created"
                assert env["subject"]["id"] == msg["id"] and env["channelId"] and env["id"]
                assert ev["id"], "envelope carries sealed cursor id"
                cursor = ev["id"]
                mev = member_stream.frame_with(lambda f: f["event"] == "envelope")
                assert json.loads(mev["data"])["subject"]["id"] == msg["id"]

                # Per-event visibility: member never sees the restricted channel event.
                secret = owner.json_call(base + "/messages", "POST",
                                         {"channel": "secret", "text": "hidden secret", "id": "secret-1"})["message"]
                osev = owner_stream.frame_with(lambda f: f["event"] == "envelope")
                assert json.loads(osev["data"])["subject"]["id"] == secret["id"]
                # Member gets the next visible event, proving the stream is still
                # live and the hidden event was skipped without disclosure.
                next_msg = owner.json_call(base + "/messages", "POST",
                                           {"re": root_msg["id"], "text": "second visible", "id": "visible-2"})["message"]
                mev2 = member_stream.frame_with(lambda f: f["event"] == "envelope")
                menv = json.loads(mev2["data"])
                assert menv["subject"]["id"] == next_msg["id"]
                assert menv["channelId"] != json.loads(osev["data"])["channelId"]
                oev2 = owner_stream.frame_with(lambda f: f["event"] == "envelope")
                assert json.loads(oev2["data"])["subject"]["id"] == next_msg["id"]
                cursor = oev2["id"]

                # Reconnect from saved cursor: missed events replay in order, no duplicates, then live continues.
                owner_stream.close()
                member_stream.close()
                miss1 = owner.json_call(base + "/messages", "POST",
                                        {"re": root_msg["id"], "text": "missed one", "id": "missed-1"})["message"]
                miss2 = owner.json_call(base + "/messages", "POST",
                                        {"re": root_msg["id"], "text": "missed two", "id": "missed-2"})["message"]
                resumed = Stream(port, base + "/events/stream", owner_cookie,
                                 {"Last-Event-ID": cursor})
                assert resumed.status == 200
                seen = []
                while len(seen) < 2:
                    f = resumed.frame_with(lambda f: f["event"] in ("envelope", "reset", "closed"))
                    assert f["event"] == "envelope", f
                    seen.append(json.loads(f["data"])["subject"]["id"])
                assert seen == [miss1["id"], miss2["id"]], seen
                assert json.loads(f["data"])["id"]
                live = owner.json_call(base + "/messages", "POST",
                                       {"re": root_msg["id"], "text": "after resume", "id": "resume-1"})["message"]
                fe = resumed.frame_with(lambda f: f["event"] == "envelope")
                assert json.loads(fe["data"])["subject"]["id"] == live["id"]

                # Invalid cursor -> reset cursor_invalid with a fresh id, then close.
                # It must not retire the healthy stream that is already open.
                time.sleep(0.3)
                bad = Stream(port, base + "/events/stream", owner_cookie,
                             {"Last-Event-ID": "not-a-cursor"})
                assert bad.status == 200
                reset = bad.frame_with(lambda f: f["event"] == "reset")
                assert json.loads(reset["data"])["reason"] == "cursor_invalid" and reset["id"]
                assert bad.frame(timeout=3) is None
                bad.close()
                fresh_id = reset["id"]
                bad_live_msg = owner.json_call(base + "/messages", "POST",
                                               {"re": root_msg["id"], "text": "after bad cursor", "id": "after-bad"})["message"]
                kept = resumed.frame_with(lambda f: f["event"] == "envelope", timeout=6)
                assert json.loads(kept["data"])["subject"]["id"] == bad_live_msg["id"], "invalid resume retired a healthy stream"
                resumed.close()

                # Burst: 25 events cross event_limit=8 pages and arrive in order.
                burst = Stream(port, base + "/events/stream", owner_cookie, {"Last-Event-ID": fresh_id})
                # fresh_id was checkpointed before the after-bad event, so the
                # replay begins with that event and then the burst.
                ids = [bad_live_msg["id"]]
                for i in range(25):
                    ids.append(owner.json_call(base + "/messages", "POST",
                                               {"re": root_msg["id"], "text": f"burst {i}", "id": f"burst-{i}"})["message"]["id"])
                got = []
                try:
                    while len(got) < 26:
                        f = burst.frame_with(lambda f: f["event"] in ("envelope", "reset", "closed"), timeout=8)
                        assert f["event"] == "envelope", f
                        got.append(json.loads(f["data"])["subject"]["id"])
                except Exception:
                    print("burst debug got", len(got), got, "ids", ids, flush=True)
                    raise
                assert got == ids, "burst order or completeness mismatch"
                last_cursor = f["id"]

                # Retention gap: a valid cursor below the new floor gets reset then fresh cursor.
                db_exec("UPDATE stream_heads SET retention_floor=last_seq WHERE workspace_id=?", (ws,))
                gap = Stream(port, base + "/events/stream", owner_cookie, {"Last-Event-ID": cursor})
                assert gap.status == 200
                gr = gap.frame_with(lambda f: f["event"] == "reset")
                assert json.loads(gr["data"])["reason"] == "cursor_expired" and gr["id"]
                assert gap.frame(timeout=3) is None
                gap.close()
                owner_stream.close(); member_stream.close(); burst.close()
                # Closed live pull streams occupy their slot until the configured
                # stream idle cleanup (5s in this fixture).
                time.sleep(5.5)

                # Bounded connections: streams have their own 16 total / 8 per-user
                # allowance, independent of the request-body connection budget.
                inv_cap = owner.json_call("/api/invitations/issue", "POST",
                                          {"workspaceId": ws, "email": "intruder@example.invalid", "role": "member"})
                cap_extra, _ = login_invite(port, ws, ws, inv_cap["token"], "intruder")
                cap_extra_cookie = "; ".join(k + "=" + v for k, v in cap_extra.cookies.items())
                def open_group(cookie, count):
                    tabs = []
                    statuses = []
                    for _ in range(count):
                        tab = Stream(port, base + "/events/stream", cookie)
                        statuses.append(tab.status)
                        if tab.status != 200:
                            tab.close()
                            for opened in tabs:
                                opened.close()
                            raise AssertionError(f"could not open {count} streams: {statuses}")
                        tabs.append(tab)
                    return tabs
                owner_tabs = open_group(owner_cookie, STREAM_PER_USER)
                s1, s2 = owner_tabs[0], owner_tabs[1]
                reject_check(port, base + "/events/stream",
                             {"Accept": "text/event-stream", "Cookie": owner_cookie}, 429, "per-user cap")
                member_tabs = open_group(member_cookie, STREAM_PER_USER)
                reject_check(port, base + "/events/stream",
                             {"Accept": "text/event-stream", "Cookie": member_cookie}, 429, "member per-user cap")
                reject_check(port, base + "/events/stream",
                             {"Accept": "text/event-stream", "Cookie": cap_extra_cookie}, 429, "total cap")
                # An invalid resume on a full server must not displace a live tab.
                reject_check(port, base + "/events/stream",
                             {"Accept": "text/event-stream", "Cookie": owner_cookie,
                              "Last-Event-ID": "not-a-cursor"}, 429, "invalid resume must not retire a live tab")
                for tab in member_tabs:
                    tab.close()
                # With streams open, five worst-case upload reservations fill the
                # 512 MiB body budget; ordinary reads stay 200 and the next body
                # request gets 503 + Retry-After instead of exceeding the bound.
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
                    status, body, _ = bench.request(
                        port, base + "/channels", "GET", None, owner.headers(), 10)
                    assert status == 200, ("read during body budget", status, body[:120])
                    upload_headers = {**owner.headers(True), "Content-Type": "application/octet-stream",
                                      "X-Board-Channel": "general", "X-Board-Filename": "small.bin"}
                    status, body, _ = bench.request(
                        port, base + "/attachments", "POST", b"small", upload_headers, 10)
                    assert status == 201, ("small upload during body budget", status, body[:120])
                    large_headers = {
                        "Cookie": owner_cookie, "Origin": origin, "X-Board-CSRF": owner.csrf,
                        "Content-Type": "application/octet-stream", "X-Board-Channel": "general",
                        "X-Board-Filename": "over.bin", "Content-Length": "104857600",
                    }
                    status, resp_headers = header_status(port, "POST", base + "/attachments", large_headers)
                    assert status == 503 and resp_headers.get("retry-after") == "1", \
                        ("body budget", status, resp_headers)
                finally:
                    for s in stalled:
                        s.close()
                tab1_msg = owner.json_call(base + "/messages", "POST",
                                           {"re": root_msg["id"], "text": "cap tab one", "id": "cap-live-1"})["message"]
                frames1 = []
                for tab in owner_tabs:
                    tf = tab.frame_with(lambda f: f["event"] == "envelope")
                    assert json.loads(tf["data"])["subject"]["id"] == tab1_msg["id"]
                    frames1.append(tf)
                t1 = frames1[0]
                t2 = frames1[1]
                assert t1["id"] and t2["id"] and t1["id"] != t2["id"]
                # Reconnecting one tab by its exact sealed cursor retires only that
                # tab's old stream; the peer tabs and their independent read stay live.
                s1_re = Stream(port, base + "/events/stream", owner_cookie,
                               {"Last-Event-ID": t1["id"]})
                assert s1_re.status == 200
                assert s1.frame(timeout=4) is None, "matching reconnect did not retire its own old stream"
                tab2_msg = owner.json_call(base + "/messages", "POST",
                                           {"re": root_msg["id"], "text": "cap tab two", "id": "cap-live-2"})["message"]
                for tab in owner_tabs[1:]:
                    t2b = tab.frame_with(lambda f: f["event"] == "envelope", timeout=6)
                    assert json.loads(t2b["data"])["subject"]["id"] == tab2_msg["id"]
                tre = s1_re.frame_with(lambda f: f["event"] == "envelope", timeout=6)
                assert json.loads(tre["data"])["subject"]["id"] == tab2_msg["id"]
                for tab in owner_tabs:
                    tab.close()
                s1_re.close()
                # Cleanup on disconnect: fresh connection is admitted again.
                t0=time.monotonic(); s4=None
                while time.monotonic()-t0<8:
                    s4 = Stream(port, base + "/events/stream", owner_cookie)
                    if s4.status == 200: break
                    s4.close(); time.sleep(0.1)
                assert s4.status == 200, f"disconnect cleanup took over 8s: {s4.status}"
                s4.close()

                # Heartbeat comment when idle. A fresh connection after disconnect
                # is admitted once the bounded abandoned-stream cleanup expires.
                t0=time.monotonic(); idle=None
                while time.monotonic()-t0<8:
                    idle = Stream(port, base + "/events/stream", member_cookie)
                    if idle.status == 200: break
                    idle.close(); time.sleep(0.1)
                assert idle.status == 200, f"abandoned stream cleanup took over 8s: {idle.status}"
                hb = idle.frame_with(lambda f: "keepalive" in f["comment"], timeout=20)
                assert hb["comment"] == ["keepalive"]
                # Loss of workspace access closes this open stream with access_lost.
                db_exec("UPDATE memberships SET active=FALSE WHERE workspace_id=? AND role='member'", (ws,))
                closef = idle.frame_with(lambda f: f["event"] == "closed", timeout=15)
                assert json.loads(closef["data"])["reason"] == "access_lost"
                assert idle.frame(timeout=3) is None
                idle.close()
                reject_check(port, base + "/events/stream",
                             {"Accept": "text/event-stream", "Cookie": member_cookie}, 403, "lost access reconnect")

                # Database temporarily unavailable while a stream is open:
                # revalidate must close with transient unavailable, never
                # session_ended, and the same session recovers afterwards.
                if backend == "sqlite":
                    db_stream = Stream(port, base + "/events/stream", owner_cookie)
                    assert db_stream.status == 200
                    lock = sqlite3.connect(sqlite_path, timeout=0, isolation_level=None)
                    lock.execute("BEGIN IMMEDIATE")
                    try:
                        cf = db_stream.frame_with(lambda f: f["event"] == "closed", timeout=22)
                        assert json.loads(cf["data"])["reason"] == "unavailable", "DB busy must not sign out"
                        assert db_stream.frame(timeout=3) is None
                    finally:
                        lock.execute("ROLLBACK")
                        lock.close()
                    db_stream.close()
                    recovered = Stream(port, base + "/events/stream", owner_cookie)
                    assert recovered.status == 200
                    rec_msg = owner.json_call(base + "/messages", "POST",
                                               {"re": root_msg["id"], "text": "after db outage", "id": "after-db-outage"})["message"]
                    rf = recovered.frame_with(lambda f: f["event"] == "envelope", timeout=8)
                    assert json.loads(rf["data"])["subject"]["id"] == rec_msg["id"]
                    recovered.close()

                # A second invited session stays valid to hold a stream across shutdown.
                inv2 = owner.json_call("/api/invitations/issue", "POST",
                                       {"workspaceId": ws, "email": "member@example.invalid", "role": "member"})
                extra, extra_base = login_invite(port, ws, ws, inv2["token"], "same-member-email")
                extra_cookie = "; ".join(k + "=" + v for k, v in extra.cookies.items())

                # Sign-out ends an open stream with session_ended, and reconnect is 401.
                signed = Stream(port, base + "/events/stream", owner_cookie)
                assert signed.status == 200
                status, _, _ = owner.call("/auth/logout", "POST", None)
                assert status in (200, 204), status
                ef = signed.frame_with(lambda f: f["event"] == "closed", timeout=15)
                assert json.loads(ef["data"])["reason"] == "session_ended"
                assert signed.frame(timeout=3) is None
                signed.close()
                reject_check(port, base + "/events/stream",
                             {"Accept": "text/event-stream", "Cookie": owner_cookie}, 401, "signed out reconnect")

                # Leaving an open stream must not stop a clean shutdown.
                still = Stream(port, base + "/events/stream", extra_cookie)
                assert still.status == 200, f"shutdown-holder stream status {still.status}: {still.error_body}"
            assert proc.returncode == 0, f"server did not stop cleanly: {proc.returncode}"
            try:
                closed_eof = still.frame(timeout=4)
                assert closed_eof is None, f"shutdown left stream open: {closed_eof}"
            finally:
                still.close()
            print(f"PASS {tag}: SSE auth/origin/narrowing, visibility, cursor resume/reset, burst, retention gap, caps, heartbeat, revoke/access loss, clean stop")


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
    os.umask(0o077)
    a.scratch.mkdir(parents=True, exist_ok=True)
    backends = ["sqlite", "postgres"] if a.backend == "both" else [a.backend]
    for backend in backends:
        run_backend(a.binary, a.venv, a.revision, a.scratch, a.pg_native, backend)


if __name__ == "__main__":
    main()
