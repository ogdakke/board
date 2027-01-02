#!/usr/bin/env python3
"""Native black-box checks for Board-compatible SSE on /events and /me/inbox/events.

Covers browser-session-only SSE headers/frames, Last-Event-ID rules, filters,
last, live delivery, hidden-channel non-disclosure, session revocation during
a held read, grant narrowing during a held read, the separate 8/4 stream pool
and slot release, and the configured deadline close. Runs on SQLite and an
isolated PostgreSQL cluster over disposable local data.
"""
import argparse, contextlib, http.client, json, os, pathlib, re, secrets, socket, sqlite3, subprocess, sys, tempfile, time
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlencode, urlsplit

repo = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/coordinator"))
import bench
import providers as fixtures

SSE_TOTAL = 8
SSE_PER_USER = 4
STREAM_MAX_SECONDS = 3
DEFAULT_REF = pathlib.Path("/home/dw/.t3/worktrees/plasma-swarm/t3-c5be12c0-03fb03e67dde3572/tests/parity/node_modules/@vercel/board/dist/cli.mjs")
DEFAULT_NODE = "/home/dw/.nvm/versions/node/v26.14.0/bin/node"
NODE_BIN = DEFAULT_NODE
REF_DIST = DEFAULT_REF.parent
SCRATCH_ROOT = pathlib.Path("/tmp/opencode")


class Sse:
    """SSE client over one persistent TCP response, parsing complete frames."""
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
        self.body = ""
        if self.status != 200:
            try:
                self.body = self.res.read(500).decode("utf-8", "replace")
            except Exception:
                pass
            self.sock = None
        else:
            self.sock = self.conn.sock or self.res.fp.raw._sock
            if self.sock:
                self.sock.settimeout(timeout)
        self.eof = False

    @property
    def content_type(self):
        return self.headers.get("content-type", "")

    @property
    def cache_control(self):
        return self.headers.get("cache-control", "")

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
                self.eof = True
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

    def frame_with(self, predicate, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            left = max(0.05, deadline - time.monotonic())
            f = self.frame(timeout=left)
            if f is None:
                return None
            if predicate(f):
                return f
        return None

    def until_eof(self, timeout=8):
        frames = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            f = self.frame(timeout=max(0.05, deadline - time.monotonic()))
            if f is None:
                return frames
            frames.append(f)
        raise AssertionError(f"stream did not close within {timeout}s")


def request(port, path, method="GET", body=None, headers=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    h = dict(headers or {})
    if data is not None:
        h.setdefault("Content-Type", "application/json")
    return bench.request(port, path, method, data, h, timeout)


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


def invitation(owner, base, ws, email, role="member"):
    inv = owner.json_call("/api/invitations/issue", "POST",
                          {"workspaceId": ws, "email": email, "role": role})
    return inv["token"]


def cookie_of(browser):
    return "; ".join(k + "=" + v for k, v in browser.cookies.items())


@contextlib.contextmanager
def setup_backend(binary, venv, revision, scratch, pg_native, backend, stream_max_seconds=STREAM_MAX_SECONDS, stream_idle_seconds=5, request_timeout_seconds=30):
    tag = "postgres" if backend == "postgres" else "sqlite"
    db_ctx = fixtures.database(pg_native, True) if backend == "postgres" else contextlib.nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    with tempfile.TemporaryDirectory(dir=scratch, prefix=f"events-sse-{tag}-") as raw:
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
                "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": str(request_timeout_seconds),
                "BOARD_STREAM_IDLE_SECONDS": str(stream_idle_seconds),
                "BOARD_STREAM_MAX_SECONDS": str(stream_max_seconds),
                "BLOOD_WORKERS": "8", **db_env,
            }
            bench.operator(binary, "migrate", root, env, 60)
            proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
            if backend == "postgres":
                import psycopg
                def sql_exec(sql, params=()):
                    with psycopg.connect(db_env["BOARD_DB_URL"], autocommit=True) as c:
                        c.execute(sql.replace("?", "%s"), params)
                def sql_query(sql, params=()):
                    with psycopg.connect(db_env["BOARD_DB_URL"], autocommit=True) as c:
                        return c.execute(sql.replace("?", "%s"), params).fetchall()
            else:
                sqlite_path = root / "data" / "board.sqlite3"
                def sql_exec(sql, params=()):
                    with sqlite3.connect(sqlite_path, timeout=5) as c:
                        c.execute(sql, params)
                def sql_query(sql, params=()):
                    with sqlite3.connect(sqlite_path, timeout=5) as c:
                        return c.execute(sql, params).fetchall()
            with bench.process([binary, "serve"], root, env, port, 60, grace=25) as (proc, *_):
                yield port, origin, proof, sql_exec, sql_query, proc


def expect_headers(s, label):
    assert s.status == 200, (label, s.status, s.body[:300])
    assert s.content_type == "text/event-stream", (label, s.content_type)
    assert s.cache_control == "no-cache, no-transform", (label, s.cache_control)
    assert s.headers.get("x-accel-buffering") == "no", (label, s.headers)
    # Pinned Blood Outcome.Pull writes Connection: close for stream framing.
    assert s.headers.get("connection") == "close", (label, s.headers)
    assert s.headers.get("content-encoding") is None, (label, s.headers)


def open_sse(port, path, cookie=None, headers=None, timeout=6):
    deadline = time.monotonic() + timeout
    while True:
        s = Sse(port, path, cookie, headers)
        if s.status == 200:
            return s
        status, body = s.status, s.body
        s.close()
        if status != 503 or time.monotonic() >= deadline:
            raise AssertionError((path, status, body[:200]))
        time.sleep(0.1)


def first_frames(stream, label):
    f = stream.frame_with(lambda f: "connected" in f["comment"], timeout=5)
    assert f and f["comment"] == ["connected"], (label, f)
    return f


def event_frames(stream, kind, timeout=8):
    f = stream.frame_with(lambda f: f["event"] in (kind, "connected"), timeout=timeout)
    return f


def case_events_basic(port, base, owner, member, cookies, root_msg, sql_exec, sql_query):
    owner_cookie, member_cookie = cookies["owner"], cookies["member"]
    # Non-SSE request stays JSON.
    st, raw, _ = request(port, base + "/events?wait=0", headers={"Cookie": owner_cookie})
    assert st == 200 and "events" in json.loads(raw), (st, raw[:200])

    s = open_sse(port, base + "/events", owner_cookie)
    expect_headers(s, "events open")
    first_frames(s, "events connected")
    first = s.frame(timeout=5)
    assert first and first["id"] and first["data"] == "" and first["comment"] == [], ("empty first page bare id", first)
    start_cursor = first["id"]

    msg = owner.json_call(base + "/messages", "POST",
                          {"channel": "general", "text": "hello live", "id": "sse-hello"})["message"]
    f = s.frame_with(lambda f: f["event"] == "board", timeout=6)
    assert f is not None, "live board event missing"
    data = json.loads(f["data"])
    assert data["type"] == "message.posted" and data["message"]["id"] == msg["id"]
    assert data["message"]["text"] == "hello live"
    assert f["id"] == data["cursor"] and f["id"], (f, data)
    event_cursor = f["id"]
    s.close()

    # Resume exactly with Last-Event-ID.
    missed = owner.json_call(base + "/messages", "POST",
                             {"channel": "general", "text": "missed while away", "id": "sse-missed"})["message"]
    res = open_sse(port, base + "/events", owner_cookie, {"Last-Event-ID": event_cursor})
    expect_headers(res, "events resume")
    first_frames(res, "events resume connected")
    rf = res.frame_with(lambda f: f["event"] == "board", timeout=6)
    assert rf and json.loads(rf["data"])["message"]["id"] == missed["id"], rf
    assert "hello live" not in rf["data"]
    res.close()

    # Malformed Last-Event-ID (empty and over 128) is silently ignored.
    for label, hv in (("empty", ""), ("long", "a" * 129)):
        mal = open_sse(port, base + "/events", owner_cookie, {"Last-Event-ID": hv})
        expect_headers(mal, "events malformed header " + label)
        first_frames(mal, "events malformed header " + label)
        initial = mal.frame(timeout=5)
        assert initial and initial["id"] and initial["data"] == "", (label, initial)
        post = owner.json_call(base + "/messages", "POST",
                               {"channel": "general", "text": f"after {label} header", "id": f"sse-after-{label}"})["message"]
        ff = mal.frame_with(lambda f: f["event"] == "board", timeout=6)
        assert ff and json.loads(ff["data"])["message"]["id"] == post["id"], (label, ff)
        mal.close()

    # Valid Ref-shaped but bad cursor in header is rejected before headers.
    bad = Sse(port, base + "/events", owner_cookie, {"Last-Event-ID": "nope"})
    assert bad.status == 400 and json.loads(bad.body)["error"]["code"] == "invalid_cursor", (bad.status, bad.body)
    bad.close()

    # Malformed query after errors even with a malformed header ignored.
    badq = Sse(port, base + "/events?after=nope", owner_cookie, {"Last-Event-ID": ""})
    assert badq.status == 400 and json.loads(badq.body)["error"]["code"] == "invalid_cursor", (badq.status, badq.body)
    badq.close()

    # First empty page always sends a bare id even when query after equals the current head.
    head = json.loads(request(port, base + "/events?wait=0", headers={"Cookie": owner_cookie})[1])["cursor"]
    same = open_sse(port, base + "/events?after=" + quote(head), owner_cookie)
    expect_headers(same, "events same after")
    first_frames(same, "events same after connected")
    bare = same.frame(timeout=5)
    assert bare and bare["id"] and bare["data"] == "" and bare["comment"] == [], ("same-after empty page must bare id", bare)
    same.close()

    # last= delivers the newest page, then follows live, and a malformed header preserves last.
    l1 = owner.json_call(base + "/messages", "POST",
                         {"channel": "general", "text": "last one", "id": "sse-last-1"})["message"]
    last = open_sse(port, base + "/events?channel=general&last=1", owner_cookie, {"Last-Event-ID": "z" * 129})
    expect_headers(last, "events last")
    first_frames(last, "events last connected")
    lf = last.frame_with(lambda f: f["event"] == "board", timeout=6)
    assert lf and json.loads(lf["data"])["message"]["id"] == l1["id"], lf
    l2 = owner.json_call(base + "/messages", "POST",
                         {"channel": "general", "text": "last two", "id": "sse-last-2"})["message"]
    lf2 = last.frame_with(lambda f: f["event"] == "board", timeout=6)
    assert lf2 and json.loads(lf2["data"])["message"]["id"] == l2["id"], lf2
    last.close()

    # Filters: only matching channel events are framed.
    filt = open_sse(port, base + "/events?channel=general", owner_cookie)
    expect_headers(filt, "events filter")
    first_frames(filt, "events filter connected")
    filt.frame(timeout=5)
    owner.json_call(base + "/messages", "POST",
                    {"channel": "other", "text": "filtered other", "id": "sse-filter-other"})
    good = owner.json_call(base + "/messages", "POST",
                           {"channel": "general", "text": "filtered general", "id": "sse-filter-general"})["message"]
    ff = filt.frame_with(lambda f: f["event"] == "board", timeout=6)
    assert ff and json.loads(ff["data"])["message"]["id"] == good["id"], ff
    assert "filtered other" not in ff["data"]
    filt.close()

    # Hidden restricted channel: member stream never sees secret data, then still receives general.
    hidden = open_sse(port, base + "/events", member_cookie)
    expect_headers(hidden, "member stream")
    first_frames(hidden, "member stream connected")
    hidden.frame(timeout=5)
    owner.json_call(base + "/messages", "POST",
                    {"channel": "secret", "text": "hidden secret content", "id": "sse-secret-2"})
    visible = owner.json_call(base + "/messages", "POST",
                              {"channel": "general", "text": "visible after hidden", "id": "sse-visible"})["message"]
    vf = hidden.frame_with(lambda f: f["event"] == "board", timeout=6)
    assert vf and json.loads(vf["data"])["message"]["id"] == visible["id"], vf
    assert "hidden secret content" not in vf["data"]
    hidden.close()


def owner_ws(base):
    return base.rsplit("/", 1)[1]


def case_inbox(port, base, owner, member, cookies, sql_exec, sql_query):
    member_cookie = cookies["member"]
    owner_cookie = cookies["owner"]
    member.json_call(base + "/me/inbox/follow", "POST", {"channel": "general"})
    st, raw, _ = request(port, base + "/me/inbox/events?wait=0", headers={"Cookie": member_cookie})
    assert st == 200 and "cursor" in json.loads(raw), (st, raw[:200])
    after = json.loads(raw)["cursor"]

    s = open_sse(port, base + "/me/inbox/events?after=" + quote(after), member_cookie)
    expect_headers(s, "inbox open")
    first_frames(s, "inbox connected")
    bare = s.frame(timeout=5)
    assert bare and bare["id"] and bare["data"] == "", ("inbox empty after head must bare id", bare)

    msg = owner.json_call(base + "/messages", "POST",
                          {"channel": "general", "text": "inbox hello", "id": "sse-inbox-hello"})["message"]
    f = s.frame_with(lambda f: f["event"] == "inbox", timeout=8)
    assert f is not None, "inbox event missing"
    data = json.loads(f["data"])
    assert data["type"] == "inbox.item" and data["item"]["last"]["id"] == msg["id"], data
    assert f["id"] == data["cursor"] and f["id"], (f, data)
    cursor = f["id"]
    s.close()

    # Last-Event-ID resumes the inbox route; invalid/malformed header rules hold here too.
    msg2 = owner.json_call(base + "/messages", "POST",
                           {"channel": "general", "text": "inbox missed", "id": "sse-inbox-missed"})["message"]
    res = open_sse(port, base + "/me/inbox/events", member_cookie, {"Last-Event-ID": cursor})
    expect_headers(res, "inbox resume")
    first_frames(res, "inbox resume connected")
    rf = res.frame_with(lambda f: f["event"] == "inbox", timeout=8)
    assert rf and json.loads(rf["data"])["item"]["last"]["id"] == msg2["id"], rf
    res.close()

    for label, hv in (("empty", ""), ("long", "a" * 129)):
        mal = open_sse(port, base + "/me/inbox/events", member_cookie, {"Last-Event-ID": hv})
        expect_headers(mal, "inbox malformed header " + label)
        first_frames(mal, "inbox malformed header " + label)
        init = mal.frame(timeout=5)
        assert init and init["id"] and init["data"] == "", (label, init)
        post = owner.json_call(base + "/messages", "POST",
                               {"channel": "general", "text": f"inbox after {label}", "id": f"sse-inbox-{label}"})["message"]
        ff = mal.frame_with(lambda f: f["event"] == "inbox", timeout=8)
        assert ff and json.loads(ff["data"])["item"]["last"]["id"] == post["id"], (label, ff)
        mal.close()

    bad = Sse(port, base + "/me/inbox/events", member_cookie, {"Last-Event-ID": "nope"})
    assert bad.status == 400 and json.loads(bad.body)["error"]["code"] == "invalid_cursor", (bad.status, bad.body)
    bad.close()
    badq = Sse(port, base + "/me/inbox/events?after=nope", member_cookie, {"Last-Event-ID": ""})
    assert badq.status == 400 and json.loads(badq.body)["error"]["code"] == "invalid_cursor", (badq.status, badq.body)
    badq.close()

    # A snooze that runs out wakes the idle inbox stream without any write.
    st, raw, _ = request(port, base + "/me/inbox/events?wait=0", headers={"Cookie": member_cookie})
    assert st == 200 and "cursor" in json.loads(raw), (st, raw[:200])
    head = json.loads(raw)["cursor"]
    snooze = open_sse(port, base + "/me/inbox/events?after=" + quote(head), member_cookie)
    expect_headers(snooze, "inbox snooze")
    first_frames(snooze, "inbox snooze connected")
    init = snooze.frame(timeout=5)
    assert init and init["id"] and init["data"] == "", init
    until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
    snoozed = member.json_call(base + "/me/inbox/snooze", "POST", {"id": msg["id"], "until": until})
    assert snoozed["item"]["snoozed"] and snoozed["item"]["snoozed"].startswith(until[:19]), snoozed
    sf = snooze.frame_with(lambda f: f["event"] == "inbox", timeout=5)
    assert sf is not None, "snooze change event missing"
    sb = json.loads(sf["data"])
    assert sb["change"] == "snoozed" and sb["item"]["thread"] == msg["id"], sb
    # Move only the stored due time across the read position; no event or head
    # change tells the stream, so the inbox due probe itself must wake it.
    time.sleep(0.1)
    ws = owner_ws(base)
    member_actor = member.json_call("/api/session")["actor"]["id"]
    due_ms = int(time.time() * 1000)
    sql_exec("UPDATE inbox SET snoozed_until_ms=? WHERE workspace_id=? AND actor_id=? AND item_id=?",
             (due_ms, ws, member_actor, msg["id"]))
    woke = snooze.frame_with(lambda f: f["event"] == "inbox" and json.loads(f["data"]).get("change") == "woke", timeout=5)
    assert woke is not None, "snooze expiry wake missing"
    wb = json.loads(woke["data"])
    assert wb["item"]["thread"] == msg["id"] and wb["item"]["snoozed"] is None, wb
    snooze.close()
    print("INBOX snooze wake=1")


def case_revocation(port, base, owner, cookies, sql_exec, sql_query):
    # Fresh session revoked during a held read; a post must not produce a data frame.
    extra, extra_base = login_invite(port, owner_ws(base), invitation(owner, base, owner_ws(base), "intruder@example.invalid"), "intruder")
    extra_cookie = cookie_of(extra)
    head = json.loads(request(port, base + "/events?wait=0", headers={"Cookie": extra_cookie})[1])["cursor"]
    s = open_sse(port, base + "/events?after=" + quote(head), extra_cookie)
    expect_headers(s, "revocation stream")
    first_frames(s, "revocation connected")
    init = s.frame(timeout=5)
    assert init and init["id"] and init["data"] == "", init
    # Let the pump enter its held read, then revoke the session and post.
    time.sleep(0.35)
    st, _, _ = extra.call("/auth/logout", "POST", None)
    assert st in (200, 204), st
    revoked_at = time.monotonic()
    owner.json_call(base + "/messages", "POST",
                    {"channel": "general", "text": "after session revoke", "id": "sse-after-revoke"})
    frames = []
    closed_after = None
    while time.monotonic() - revoked_at < 4:
        f = s.frame(timeout=0.5)
        if f is None:
            closed_after = time.monotonic() - revoked_at
            break
        frames.append(f)
    assert closed_after is not None, "revoked SSE stream stayed open"
    data_frames = [f for f in frames if f["event"] in ("board", "inbox") or f["data"]]
    assert not data_frames, data_frames
    assert closed_after <= 1.0, f"revocation close took {closed_after:.3f}s"
    print(f"REVOCATION session close_ms={closed_after*1000:.1f} frames={frames}")
    s.close()

    # A stream closed by revocation releases its slot.
    head2 = json.loads(request(port, base + "/events?wait=0", headers={"Cookie": cookies["owner"]})[1])["cursor"]
    freed = open_sse(port, base + "/events?after=" + quote(head2), cookies["owner"])
    assert freed.status == 200, freed.status
    freed.close()
    time.sleep(0.4)


def case_grant_narrowing(port, base, owner, member, cookies, sql_exec, sql_query):
    ws = owner_ws(base)
    owner_user = sql_query("SELECT user_id FROM memberships WHERE workspace_id=? AND role='owner'", (ws,))[0][0]
    member_cookie = cookies["member"]
    owner_cookie = cookies["owner"]
    head = json.loads(request(port, base + "/events?wait=0", headers={"Cookie": member_cookie})[1])["cursor"]
    s = open_sse(port, base + "/events?after=" + quote(head), member_cookie)
    expect_headers(s, "narrow stream")
    first_frames(s, "narrow connected")
    initial = s.frame(timeout=5)
    assert initial and initial["id"] and initial["data"] == "", initial
    initial_id = initial["id"]
    # Give the owner a specific full grant, then narrow the default grant to general only.
    created = owner.json_call(base + "/grants", "POST",
                              {"principals": [{"kind": "user", "userId": owner_user}],
                               "can": {"*": "all"}})
    _ = created
    upd = owner.json_call(base + "/grants/default/update", "POST", {"can": {"general": "all"}})
    assert "general" in upd["grant"]["can"], upd
    time.sleep(0.25)
    try:
        hidden_msg = owner.json_call(base + "/messages", "POST",
                                     {"channel": "other", "text": "narrowed away words", "id": "sse-narrow-hidden"})["message"]
        # The stream ends at its configured deadline with a bare cursor and no data frame.
        frames = s.until_eof(timeout=STREAM_MAX_SECONDS + 4)
        data_frames = [f for f in frames if f["event"] in ("board", "inbox") or f["data"]]
        assert not data_frames, data_frames
        bare_ids = [f["id"] for f in frames if f["id"] and not f["data"]]
        assert any(i != initial_id for i in bare_ids), ("no advanced bare cursor", bare_ids, initial_id, frames)
        advanced_id = [i for i in bare_ids if i != initial_id][0]
        # The bare cursor is an opaque sealed position: no channel, thread,
        # author or message id leaks in it.
        assert re.fullmatch(r"[A-Za-z0-9_-]{40,}", advanced_id), advanced_id
        for leak in ("other", "general", "narrowed away words", hidden_msg["id"],
                     hidden_msg["thread"], owner.json_call("/api/session")["actor"]["id"]):
            assert leak not in advanced_id, (leak, advanced_id)
        print(f"REVOCATION grant-narrow data_frames=0 bare_ids={len(bare_ids)} initial={initial_id!r} advanced={advanced_id!r} opaque=1")
    finally:
        owner.json_call(base + "/grants/default/update", "POST", {"can": {"*": "all"}})
        s.close()


def case_idle_access(port, base, owner, member, cookies, sql_exec, sql_query):
    ws = owner_ws(base)
    owner_cookie, member_cookie = cookies["owner"], cookies["member"]

    # Removed workspace membership closes an idle stream within the same bound
    # even when the direct database update does not bump an epoch counter.
    extra, extra_base = login_invite(port, ws, invitation(owner, base, ws, "member@example.invalid"), "same-member-email")
    extra_cookie = cookie_of(extra)
    extra_actor = extra.json_call("/api/session")["actor"]["id"]
    user_id = sql_query("SELECT m.user_id FROM memberships m JOIN actors a ON a.user_id=m.user_id WHERE m.workspace_id=? AND a.actor_id=?", (ws, extra_actor))[0][0]
    head = json.loads(request(port, base + "/events?wait=0", headers={"Cookie": extra_cookie})[1])["cursor"]
    ms = open_sse(port, base + "/events?after=" + quote(head), extra_cookie)
    expect_headers(ms, "membership stream")
    first_frames(ms, "membership connected")
    init = ms.frame(timeout=5)
    assert init and init["id"] and init["data"] == "", init
    time.sleep(0.2)
    sql_exec("UPDATE memberships SET active=FALSE WHERE workspace_id=? AND user_id=?", (ws, user_id))
    removed_at = time.monotonic()
    frames = ms.until_eof(timeout=2.5)
    closed_after = time.monotonic() - removed_at
    assert closed_after <= 1.0, f"membership close took {closed_after:.3f}s"
    assert not [f for f in frames if f["event"] in ("board", "inbox") or f["data"]], frames
    ms.close()
    print(f"IDLE membership close_ms={closed_after*1000:.1f}")

    # A channel made private after the stream opened clips new events and
    # still delivers later visible events once (no leak, no miss).
    owner.json_call(base + "/channels", "POST", {"path": "race-private"})
    head = json.loads(request(port, base + "/events?wait=0", headers={"Cookie": member_cookie})[1])["cursor"]
    priv = open_sse(port, base + "/events?after=" + quote(head), member_cookie)
    expect_headers(priv, "private clip stream")
    first_frames(priv, "private clip connected")
    init = priv.frame(timeout=5)
    assert init and init["id"] and init["data"] == "", init
    sql_exec("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path='race-private'", (ws,))
    owner_actor = owner.json_call("/api/session")["actor"]["id"]
    priv_id = sql_query("SELECT channel_id FROM channels WHERE workspace_id=? AND path='race-private'", (ws,))[0][0]
    sql_exec("INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)", (ws, priv_id, owner_actor))
    hidden = owner.json_call(base + "/messages", "POST",
                             {"channel": "race-private", "text": "hidden private words", "id": "sse-race-hidden"})["message"]
    visible = owner.json_call(base + "/messages", "POST",
                              {"channel": "general", "text": "visible after private", "id": "sse-race-visible"})["message"]
    ev = priv.frame_with(lambda f: f["event"] == "board", timeout=5)
    assert ev is not None, "visible event after private change missing"
    data = json.loads(ev["data"])
    assert data["message"]["id"] == visible["id"], data
    assert hidden["id"] not in ev["data"] and "hidden private words" not in ev["data"], ev
    priv.close()
    print("IDLE private clip=1")

    # Narrowed x-board-can applies on every moved read and clips other channels.
    head = json.loads(request(port, base + "/events?wait=0", headers={"Cookie": owner_cookie})[1])["cursor"]
    narrow = open_sse(port, base + "/events?after=" + quote(head), owner_cookie, {"X-Board-Can": "general=read"})
    expect_headers(narrow, "narrowed stream")
    first_frames(narrow, "narrowed connected")
    init = narrow.frame(timeout=5)
    assert init and init["id"] and init["data"] == "", init
    owner.json_call(base + "/messages", "POST",
                    {"channel": "other", "text": "narrowed away", "id": "sse-can-hidden"})
    allowed = owner.json_call(base + "/messages", "POST",
                              {"channel": "general", "text": "narrowed allowed", "id": "sse-can-allowed"})["message"]
    nev = narrow.frame_with(lambda f: f["event"] == "board", timeout=5)
    assert nev is not None and json.loads(nev["data"])["message"]["id"] == allowed["id"], nev
    assert "narrowed away" not in nev["data"] and "sse-can-hidden" not in nev["data"], nev
    narrow.close()
    print("IDLE can clip=1")

    # A burst crossing multiple pump checks delivers every event once in order.
    head = json.loads(request(port, base + "/events?wait=0", headers={"Cookie": owner_cookie})[1])["cursor"]
    burst = open_sse(port, base + "/events?channel=general&after=" + quote(head), owner_cookie)
    expect_headers(burst, "burst stream")
    first_frames(burst, "burst connected")
    init = burst.frame(timeout=5)
    assert init and init["id"] and init["data"] == "", init
    posted = []
    for i in range(20):
        m = owner.json_call(base + "/messages", "POST",
                            {"channel": "general", "text": f"burst {i}", "id": f"sse-burst-{i}"})["message"]
        posted.append(m["id"])
        time.sleep(0.02)
    got = []
    deadline = time.monotonic() + 10
    while len(got) < len(posted) and time.monotonic() < deadline:
        f = burst.frame_with(lambda f: f["event"] == "board", timeout=max(0.1, deadline - time.monotonic()))
        if f is None:
            break
        got.append(json.loads(f["data"])["message"]["id"])
    assert got == posted, ("burst mismatch", len(got), len(posted), got[:5], got[-5:])
    burst.close()
    print("IDLE burst events=20 unique=1")

    # Near the idle margin the stream still refreshes the session through the
    # full browser revalidation path, so an open stream keeps it alive.
    member_actor = member.json_call("/api/session")["actor"]["id"]
    cred = sql_query("SELECT s.credential_id FROM browser_sessions s JOIN credentials c ON c.credential_id=s.credential_id WHERE c.actor_id=?", (member_actor,))[0][0]
    head = json.loads(request(port, base + "/events?wait=0", headers={"Cookie": member_cookie})[1])["cursor"]
    alive = open_sse(port, base + "/events?after=" + quote(head), member_cookie)
    expect_headers(alive, "refresh stream")
    first_frames(alive, "refresh connected")
    init = alive.frame(timeout=5)
    assert init and init["id"] and init["data"] == "", init
    time.sleep(0.2)
    near = int(time.time() * 1000) + 1500
    sql_exec("UPDATE browser_sessions SET idle_until_ms=? WHERE credential_id=?", (near, cred))
    time.sleep(2.3)
    still = sql_query("SELECT idle_until_ms FROM browser_sessions WHERE credential_id=?", (cred,))[0][0]
    assert still > near + 10000, ("idle session was not refreshed", still, near)
    msg = owner.json_call(base + "/messages", "POST",
                          {"channel": "general", "text": "after idle refresh", "id": "sse-refresh-live"})["message"]
    rf = alive.frame_with(lambda f: f["event"] == "board" and json.loads(f["data"])["message"]["id"] == msg["id"], timeout=5)
    assert rf is not None, "stream did not survive idle refresh"
    alive.close()
    print("IDLE session refresh=1")


def open_extra_stream(port, base, cookie, label):
    head = json.loads(request(port, base + "/events?wait=0", headers={"Cookie": cookie})[1])["cursor"]
    s = open_sse(port, base + "/events?after=" + quote(head), cookie)
    assert s.status == 200, (label, s.status, s.body[:200])
    first_frames(s, label)
    s.frame(timeout=5)
    return s


def wait_for_slot(port, path, cookie, timeout=5):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        cand = Sse(port, path, cookie)
        if cand.status == 200:
            return cand, (time.monotonic() - t0) * 1000
        cand.close()
        time.sleep(0.1)
    return None, (time.monotonic() - t0) * 1000


def case_pool_and_deadline(port, base, owner, member, cookies, sql_exec, sql_query):
    owner_cookie, member_cookie = cookies["owner"], cookies["member"]
    extra, _ = login_invite(port, owner_ws(base), invitation(owner, base, owner_ws(base), "new@example.invalid"), "link")
    extra_cookie = cookie_of(extra)
    opened = []
    try:
        owner_tabs = [open_extra_stream(port, base, owner_cookie, f"pool owner {i}") for i in range(SSE_PER_USER)]
        member_tabs = [open_extra_stream(port, base, member_cookie, f"pool member {i}") for i in range(SSE_PER_USER)]
        opened.extend(owner_tabs + member_tabs)
        assert len(opened) == SSE_TOTAL
        for label, cookie in (("owner per-user", owner_cookie), ("total", extra_cookie)):
            st, raw, headers = request(port, base + "/events",
                                       headers={"Accept": "text/event-stream", "Cookie": cookie})
            assert st == 503, (label, st, raw[:200])
            retry = next((v for k, v in headers if k.lower() == "retry-after"), None)
            assert retry == "1", (label, retry)
            body = json.loads(raw)
            assert set(body.get("error", {}).keys()) == {"code", "message"}, (label, body)
            assert body["error"]["code"] == "rate_limited", (label, raw)
        # Health and ordinary requests still answer normally with every slot full.
        for health in ("/health/live", "/health/ready"):
            st, raw, _ = request(port, health)
            assert st == 200, (health, st, raw[:200])
        # The separate live web stream route and ordinary requests still work.
        web = Sse(port, base + "/events/stream", owner_cookie)
        assert web.status == 200, (web.status, web.body[:200])
        st, raw, _ = request(port, base + "/channels", headers={"Cookie": owner_cookie})
        assert st == 200, (st, raw[:200])
        pool_msg = owner.json_call(base + "/messages", "POST",
                                   {"channel": "general", "text": "pool live web", "id": "sse-pool-web"})["message"]
        wf = web.frame_with(lambda f: f["event"] == "envelope" and
                            json.loads(f["data"])["subject"]["id"] == pool_msg["id"], timeout=8)
        assert wf is not None, "live web stream missed the posted message"
        web.close()

        # Real pinned Board client: full per-user pool gets 503, retries, then
        # receives one event posted while full (nothing lost or duplicated).
        st, raw, _ = request(port, base + "/events?wait=0", headers={"Cookie": owner_cookie})
        cursor = json.loads(raw)["cursor"]
        log_path = SCRATCH_ROOT / f"board-client-{tag_of(port)}.ndjson"
        if log_path.exists(): log_path.unlink()
        proc = subprocess.Popen([
            NODE_BIN, str(repo / "tests/beacon/sse_board_client.mjs"),
            "--module-dir", str(REF_DIST), "--url", f"http://127.0.0.1:{port}{base}",
            "--cookie", owner_cookie, "--after", cursor, "--log", str(log_path)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 5
        saw_503 = False
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                out, err = proc.communicate()
                raise AssertionError(("board client exited before 503", out, err))
            if log_path.exists() and '"status":503' in log_path.read_text():
                saw_503 = True
                break
            time.sleep(0.05)
        assert saw_503, "Board client did not see 503 on full pool"
        owner.json_call(base + "/messages", "POST",
                        {"channel": "general", "text": "queued while full", "id": "sse-queued-while-full"})
        out, err = proc.communicate(timeout=18)
        assert proc.returncode == 0, ("board client failed", out, err)
        result = json.loads(out.strip().splitlines()[-1])
        assert 503 in result["statuses"] and 200 in result["statuses"], result
        assert all(s in (503, 200) for s in result["statuses"]), result
        assert "retrying" in result["states"] and "live" in result["states"], result
        assert len(result["events"]) == 1, result
        assert result["events"][0]["text"] == "queued while full", result
        print(f"BOARDCLIENT statuses={result['statuses']} states={result['states']} events={len(result['events'])}")
        for s in opened:
            s.close()
        opened.clear()

        # Client close and deadline both release their slots.
        batch = [open_extra_stream(port, base, owner_cookie, f"release owner {i}") for i in range(SSE_PER_USER)]
        batch[0].close()
        freed, close_ms = wait_for_slot(port, base + "/events", owner_cookie, timeout=4.5)
        assert freed is not None, "client-close slot not released within 4.5s"
        for s in batch:
            s.close()
        freed.close()
        time.sleep(STREAM_MAX_SECONDS + 0.8)
        deadline_batch = [open_extra_stream(port, base, owner_cookie, f"deadline owner {i}") for i in range(SSE_PER_USER)]
        time.sleep(STREAM_MAX_SECONDS + 0.8)
        after_deadline, deadline_ms = wait_for_slot(port, base + "/events", owner_cookie, timeout=2.0)
        assert after_deadline is not None, "deadline slot not released"
        after_deadline.close()
        for s in deadline_batch:
            s.close()

        # Write error also releases a slot: abort a stream with RST and force a write.
        st, raw, _ = request(port, base + "/events?wait=0", headers={"Cookie": member_cookie})
        head = json.loads(raw)["cursor"]
        raw_sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        raw_sock.settimeout(5)
        raw_sock.sendall((
            f"GET {base}/events?after={quote(head)} HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\nCookie: {member_cookie}\r\n"
            "Accept: text/event-stream\r\n\r\n"
        ).encode())
        got = b""
        while b"\r\n\r\n" not in got:
            chunk = raw_sock.recv(4096)
            if not chunk:
                break
            got += chunk
        import struct
        raw_sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        raw_sock.close()
        owner.json_call(base + "/messages", "POST",
                        {"channel": "general", "text": "after write error", "id": "sse-write-error"})
        replacement, write_ms = wait_for_slot(port, base + "/events", member_cookie, timeout=3.0)
        assert replacement is not None, "write-error slot not released within 3.0s"
        replacement.close()
        print(f"SLOT release close_ms={close_ms:.0f} deadline_ms={deadline_ms:.0f} write_error_ms={write_ms:.0f}")
    finally:
        for s in opened:
            s.close()


def tag_of(_port):
    return os.environ.get("SSE_TEST_TAG", str(_port))


def case_flush_and_ping(port, base, owner, cookies):
    owner_cookie = cookies["owner"]
    t0 = time.monotonic()
    s = open_sse(port, base + "/events", owner_cookie)
    first_frames(s, "flush connected")
    connected_ms = (time.monotonic() - t0) * 1000
    assert connected_ms < 1000, connected_ms
    bare = s.frame(timeout=5)
    assert bare and bare["id"] and bare["data"] == "", bare
    # : connected flushed before the first event; the event follows the post.
    msg = owner.json_call(base + "/messages", "POST",
                          {"channel": "general", "text": "after connected", "id": "sse-after-connected"})["message"]
    ev = s.frame_with(lambda f: f["event"] == "board", timeout=6)
    assert ev is not None and json.loads(ev["data"])["message"]["id"] == msg["id"], ev
    s.close()
    # A fresh idle stream gets its ping around 15 seconds later.
    p = open_sse(port, base + "/events", owner_cookie)
    t_ping = time.monotonic()
    first_frames(p, "ping connected")
    p.frame(timeout=5)
    ping = p.frame_with(lambda f: f["comment"] == ["ping"], timeout=18)
    ping_ms = (time.monotonic() - t_ping) * 1000
    assert ping is not None and ping["data"] == "" and ping["id"] is None, ping
    assert 13000 <= ping_ms <= 18000, ping_ms
    p.close()
    print(f"FLUSH connected_ms={connected_ms:.1f} ping_ms={ping_ms:.1f}")


def run_backend(binary, venv, revision, scratch, pg_native, backend):
    global SCRATCH_ROOT
    tag = "postgres" if backend == "postgres" else "sqlite"
    SCRATCH_ROOT = scratch
    with setup_backend(binary, venv, revision, scratch, pg_native, backend) as (port, origin, proof, sql_exec, sql_query, proc):
        owner = bench.Browser(port)
        base, _ = owner.login(proof, 60)
        ws = owner_ws(base)
        owner_cookie = cookie_of(owner)
        owner.json_call(base + "/channels", "POST", {"path": "general"})
        owner.json_call(base + "/channels", "POST", {"path": "other"})
        owner.json_call(base + "/channels", "POST", {"path": "secret"})
        owner_actor = owner.json_call("/api/session")["actor"]["id"]
        sql_exec("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path='secret'", (ws,))
        secret_id = sql_query("SELECT channel_id FROM channels WHERE workspace_id=? AND path='secret'", (ws,))[0][0]
        sql_exec("INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)",
                 (ws, secret_id, owner_actor))
        root_msg = owner.json_call(base + "/messages", "POST",
                                   {"channel": "general", "text": "seed", "id": "sse-seed"})["message"]
        member, member_base = login_invite(port, ws, invitation(owner, base, ws, "member@example.invalid"), "member")
        assert member_base == base
        cookies = {"owner": owner_cookie, "member": cookie_of(member)}
        case_events_basic(port, base, owner, member, cookies, root_msg, sql_exec, sql_query)
        print(f"PASS {tag} events-sse basic")
        case_inbox(port, base, owner, member, cookies, sql_exec, sql_query)
        print(f"PASS {tag} events-sse inbox")
        case_revocation(port, base, owner, cookies, sql_exec, sql_query)
        print(f"PASS {tag} events-sse revocation")
        case_grant_narrowing(port, base, owner, member, cookies, sql_exec, sql_query)
        print(f"PASS {tag} events-sse grant-narrowing")
        case_idle_access(port, base, owner, member, cookies, sql_exec, sql_query)
        print(f"PASS {tag} events-sse idle-access")
        case_pool_and_deadline(port, base, owner, member, cookies, sql_exec, sql_query)
        print(f"PASS {tag} events-sse pool-deadline")
    assert proc.returncode == 0, f"server did not stop cleanly: {proc.returncode}"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--binary", required=True, type=pathlib.Path)
    p.add_argument("--venv", required=True, type=pathlib.Path)
    p.add_argument("--revision", required=True)
    p.add_argument("--scratch", required=True, type=pathlib.Path)
    p.add_argument("--pg-native", type=pathlib.Path)
    p.add_argument("--node", default=DEFAULT_NODE)
    p.add_argument("--reference-cli", type=pathlib.Path, default=DEFAULT_REF)
    p.add_argument("--backend", choices=["sqlite", "postgres", "both"], default="sqlite")
    a = p.parse_args()
    a.binary = a.binary.resolve()
    a.venv = a.venv.resolve()
    a.scratch = a.scratch.resolve()
    if a.backend in ("postgres", "both"):
        assert a.pg_native, "--pg-native is required for postgres"
        a.pg_native = a.pg_native.resolve()
    os.umask(0o077)
    global NODE_BIN, REF_DIST
    NODE_BIN = a.node
    REF_DIST = a.reference_cli.resolve().parent
    a.scratch.mkdir(parents=True, exist_ok=True)
    for backend in (["sqlite", "postgres"] if a.backend == "both" else [a.backend]):
        run_backend(a.binary, a.venv, a.revision, a.scratch, a.pg_native, backend)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", file=sys.stderr)
        raise
