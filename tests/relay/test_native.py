#!/usr/bin/env python3
"""Relay native black-box messaging parity checks against the actual Plasma listener.

Disposable loopback SQLite or PostgreSQL 18 TLS/SCRAM, signed synthetic OIDC
fixture only. No production writes or credentials. Covers channels, message
writes/idempotency, tombstones, reactions, labels, pagination, typing and wire
projection gaps found against vercel/board 4909290067f3c647939959e795be4f6fce93d401.
"""
import argparse, concurrent.futures, hashlib, json, os, secrets, shutil, subprocess, sys, tempfile, time
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit, urlencode, quote

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/d2"))
import bench


@contextmanager
def pg_database(base):
    from fixture import cluster
    from psycopg import sql
    import psycopg
    with cluster(base) as (admin, _):
        def conn(c):
            return psycopg.connect(host=c["host"], hostaddr=c["hostaddr"], port=c["port"], dbname=c["database"], user=c["user"], password=c["password"], sslmode="verify-full", sslrootcert=c["ca"], channel_binding="require", autocommit=True)
        runtime = dict(admin, user="plasma_runtime", database="plasma_fixture", password=secrets.token_urlsafe(36))
        with conn(admin) as db:
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(runtime["user"]), sql.Literal(runtime["password"])))
            db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(runtime["database"]), sql.Identifier(runtime["user"])))
            db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(runtime["database"])))
        dsn = "postgresql://" + quote(runtime["user"], safe="") + ":" + quote(runtime["password"], safe="") + "@" + runtime["host"] + ":" + str(runtime["port"]) + "/" + runtime["database"] + "?" + urlencode({"hostaddr": runtime["hostaddr"], "sslmode": "verify-full", "sslrootcert": runtime["ca"]})
        yield {"BOARD_DB_DRIVER": "postgres", "BOARD_DB_URL": dsn}

def suite(owner, base, port, connection, pg):
    owner_id = owner.json_call("/api/session")["actor"]["id"]
    ws = base.rsplit("/", 1)[1]
    def error(path, status, code, method="GET", body=None, browser=None):
        b = browser or owner
        got, raw, _ = b.call(path, method, body)
        assert got == status, (path, method, got, status, raw[:300])
        assert json.loads(raw)["error"]["code"] == code, (code, raw[:300])
        return json.loads(raw)
    def events():
        with connection() as (db, mark):
            return db.execute(f"SELECT count(*) FROM events").fetchone()[0]
    def channel_paths():
        with connection() as (db, mark):
            return [r[0] for r in db.execute(f"SELECT path FROM channels WHERE workspace_id={mark} ORDER BY path", (ws,)).fetchall()]
    def raw_json(browser, path, method, body, extra=None):
        headers = browser.headers(method != "GET")
        if extra:
            headers.update(extra)
        payload = json.dumps(body).encode() if body is not None else None
        st, raw, _ = bench.request(port, path, method, payload, headers, 30)
        return st, json.loads(raw)
    def refused_all(label, browser, path, body, extra=None):
        st, data = raw_json(browser, path, "POST", body, extra)
        assert st == 403 and data == {"error": {"code": "forbidden", "message": "forbidden"}}, (label, st, data)
        return st, json.dumps(data, sort_keys=True)
    def enroll(code, email, role):
        token = owner.json_call("/api/invitations/issue", "POST", {"workspaceId": ws, "role": role, "email": email})["token"]
        b = bench.Browser(port); b.csrf = b.json_call("/api/session")["csrf"]
        result = b.json_call("/auth/google/start", "POST", {"enrollment": "invite", "workspaceId": ws, "token": token})
        state = parse_qs(urlsplit(result["authorizationUrl"]).query)["state"][0]
        st, _, _ = b.call("/auth/google/callback?" + urlencode({"state": state, "code": code}))
        assert st == 303
        info = b.json_call("/api/session"); assert info["state"] == "signedIn"; b.csrf = info["csrf"]
        return b, info["actor"]["id"]
    member, member_id = enroll("member", "member@example.invalid", "member")
    with connection() as (db, mark):
        db.execute(f"UPDATE actors SET handle={mark} WHERE actor_id={mark}", ("alice", owner_id))
        db.execute(f"UPDATE actors SET handle={mark} WHERE actor_id={mark}", ("bob", member_id))

    def typing_actor(actor_id):
        with connection() as (db, mark):
            row = db.execute(f"SELECT handle,display_name,avatar FROM actors WHERE actor_id={mark}", (actor_id,)).fetchone()
        return {"id": actor_id, "kind": "person", "handle": row[0], "name": row[1], "avatar": row[2]}

    def typing_page(browser, channel=None, **query):
        params = {}
        if channel is not None:
            params["channel"] = channel
        params.update(query)
        return browser.json_call(base + "/typing" + ("?" + urlencode(params) if params else ""))

    def timed_typing(browser, query):
        t0 = time.monotonic()
        body = browser.json_call(base + "/typing?" + urlencode(query))
        return time.monotonic() - t0, body

    # Channels: 201/created true, idempotent ensure 200/created false, cursor,
    # rename same path 400, rename preserves ID/path and rejects collision.
    chans = base + "/channels"
    posts = base + "/messages"
    for path in ("alpha", "beta", "gamma"):
        owner.json_call(chans, "POST", {"path": path})
    status, raw, _ = owner.call(chans, "POST", {"path": "fresh"})
    assert status == 201, (status, raw[:200])
    made = json.loads(raw); assert made["created"] is True and made["channel"]["path"] == "fresh"
    status, raw, _ = owner.call(chans, "POST", {"path": "fresh"})
    assert status == 200, (status, raw[:200])
    again = json.loads(raw); assert again["created"] is False and again["channel"]["id"] == made["channel"]["id"]
    listing = owner.json_call(chans + "?prefix=fresh")
    assert listing["cursor"] and listing["next"] is None and listing["channels"][0]["path"] == "fresh"
    error(chans + "/rename", 400, "invalid_request", "POST", {"from": "alpha", "to": "alpha"})
    owner.json_call(chans + "/rename", "POST", {"from": "beta", "to": "beta-renamed"})
    error(chans + "/rename", 409, "channel_exists", "POST", {"from": "gamma", "to": "beta-renamed"})
    error(chans + "/rename", 404, "channel_not_found", "POST", {"from": "missing-channel", "to": "somewhere"})
    error(chans + "/rename", 400, "invalid_request", "POST", {"from": "beta-renamed", "to": "Not A Channel"})
    auto = owner.json_call(posts, "POST", {"channel": "auto-made", "text": "makes the channel", "id": "auto-made-root"})["message"]
    status, raw, _ = owner.call(chans, "POST", {"path": "auto-made"})
    assert status == 200 and json.loads(raw)["created"] is False and auto["channel"] == "auto-made"
    error(chans, 400, "invalid_request", "POST", {"path": "Not A Channel"})

    # Board channels.test.ts:47-62: a write-only caller gets the same 403 for
    # a channel that exists and one that does not, and posting still starts one.
    def narrowed_call(path, method="POST", body=None, can=None):
        headers = owner.headers(method != "GET")
        if can is not None:
            headers["x-board-can"] = can
        return bench.request(port, path, method, json.dumps(body).encode() if body is not None else None, headers, 30)[:2]
    owner.json_call(chans, "POST", {"path": "feedback/acme"})
    there = narrowed_call(chans, "POST", {"path": "feedback/acme"}, "feedback/=post")
    absent = narrowed_call(chans, "POST", {"path": "feedback/nobody"}, "feedback/=post")
    assert there[0] == 403 and absent[0] == 403, (there, absent)
    assert there[1] == absent[1], (there[1], absent[1])
    assert json.loads(there[1])["error"]["code"] == "forbidden"
    assert owner.json_call(chans + "?prefix=feedback/")["channels"][0]["path"] == "feedback/acme"
    made_reply = owner.json_call(posts, "POST", {"channel": "feedback/nobody", "text": "write-only post still starts one"})
    assert made_reply["message"]["channel"] == "feedback/nobody"
    assert [c["path"] for c in owner.json_call(chans + "?prefix=feedback/")["channels"]] == ["feedback/acme", "feedback/nobody"]
    # Board channels.test.ts:134-149: rename checks manage at both paths before
    # looking either up, including when the source does not exist.
    owner.json_call(chans, "POST", {"path": "ada/notes"})
    owner.json_call(chans, "POST", {"path": "ops"})
    widget = "ada/=manage;ops/=read,post"
    for body in (
        {"from": "ada/notes", "to": "ops/notes"},
        {"from": "ops", "to": "ada/ops"},
        {"from": "ops/nothing", "to": "ada/nothing"},
    ):
        got = narrowed_call(chans + "/rename", "POST", body, widget)
        assert got[0] == 403 and json.loads(got[1])["error"]["code"] == "forbidden", (body, got[1][:200])
    assert narrowed_call(chans + "/rename", "POST", {"from": "ada/notes", "to": "ada/plans"}, widget)[0] == 200
    # Board writes.ts:929-934: both manage checks run before from==to returns 400.
    same = narrowed_call(chans + "/rename", "POST", {"from": "ada/notes", "to": "ada/notes"}, widget)
    assert same[0] == 400 and json.loads(same[1])["error"]["code"] == "invalid_request", same
    same_denied = narrowed_call(chans + "/rename", "POST", {"from": "ops", "to": "ops"}, widget)
    assert same_denied[0] == 403 and json.loads(same_denied[1])["error"]["code"] == "forbidden", same_denied
    assert sorted(c["path"] for c in owner.json_call(chans)["channels"]) == sorted(["alpha", "beta-renamed", "gamma", "fresh", "auto-made", "feedback/acme", "feedback/nobody", "ada/plans", "ops"])

    # Board writes.ts:894-897: an ordinary member with read+post may create a
    # channel and a first post still creates one; rename remains manage-only.
    member_made = member.json_call(chans, "POST", {"path": "member-created"})
    assert member_made["created"] is True and member_made["channel"]["path"] == "member-created"
    member_auto = member.json_call(posts, "POST", {"channel": "member-auto", "text": "member auto creates"})
    assert member_auto["message"]["channel"] == "member-auto"
    # Write-only narrowing is still refused alike for present and absent path.
    write_only = bench.request(port, chans, "POST", json.dumps({"path": "member-created"}).encode(), {**member.headers(True), "x-board-can": "feedback/=post"}, 30)[:2]
    write_only_missing = bench.request(port, chans, "POST", json.dumps({"path": "feedback/missing"}).encode(), {**member.headers(True), "x-board-can": "feedback/=post"}, 30)[:2]
    assert write_only[0] == write_only_missing[0] == 403 and write_only[1] == write_only_missing[1]
    error(chans + "/rename", 403, "forbidden", "POST", {"from": "member-created", "to": "member-renamed"}, browser=member)
    narrow_created = bench.request(port, chans, "POST", json.dumps({"path": "member-narrow"}).encode(), {**member.headers(True), "x-board-can": "member-narrow=read,post"}, 30)[:2]
    assert narrow_created[0] == 201 and json.loads(narrow_created[1])["created"] is True and json.loads(narrow_created[1])["channel"]["path"] == "member-narrow", narrow_created

    # Board writes.ts:894-897: channel create needs read and post at the path,
    # refused alike for existing, hidden and absent paths. Narrowing, board
    # grants, role caps and scopes all clip the same destination permission.
    hidden_exists = "hidden-create"
    owner.json_call(chans, "POST", {"path": hidden_exists})
    with connection() as (db, mark):
        db.execute(f"UPDATE channels SET visibility={mark} WHERE workspace_id={mark} AND path={mark}", ("restricted", ws, hidden_exists))
    existing_target = "fresh"
    missing_target = "narrow-missing"
    targets = [existing_target, hidden_exists, missing_target]
    paths_before = channel_paths()
    for label, can in (
        ("narrowed read only", "*=read"),
        ("narrowed post only", "*=post"),
        ("narrowed other path", "somewhere-else=read,post"),
    ):
        responses = [refused_all(label, member, chans, {"path": target}, {"x-board-can": can}) for target in targets]
        assert len({r for r in responses}) == 1, (label, responses)
        assert channel_paths() == paths_before, label
    for target in targets:
        st, data = raw_json(member, chans, "POST", {"path": target}, {"x-board-can": f"*=read,post;{target}="})
        assert st == 403 and data == {"error": {"code": "forbidden", "message": "forbidden"}}, (target, st, data)
    assert channel_paths() == paths_before

    # Board writes.ts:186: a first post checks post at the destination, while
    # Plasma still requires stored authority (role, board/grant, scopes) to
    # hold read+post there. Caller-owned narrowing therefore allows post-only
    # creation, but read-only, other-path and empty narrowing do not.
    st, data = raw_json(member, posts, "POST", {"channel": "narrow-auto", "text": "read and post creates"}, {"x-board-can": "narrow-auto=read,post"})
    assert st == 201 and data["message"]["channel"] == "narrow-auto", (st, data)
    # Test: write-only caller gets 201 with the blind view and no readable
    # fields beyond it; caller narrowed to post only.
    st, data = raw_json(member, posts, "POST", {"channel": "auto-post-only", "text": "post only narrowing creates"}, {"x-board-can": "*=post"})
    assert st == 201 and data["message"]["channel"] == "auto-post-only", (st, data)
    auto_id = data["message"]["id"]
    assert data["message"]["text"] == "post only narrowing creates"
    assert "auto-post-only" in channel_paths()
    st, data = raw_json(member, posts + "/" + auto_id, "GET", None, {"x-board-can": "*=post"})
    assert st == 404 and data == {"error": {"code": "message_not_found", "message": "message_not_found"}}, (st, data)
    st, data = raw_json(member, posts + "?channel=auto-post-only", "GET", None, {"x-board-can": "*=post"})
    assert st == 200 and data["messages"] == [], (st, data)
    auto_before = channel_paths()
    for path, can in (
        ("auto-read-only", "*=read"),
        ("auto-other-path", "somewhere-else=read,post"),
        ("auto-neither", f"*=read,post;auto-neither="),
    ):
        st, data = raw_json(member, posts, "POST", {"channel": path, "text": "must not create"}, {"x-board-can": can})
        assert st == 403 and data == {"error": {"code": "forbidden", "message": "forbidden"}}, (path, st, data)
        assert channel_paths() == auto_before, path
    with connection() as (db, mark):
        assert db.execute(f"SELECT count(*) FROM messages WHERE workspace_id={mark} AND text='must not create'", (ws,)).fetchone()[0] == 0
    owner.json_call(chans, "POST", {"path": "post-only-existing"})
    st, data = raw_json(member, posts, "POST", {"channel": "post-only-existing", "text": "existing needs post only"}, {"x-board-can": "post-only-existing=post"})
    assert st == 201 and data["message"]["channel"] == "post-only-existing", (st, data)

    # A second member exercises stored board grants and viewer caps.
    intruder, intruder_id = enroll("intruder", "intruder@example.invalid", "member")
    with connection() as (db, mark):
        intruder_uid = db.execute(f"SELECT user_id FROM actors WHERE actor_id={mark}", (intruder_id,)).fetchone()[0]
    # Stored grant over the same hidden area: existing hidden and missing paths
    # are indistinguishable for both create and first-post creation.
    hidden_area_existing = "feedback/existing"
    hidden_area_missing = "feedback/missing"
    owner.json_call(chans, "POST", {"path": hidden_area_existing})
    with connection() as (db, mark):
        db.execute(f"UPDATE channels SET visibility={mark} WHERE workspace_id={mark} AND path={mark}", ("restricted", ws, hidden_area_existing))
    area_grant = owner.json_call(base + "/grants", "POST", {
        "principals": [{"kind": "user", "userId": intruder_uid}], "can": {"feedback/": ["post"]},
    })["grant"]
    area_fields = base + "/grants/" + area_grant["id"]
    area_before = channel_paths()
    st1, data1 = raw_json(intruder, chans, "POST", {"path": hidden_area_existing})
    st2, data2 = raw_json(intruder, chans, "POST", {"path": hidden_area_missing})
    assert st1 == st2 == 403 and data1 == data2 == {"error": {"code": "forbidden", "message": "forbidden"}}, (st1, data1, st2, data2)
    assert channel_paths() == area_before
    st1, data1 = raw_json(intruder, posts, "POST", {"channel": hidden_area_existing, "text": "hidden stored grant"})
    st2, data2 = raw_json(intruder, posts, "POST", {"channel": hidden_area_missing, "text": "hidden stored grant"})
    assert st1 == st2 == 404 and data1 == data2 == {"error": {"code": "channel_not_found", "message": "channel_not_found"}}, (st1, data1, st2, data2)
    assert channel_paths() == area_before
    with connection() as (db, mark):
        assert db.execute(f"SELECT count(*) FROM messages WHERE workspace_id={mark} AND text='hidden stored grant'", (ws,)).fetchone()[0] == 0
    owner.json_call(area_fields + "/revoke", "POST", {})

    grant = owner.json_call(base + "/grants", "POST", {
        "principals": [{"kind": "user", "userId": intruder_uid}], "can": {"*": ["read"]},
    })["grant"]
    grant_id = grant["id"]
    grant_fields = base + "/grants/" + grant_id
    paths_before_grants = channel_paths()
    for label, can in (
        ("board read only", {"*": ["read"]}),
        ("board post only", {"*": ["post"]}),
        ("board neither", {"*": []}),
        ("board other path", {"*": ["read"], "other-board": ["read", "post"]}),
    ):
        if label != "board read only":
            owner.json_call(grant_fields + "/update", "POST", {"can": can})
        responses = [refused_all(label, intruder, chans, {"path": target}) for target in targets]
        assert len({r for r in responses}) == 1, (label, responses)
        after_paths = channel_paths()
        assert after_paths == paths_before_grants, (label, paths_before_grants, after_paths)
    owner.json_call(grant_fields + "/update", "POST", {"can": {"*": ["read", "post"]}})
    before_existing = channel_paths()
    st, data = raw_json(intruder, chans, "POST", {"path": existing_target})
    assert st == 200 and data["created"] is False and data["channel"]["id"] == made["channel"]["id"], (st, data)
    st, data = raw_json(intruder, chans, "POST", {"path": "grant-made"})
    assert st == 201 and data["created"] is True and data["channel"]["path"] == "grant-made", (st, data)
    st, data = raw_json(intruder, chans, "POST", {"path": hidden_exists})
    assert st == 403 and data == {"error": {"code": "forbidden", "message": "forbidden"}}, (st, data)
    assert channel_paths() == sorted(before_existing + ["grant-made"])
    owner.json_call(grant_fields + "/revoke", "POST", {})

    # Test: authority lost between insert and response gives 404. The DB
    # trigger fires after the message insert, before the response view; the
    # committed message remains, but read_created revalidates and refuses.
    owner_uid = None
    with connection() as (db, mark):
        owner_uid = db.execute(f"SELECT user_id FROM actors WHERE actor_id={mark}", (owner_id,)).fetchone()[0]
    owner.json_call(chans, "POST", {"path": "authority-lost-channel"})
    authority_grant = owner.json_call(base + "/grants", "POST", {
        "principals": [{"kind": "user", "userId": owner_uid}], "can": {"*": ["read", "post"]},
    })["grant"]
    authority_gid = authority_grant["id"]
    escaped = authority_gid.replace("'", "''")
    try:
        with connection() as (db, mark):
            if pg:
                db.execute("CREATE OR REPLACE FUNCTION relay_authority_lost() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.text='authority lost' THEN UPDATE board_grant_can SET permissions=0,written=0 WHERE workspace_id=NEW.workspace_id AND grant_id='" + escaped + "'; END IF; RETURN NEW; END $$")
                db.execute("CREATE TRIGGER relay_authority_lost AFTER INSERT ON messages FOR EACH ROW EXECUTE FUNCTION relay_authority_lost()")
            else:
                db.execute("CREATE TRIGGER relay_authority_lost AFTER INSERT ON messages WHEN NEW.text='authority lost' BEGIN UPDATE board_grant_can SET permissions=0,written=0 WHERE workspace_id=NEW.workspace_id AND grant_id='" + escaped + "'; END")
        st, data = raw_json(owner, posts, "POST", {"channel": "authority-lost-channel", "text": "authority lost"})
        assert st == 404 and data == {"error": {"code": "channel_not_found", "message": "channel_not_found"}}, (st, data)
        with connection() as (db, mark):
            assert db.execute(f"SELECT count(*) FROM messages WHERE workspace_id={mark} AND text='authority lost'", (ws,)).fetchone()[0] == 1
    finally:
        with connection() as (db, mark):
            if pg:
                db.execute("DROP TRIGGER IF EXISTS relay_authority_lost ON messages")
                db.execute("DROP FUNCTION IF EXISTS relay_authority_lost()")
            else:
                db.execute("DROP TRIGGER IF EXISTS relay_authority_lost")
        owner.json_call(base + "/grants/" + authority_gid + "/revoke", "POST", {})

    # A viewer cannot create even with read+post narrowing; no row is written.
    with connection() as (db, mark):
        db.execute(f"UPDATE memberships SET role={mark} WHERE workspace_id={mark} AND user_id={mark}", ("viewer", ws, intruder_uid))
    viewer_before = channel_paths()
    for extra in (None, {"x-board-can": "*=read,post"}):
        st, data = raw_json(intruder, chans, "POST", {"path": "viewer-made"}, extra)
        assert st == 403 and data == {"error": {"code": "forbidden", "message": "forbidden"}}, (extra, st, data)
    assert channel_paths() == viewer_before

    # Posts, replies, noSync, mentions response, idempotency including label order.
    first_events = events()
    status, raw, _ = owner.call(posts, "POST", {"channel": "alpha", "text": "root", "id": "root-key", "labels": {"z": "last", "a": "first"}})
    assert status == 201, (status, raw[:200])
    root = json.loads(raw)["message"]
    assert root["noSync"] is False and root["by"] == {"actor": owner_id, "principal": owner_id, "profile": None}
    assert root["author"]["id"] == owner_id and root["author"]["kind"] == "person" and root["author"]["verified"] is True
    assert "via" not in root["author"]
    assert root["labels"] == {"a": "first", "z": "last"} and root["reactions"] == {}
    assert events() == first_events + 1
    # Same labels in another JSON key order are the same idempotent request.
    replay = owner.json_call(posts, "POST", {"channel": "alpha", "text": "root", "id": "root-key", "labels": {"a": "first", "z": "last"}})
    assert replay["message"]["id"] == root["id"] and events() == first_events + 1
    # Same author and place replays the landed post regardless of changed text.
    replay_changed = owner.json_call(posts, "POST", {"channel": "alpha", "text": "changed", "id": "root-key"})["message"]
    assert replay_changed["id"] == root["id"] and replay_changed["text"] == root["text"] and events() == first_events + 1
    # Concurrent identical keyed posts serialize to one effect and all replay it.
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as race_pool:
        raced = list(race_pool.map(lambda _: owner.call(posts, "POST", {
            "channel": "alpha", "text": "concurrent keyed root", "id": "concurrent-key"}), range(6)))
    assert all(st == 201 for st, _, _ in raced), [st for st, _, _ in raced]
    raced_ids = {json.loads(raw)["message"]["id"] for _, raw, _ in raced}
    assert len(raced_ids) == 1 and events() == first_events + 2
    with connection() as (db, mark):
        assert db.execute(f"SELECT count(*) FROM messages WHERE message_id={mark}", (next(iter(raced_ids)),)).fetchone()[0] == 1
        assert db.execute(f"SELECT count(*) FROM idempotency WHERE idempotency_key={mark}", ("concurrent-key",)).fetchone()[0] == 1
    reply_raw = owner.call(posts, "POST", {"re": root["id"], "text": "reply", "id": "reply-key", "noSync": True})
    reply = json.loads(reply_raw[1])["message"]; assert reply["noSync"] is True and reply["re"] == root["id"] and reply["replyTo"] is None
    assert owner.json_call(base + "/posts/reply-key")["message"]["id"] == reply["id"]
    # Board post-id.test.ts:18-39: another author cannot reuse the id, and the
    # same author in another place gets 409 duplicate_id.
    error(posts, 409, "duplicate_id", "POST", {"channel": "alpha", "text": "theirs", "id": "root-key"}, browser=member)
    profile_headers = owner.headers(True)
    profile_headers["x-board-profile"] = "Replay"
    pst, praw, _ = bench.request(port, posts, "POST", json.dumps({"channel": "alpha", "text": "profile copy", "id": "root-key"}).encode(), profile_headers, 30)
    assert pst == 409 and json.loads(praw)["error"]["code"] == "duplicate_id", (pst, praw[:200])
    error(posts, 409, "duplicate_id", "POST", {"re": root["id"], "text": "other place", "id": "root-key"})
    # Same place after edit and delete replays the current landed message.
    edit_post = owner.json_call(posts, "POST", {"channel": "alpha", "text": "before edit", "id": "replay-edit"})["message"]
    edited = owner.json_call(posts + "/" + edit_post["id"] + "/edit", "POST", {"text": "after edit", "revision": edit_post["revision"]})["message"]
    retry_edit = owner.json_call(posts, "POST", {"channel": "alpha", "text": "changed text", "id": "replay-edit"})["message"]
    assert retry_edit["id"] == edit_post["id"] and retry_edit["text"] == "after edit"
    deleted = owner.json_call(posts + "/" + edit_post["id"] + "/delete", "POST", {"revision": edited["revision"]})["message"]
    retry_deleted = owner.json_call(posts, "POST", {"channel": "alpha", "text": "changed text", "id": "replay-edit"})["message"]
    assert retry_deleted["id"] == edit_post["id"] and retry_deleted["deleted"] is True
    # A row written before this change (old canonical digest) still replays.
    old_row = owner.json_call(posts, "POST", {"channel": "alpha", "text": "old digest row", "id": "old-digest-key"})["message"]
    old_digest = hashlib.sha256(json.dumps(["post.create", "channel", "alpha", "old digest row"], separators=(",", ":")).encode()).hexdigest()
    with connection() as (db, mark):
        stored = db.execute(f"SELECT request_digest FROM idempotency WHERE workspace_id={mark} AND actor_id={mark} AND operation={mark} AND idempotency_key={mark}", (ws, owner_id, "post.create", "old-digest-key")).fetchone()[0]
    assert stored == old_digest, (stored, old_digest)
    old_replay = owner.json_call(posts, "POST", {"channel": "alpha", "text": "old digest changed", "id": "old-digest-key"})["message"]
    assert old_replay["id"] == old_row["id"] and old_replay["text"] == "old digest row"
    # A caller who lost read gets no content from a replay.
    owner.json_call(chans, "POST", {"path": "lost-read"})
    owner.json_call(posts, "POST", {"channel": "lost-read", "text": "secret old body", "id": "lost-read-key"})["message"]
    with connection() as (db, mark):
        db.execute(f"UPDATE channels SET visibility={mark} WHERE workspace_id={mark} AND path={mark}", ("restricted", ws, "lost-read"))
    lst, lraw, _ = owner.call(posts, "POST", {"channel": "lost-read", "text": "secret retry", "id": "lost-read-key"})
    assert lst == 404 and json.loads(lraw)["error"]["code"] in {"channel_not_found", "message_not_found"}, (lst, lraw[:200])
    assert b"secret old body" not in lraw and b"secret retry" not in lraw
    # Board a2.ts:772-774 and tasks.test.ts:222-224: a plain non-task post
    # replayed through task create is duplicate_id.
    plain_task = owner.json_call(posts, "POST", {"channel": "alpha", "text": "plain not task", "id": "plain-task-key"})["message"]
    error(base + "/tasks", 409, "duplicate_id", "POST", {"channel": "alpha", "text": "make task", "id": "plain-task-key"})
    # Board reply-after.test.ts:48-55: replay happens before after is checked,
    # so a stale, other-thread or unknown after still returns the landed reply.
    anchor = owner.json_call(posts, "POST", {"channel": "alpha", "text": "replay anchor", "id": "replay-anchor"})["message"]
    other_anchor = owner.json_call(posts, "POST", {"channel": "alpha", "text": "other anchor", "id": "replay-other"})["message"]
    landed_reply = owner.json_call(posts, "POST", {"re": anchor["id"], "text": "on it", "after": anchor["id"], "id": "step-1"})["message"]
    owner.json_call(posts, "POST", {"re": anchor["id"], "text": "me too"})
    for after in (anchor["id"], other_anchor["id"], "not-a-message"):
        replayed = owner.json_call(posts, "POST", {"re": anchor["id"], "text": "changed retry", "after": after, "id": "step-1"})["message"]
        assert replayed["id"] == landed_reply["id"] and replayed["text"] == "on it"
    error(posts, 400, "invalid_after", "POST", {"re": anchor["id"], "text": "new", "after": "not-a-message", "id": "step-2"})
    error(posts, 400, "invalid_request", "POST", {"channel": "alpha", "text": "x", "noSync": "yes"})
    # Board-reserved client IDs: UUIDv8, sync: and another principal's key:.
    error(posts, 400, "invalid_request", "POST", {"channel": "alpha", "text": "x", "id": "00000000-0000-8000-8000-000000000000"})
    error(posts, 400, "invalid_request", "POST", {"channel": "alpha", "text": "x", "id": "sync:abc"})
    error(posts, 400, "invalid_request", "POST", {"channel": "alpha", "text": "x", "id": "key:someone-else:" + "a" * 32})
    own_key = "key:" + owner_id + ":" + "b" * 32
    assert owner.json_call(posts, "POST", {"channel": "alpha", "text": "keyed", "id": own_key})["message"]["id"]
    assert owner.json_call(base + "/posts/" + quote(own_key, safe=""))["message"]["text"] == "keyed"
    # Mentions response on post and edit: canonical atom and mentions outcome.
    mraw = owner.json_call(posts, "POST", {"channel": "alpha", "text": "hello @bob and @nobody", "id": "mention-key"})
    assert "@[" + member_id + "]" in mraw["message"]["text"] and "@nobody" in mraw["message"]["text"]
    assert any(m["written"] == "@bob" and m["actor"]["id"] == member_id for m in mraw["mentions"])
    assert any(m["written"] == "@nobody" and m["actor"] is None for m in mraw["mentions"])
    mraw2 = owner.json_call(posts, "POST", {"channel": "alpha", "text": "plain mention form", "id": "mention-none"})
    assert "mentions" not in mraw2

    # A missing or hidden channel reads as an empty page with a tail cursor;
    # events accept that same cursor (the conformance start), and posting
    # creates the channel and resumes from it.
    absent = owner.json_call(posts + "?channel=never-there")
    assert absent["messages"] == [] and isinstance(absent["cursor"], str) and absent["cursor"]
    absent_threads = owner.json_call(base + "/threads?channel=never-there")
    assert absent_threads["threads"] == [] and absent_threads["older"] is None and isinstance(absent_threads["cursor"], str) and absent_threads["cursor"]
    late = owner.json_call(posts, "POST", {"channel": "never-there", "text": "created after start", "id": "late-created"})["message"]
    late_page = owner.json_call(posts + "?channel=never-there&after=" + quote(absent["cursor"]))
    assert [m["id"] for m in late_page["messages"]] == [late["id"]]
    started = owner.json_call(base + "/events?channel=never-there&after=" + quote(absent["cursor"]))
    assert any(e["type"] == "message.posted" and e["message"]["id"] == late["id"] for e in started["events"])

    # Empty message page cursor is non-null and resumes at the first later post.
    empty = owner.json_call(posts + "?channel=beta-renamed")
    assert empty["messages"] == [] and isinstance(empty["cursor"], str) and empty["cursor"]
    later = owner.json_call(posts, "POST", {"channel": "beta-renamed", "text": "first after empty"})["message"]
    resumed = owner.json_call(posts + "?channel=beta-renamed&after=" + quote(empty["cursor"]))
    assert [m["id"] for m in resumed["messages"]] == [later["id"]] and resumed["cursor"]
    # A malformed short cursor still fails invalid_cursor.
    error(posts + "?channel=beta-renamed&after=not-a-cursor", 400, "invalid_cursor")

    # Default channel page is 50; forward raw message ID accepted; newest window oldest first.
    bulk = []
    for i in range(55):
        bulk.append(owner.json_call(posts, "POST", {"channel": "gamma", "text": f"bulk {i}", "id": f"bulk-{i}"})["message"]["id"])
    default_page = owner.json_call(posts + "?channel=gamma")
    assert len(default_page["messages"]) == 50 and [m["id"] for m in default_page["messages"]] == bulk[-50:]
    assert default_page["older"]
    forward = owner.json_call(posts + "?channel=gamma&limit=3&after=" + quote(bulk[0]))
    assert [m["id"] for m in forward["messages"]] == bulk[1:4]
    raw_forward = owner.json_call(posts + "?channel=gamma&limit=2&after=" + quote(bulk[1]))
    assert [m["id"] for m in raw_forward["messages"]] == bulk[2:4]
    # Documented Plasma additive before/label extensions stay; other unknown
    # parameters remain invalid_request.
    back = owner.json_call(posts + "?channel=gamma&limit=8&before=" + quote(default_page["older"]))
    assert [m["id"] for m in back["messages"]] == bulk[0:5] and back["older"] is None
    error(posts + "?channel=gamma&after=" + quote(bulk[0]) + "&before=" + quote(default_page["older"]), 400, "invalid_request")
    error(posts + "?channel=gamma&text=x", 400, "invalid_request")
    error(posts + "?channel=gamma&unknown=x", 400, "invalid_request")

    # Thread replies: empty thread has non-null cursor, default returns >100, last/null summaries.
    t = owner.json_call(posts, "POST", {"channel": "gamma", "text": "thread with replies", "id": "thread-root"})["message"]
    thread0 = owner.json_call(posts + "/" + t["id"])
    assert thread0["replies"] == [] and isinstance(thread0["cursor"], str) and thread0["cursor"]
    reps = []
    for i in range(103):
        reps.append(owner.json_call(posts, "POST", {"re": t["id"], "text": f"r{i}", "id": f"tr-{i}"})["message"])
    whole = owner.json_call(posts + "/" + t["id"])
    assert len(whole["replies"]) == 103 and whole["cursor"]
    after0 = owner.json_call(posts + "/" + t["id"] + "?after=" + quote(thread0["cursor"]) + "&limit=2")
    assert [r["text"] for r in after0["replies"]] == ["r0", "r1"] and after0["cursor"]
    after_mid = owner.json_call(posts + "/" + t["id"] + "?after=" + quote(reps[50]["id"]) + "&limit=2")
    assert [r["id"] for r in after_mid["replies"]] == [reps[51]["id"], reps[52]["id"]]
    newest = owner.json_call(posts + "/" + t["id"] + "?limit=2")
    assert newest["message"]["id"] == t["id"] and [r["id"] for r in newest["replies"]] == [reps[101]["id"], reps[102]["id"]]
    assert newest["older"]
    # Web client behavior: GET /messages/:id?limit=100 then ?limit=100&before=older.
    web_newest = owner.json_call(posts + "/" + t["id"] + "?limit=100")
    assert [r["id"] for r in web_newest["replies"]] == [r["id"] for r in reps[3:]] and web_newest["older"]
    web_older = owner.json_call(posts + "/" + t["id"] + "?limit=100&before=" + quote(web_newest["older"]))
    assert [r["id"] for r in web_older["replies"]] == [r["id"] for r in reps[:3]] and web_older["older"] is None
    error(posts + "/" + t["id"] + "?after=" + quote(reps[0]["id"]) + "&before=" + quote(newest["older"]), 400, "invalid_request")
    # Wrong-thread after is invalid_request; an unknown after message is message_not_found.
    error(posts + "/" + t["id"] + "?after=" + quote(root["id"]), 400, "invalid_request")
    error(posts + "/" + t["id"] + "?after=not-a-message", 404, "message_not_found")

    # Reply after-fence counts tombstones: a deleted newest reply is still the anchor;
    # replying after an older message once a newer (even deleted) one exists conflicts.
    ar = owner.json_call(posts, "POST", {"channel": "alpha", "text": "anchor root", "id": "anchor-root"})["message"]
    a1 = owner.json_call(posts, "POST", {"re": ar["id"], "text": "a1", "id": "anchor-a1"})["message"]
    a2 = owner.json_call(posts, "POST", {"re": ar["id"], "text": "a2", "after": a1["id"], "id": "anchor-a2"})["message"]
    owner.json_call(posts + "/" + a2["id"] + "/delete", "POST", {"revision": a2["revision"]})
    error(posts, 409, "newer_message", "POST", {"re": ar["id"], "text": "behind deleted", "after": a1["id"]})
    a3 = owner.json_call(posts, "POST", {"re": ar["id"], "text": "a3", "after": a2["id"], "id": "anchor-a3"})["message"]
    assert a3["re"] == ar["id"]
    error(posts, 409, "newer_message", "POST", {"re": ar["id"], "text": "late", "after": a2["id"]})

    # Thread paging back by older/before, each thread once, and refusing both directions.
    owner.json_call(chans, "POST", {"path": "paged"})
    paged = []
    for i in range(3):
        paged.append(owner.json_call(posts, "POST", {"channel": "paged", "text": f"paged {i}", "id": f"paged-{i}"})["message"]["id"])
    pfirst = owner.json_call(base + "/threads?channel=paged&limit=2")
    assert len(pfirst["threads"]) == 2 and isinstance(pfirst["older"], str)
    psecond = owner.json_call(base + "/threads?channel=paged&before=" + quote(pfirst["older"]) + "&limit=50")
    assert len(psecond["threads"]) == 1 and psecond["older"] is None
    pseen = [x["message"]["id"] for x in pfirst["threads"] + psecond["threads"]]
    assert sorted(pseen) == sorted(paged)
    error(base + "/threads?channel=paged&before=" + quote(pfirst["older"]) + "&after=x", 400, "invalid_request")

    # Threads summary: last is null for zero replies, latest for replies, deleted reply ignored/count drops.
    created = owner.json_call(posts, "POST", {"channel": "alpha", "text": "lonely root", "id": "lonely"})
    lonely = created["message"]
    summaries = owner.json_call(base + "/threads?channel=alpha&limit=500")["threads"]
    row = next(x for x in summaries if x["message"]["id"] == lonely["id"])
    assert row["replies"] == 0 and row["last"] is None
    r1 = owner.json_call(posts, "POST", {"re": lonely["id"], "text": "only reply", "id": "lonely-r1"})["message"]
    row = next(x for x in owner.json_call(base + "/threads?channel=alpha&limit=500")["threads"] if x["message"]["id"] == lonely["id"])
    assert row["replies"] == 1 and row["last"]["id"] == r1["id"]
    owner.json_call(posts + "/" + r1["id"] + "/delete", "POST", {"revision": r1["revision"]})
    row = next(x for x in owner.json_call(base + "/threads?channel=alpha&limit=500")["threads"] if x["message"]["id"] == lonely["id"])
    assert row["replies"] == 0 and row["last"] is None

    # Edit/tombstone: editedAt unchanged on delete, idempotent second delete, revision/version.
    ev_before = events()
    edited = owner.json_call(posts + "/" + reply["id"] + "/edit", "POST", {"text": "reply edited", "revision": reply["revision"]})
    assert edited["ok"] is True and edited["message"]["text"] == "reply edited" and edited["message"]["editedAt"] is not None
    assert edited["message"]["revision"] == reply["revision"] + 1
    e_at = edited["message"]["editedAt"]
    revision = edited["message"]["revision"]
    tomb = owner.json_call(posts + "/" + reply["id"] + "/delete", "POST", {"revision": revision})["message"]
    assert tomb["deleted"] and tomb["text"] == "" and tomb["labels"] == {} and tomb["reactions"] == {} and tomb["attachments"] == [] and tomb["blocks"] == []
    assert tomb["editedAt"] == e_at and tomb["revision"] == revision + 1
    ev_tomb = events()
    # Never-edited message keeps editedAt null when deleted.
    fresh2 = owner.json_call(posts, "POST", {"channel": "alpha", "text": "never edited", "id": "never-edited"})["message"]
    gone2 = owner.json_call(posts + "/" + fresh2["id"] + "/delete", "POST", {"revision": fresh2["revision"]})["message"]
    assert gone2["deleted"] and gone2["editedAt"] is None
    # Board allows a delete with no body and no JSON content-type.
    bare = owner.json_call(posts, "POST", {"channel": "alpha", "text": "bodyless delete", "id": "bodyless-delete"})["message"]
    bare_headers = owner.headers(True)
    bare_headers.pop("Content-Type", None)
    st, raw, _ = bench.request(port, posts + "/" + bare["id"] + "/delete", "POST", None, bare_headers, 30)
    assert st == 200 and json.loads(raw)["ok"] is True and json.loads(raw)["message"]["deleted"] is True, (st, raw[:200])
    # Bodyless delete must keep every origin/CSRF/header check it has with a body.
    guard = owner.json_call(posts, "POST", {"channel": "alpha", "text": "delete guards"})["message"]
    def raw_delete(headers, body=None):
        status, raw, _ = bench.request(port, posts + "/" + guard["id"] + "/delete", "POST", body, headers, 30)
        return status, raw
    def assert_still_live():
        assert owner.json_call(posts + "/" + guard["id"])["message"]["deleted"] is False
    full_headers = owner.headers(True)
    bodyless_headers = {k: v for k, v in full_headers.items() if k.lower() != "content-type"}
    def without(headers, name):
        return {k: v for k, v in headers.items() if k.lower() != name.lower()}
    guard_cases = [
        ("missing csrf", without(bodyless_headers, "X-Board-CSRF"), without(full_headers, "X-Board-CSRF"), 400, "invalid_request"),
        ("wrong csrf", {**bodyless_headers, "X-Board-CSRF": "A" * 43}, {**full_headers, "X-Board-CSRF": "A" * 43}, 403, "forbidden"),
        ("foreign origin", {**bodyless_headers, "Origin": "https://evil.example"}, {**full_headers, "Origin": "https://evil.example"}, 403, "forbidden"),
        ("unexpected content-type", {**full_headers, "Content-Type": "text/plain"}, {**full_headers, "Content-Type": "text/plain"}, 400, "invalid_request"),
        ("content-encoding", {**full_headers, "Content-Encoding": "gzip"}, {**full_headers, "Content-Encoding": "gzip"}, 400, "invalid_request"),
    ]
    for label, h_none, h_body, want_status, want_code in guard_cases:
        bodyless_answer = raw_delete(h_none, None)
        assert_still_live()
        with_body_answer = raw_delete(h_body, b"{}")
        assert_still_live()
        assert bodyless_answer == with_body_answer, (label, bodyless_answer, with_body_answer)
        assert bodyless_answer[0] == want_status, (label, bodyless_answer)
        assert json.loads(bodyless_answer[1])["error"]["code"] == want_code, (label, bodyless_answer)
    # Repeat delete with no revision is a no-op; stale observed revision conflicts; no new event.
    ev_before_repeat = events()
    repeat = owner.json_call(posts + "/" + reply["id"] + "/delete", "POST", {})["message"]
    assert repeat["deleted"] and repeat["revision"] == tomb["revision"] and repeat["version"] == tomb["version"]
    assert events() == ev_before_repeat
    error(posts + "/" + reply["id"] + "/delete", 409, "revision_conflict", "POST", {"revision": revision})
    error(posts + "/" + reply["id"] + "/edit", 400, "message_deleted", "POST", {"text": "late", "revision": tomb["revision"]})
    error(posts + "/" + reply["id"] + "/edit", 409, "revision_conflict", "POST", {"text": "late stale", "revision": revision})
    error(posts + "/" + reply["id"] + "/reactions", 400, "message_deleted", "POST", {"emoji": "eyes"})
    error(posts + "/" + reply["id"] + "/labels", 400, "message_deleted", "POST", {"set": {"x": "y"}})

    # Reactions: canonical alias, idempotent, no version bump on no-op, removal and deletion clearing.
    re_target = owner.json_call(posts, "POST", {"channel": "alpha", "text": "react target", "id": "react-target"})["message"]
    react = posts + "/" + re_target["id"] + "/reactions"
    assert owner.json_call(react, "POST", {"emoji": "+1"}) == {"ok": True}
    cur = owner.json_call(posts + "/" + re_target["id"])["message"]
    assert cur["reactions"] == {"thumbs_up": [owner_id]} and cur["version"] == re_target["version"] + 1 and cur["revision"] == re_target["revision"]
    ev = events()
    assert owner.json_call(react, "POST", {"emoji": "thumbsup"}) == {"ok": True}
    assert owner.json_call(posts + "/" + re_target["id"])["message"]["version"] == cur["version"] and events() == ev
    assert owner.json_call(react, "POST", {"emoji": "thumbsup", "remove": True}) == {"ok": True}
    cur2 = owner.json_call(posts + "/" + re_target["id"])["message"]
    assert cur2["reactions"] == {} and cur2["version"] == cur["version"] + 1 and cur2["revision"] == cur["revision"]
    assert owner.json_call(react, "POST", {"emoji": "eyes", "remove": True}) == {"ok": True}
    assert events() == ev + 1
    error(react, 400, "invalid_request", "POST", {"emoji": "__proto__"})
    error(react, 400, "invalid_request", "POST", {"emoji": "eyes", "actor": member_id})

    # Labels: CAS race, no-op identical write, reserved/author-only and filter semantics.
    lab_target = owner.json_call(posts, "POST", {"channel": "alpha", "text": "label target", "id": "label-target", "labels": {"kind": "tracked"}})["message"]
    lab = posts + "/" + lab_target["id"] + "/labels"
    cur = owner.json_call(posts + "/" + lab_target["id"])["message"]
    ev = events()
    assert owner.json_call(lab, "POST", {"set": {"kind": "tracked"}}) == {"ok": True}
    assert events() == ev and owner.json_call(posts + "/" + lab_target["id"])["message"]["version"] == cur["version"]
    assert owner.json_call(lab, "POST", {"set": {"owner": "alice"}, "if": {"owner": None}}) == {"ok": True}
    cur = owner.json_call(posts + "/" + lab_target["id"])["message"]
    assert cur["labels"]["owner"] == "alice" and cur["version"] == lab_target["version"] + 1 and cur["revision"] == lab_target["revision"]
    assert owner.json_call(lab, "POST", {"set": {"owner": "bob"}, "if": {"owner": "alice"}}) == {"ok": True}
    error(lab, 409, "label_conflict", "POST", {"set": {"owner": "carol"}, "if": {"owner": "alice"}})
    assert owner.json_call(posts + "/" + lab_target["id"])["message"]["labels"]["owner"] == "bob"
    error(posts, 400, "reserved_label", "POST", {"channel": "alpha", "text": "bad label", "labels": {"board.task": "open"}})
    error(lab, 400, "reserved_label", "POST", {"set": {"board.task": "open"}})
    # Other actor cannot change board.author.*; owner may; failed write changes nothing.
    error(lab, 400, "reserved_label", "POST", {"set": {"board.task": "done", "keep": "x"}})
    # A member with label permission cannot set the root author's namespaced label.
    error(lab, 403, "forbidden", "POST", {"set": {"board.author.wake": "none"}}, browser=member)
    assert "keep" not in owner.json_call(posts + "/" + lab_target["id"])["message"]["labels"]
    assert owner.json_call(lab, "POST", {"set": {"board.author.wake": "none"}}) == {"ok": True}
    cur = owner.json_call(posts + "/" + lab_target["id"])["message"]
    assert cur["labels"]["board.author.wake"] == "none"
    # Root labels make replies match; deleting root clears labels and filters no longer find it.
    filtered = owner.json_call(base + "/threads?channel=alpha&label=kind=tracked&limit=500")["threads"]
    assert any(x["message"]["id"] == lab_target["id"] for x in filtered)
    owner.json_call(posts + "/" + lab_target["id"] + "/delete", "POST", {"revision": cur["revision"]})
    filtered = owner.json_call(base + "/threads?channel=alpha&label=kind=tracked&limit=500")["threads"]
    assert all(x["message"]["id"] != lab_target["id"] for x in filtered)
    deleted_read = owner.json_call(posts + "/" + lab_target["id"])["message"]
    assert deleted_read["labels"] == {}
    # Board routes.ts:53-59 / inherited-names.test.ts:56-85: filters accept
    # constructor and any value alternative syntax without write limits, while
    # writes still refuse inherited names.
    error(lab, 400, "invalid_request", "POST", {"set": {"constructor": "x"}})
    owner.json_call(chans, "POST", {"path": "label-filter"})
    lf_msg = owner.json_call(posts, "POST", {"channel": "label-filter", "text": "old constructor label", "id": "lf-msg"})["message"]
    long_val = "x" * 300
    many_val = "|".join(f"v{i}" for i in range(20))
    with connection() as (db, mark):
        for key, value in (("constructor", "open"), ("long", long_val), ("ctl", "a\tb"), ("empty", "")):
            db.execute(f"INSERT INTO labels(workspace_id,message_id,key,value) VALUES({mark},{mark},{mark},{mark})", (ws, lf_msg["id"], key, value))
    def lf_ids(label):
        return [m["message"]["id"] for m in owner.json_call(base + "/threads?channel=label-filter&label=" + quote(label, safe=""))["threads"]]
    assert [m["id"] for m in owner.json_call(posts + "?channel=label-filter&label=constructor")["messages"]] == [lf_msg["id"]]
    assert lf_ids("constructor") == [lf_msg["id"]]
    assert lf_ids("constructor=open") == [lf_msg["id"]]
    assert lf_ids("constructor=closed|open") == [lf_msg["id"]]
    assert lf_ids("long=" + long_val) == [lf_msg["id"]]
    assert lf_ids("ctl=a\tb") == [lf_msg["id"]]
    assert lf_ids("empty=") == [lf_msg["id"]]
    alt_msg = owner.json_call(posts, "POST", {"channel": "label-filter", "text": "alt value", "id": "lf-alt", "labels": {"alt": "v19"}})["message"]
    assert lf_ids("alt=" + many_val) == [alt_msg["id"]]
    error(posts + "?channel=label-filter&label=Bad", 400, "invalid_request")
    error(posts + "?channel=label-filter&label=__proto__", 400, "invalid_request")
    assert lf_ids("constructor=open|") == [lf_msg["id"]]

    # Typing: nested target root, renewal keeps start order, post/delete does not revive, no durable event.
    tint = posts + "/" + t["id"] + "/typing"
    tev = events()
    assert owner.json_call(tint, "POST", {"lease": 120, "status": "  working  "}) == {"targets": []}
    assert member.json_call(posts + "/" + t["id"] + "/typing", "POST", {"lease": 120, "status": "peer"}) == {"targets": []}
    listed = owner.json_call(base + "/typing?channel=gamma")
    assert [x["actor"]["id"] for x in listed["typing"]] == [owner_id, member_id]
    assert listed["typing"][0]["status"] == "working" and listed["typing"][0]["thread"] == t["id"]
    owner.json_call(tint, "POST", {"lease": 120})
    assert owner.json_call(base + "/typing?channel=gamma")["typing"][0].get("status") is None
    assert [x["actor"]["id"] for x in owner.json_call(base + "/typing?channel=gamma")["typing"]] == [owner_id, member_id]
    typed_post = owner.json_call(posts, "POST", {"re": t["id"], "text": "typed and sent", "id": "typed-post"})["message"]
    assert [x["actor"]["id"] for x in owner.json_call(base + "/typing?channel=gamma")["typing"]] == [member_id]
    owner.json_call(posts + "/" + typed_post["id"] + "/delete", "POST", {"revision": typed_post["revision"]})
    assert [x["actor"]["id"] for x in owner.json_call(base + "/typing?channel=gamma")["typing"]] == [member_id]
    assert events() == tev + 2  # typed_post create + delete; no durable typing events
    error(tint, 400, "invalid_request", "POST", {"lease": 0})
    error(tint, 400, "invalid_request", "POST", {"status": " "})

    # Translated Board test/typing.test.ts (pinned 4909290) HTTP cases, plus
    # Board server/a2.ts:953-955: a tombstoned target is 404 message_not_found.
    owner_actor = typing_actor(owner_id)
    member_actor = typing_actor(member_id)
    def typing_root(channel, text):
        return owner.json_call(posts, "POST", {"channel": channel, "text": text})["message"]
    def start_typing(browser, mid, body=None):
        return browser.json_call(posts + "/" + mid + "/typing", "POST", body or {})

    # Exact actor shape, start order, last status, lease expiry, own post clears.
    t_root = typing_root("typing-work", "who takes the flaky test?")
    t_reply = member.json_call(posts, "POST", {"re": t_root["id"], "text": "looking"})["message"]
    initial = typing_page(owner, "typing-work")
    assert initial["typing"] == [] and isinstance(initial["cursor"], str) and initial["cursor"]
    assert owner.json_call(posts + "/" + t_reply["id"] + "/typing", "POST", {"status": "  reading the logs…  ", "lease": 30}) == {"targets": []}
    page = typing_page(owner, "typing-work")
    assert page["typing"] == [{"thread": t_root["id"], "channel": "typing-work", "actor": owner_actor, "status": "reading the logs…"}], page
    assert start_typing(member, t_root["id"], {"lease": 1}) == {"targets": []}
    assert start_typing(owner, t_root["id"], {"lease": 30}) == {"targets": []}
    both = typing_page(member, "typing-work")["typing"]
    assert [(one["actor"]["id"], one.get("status")) for one in both] == [(owner_id, None), (member_id, None)], both
    for one in both:
        assert set(one["actor"]) == {"id", "kind", "handle", "name", "avatar"}, one["actor"]
    time.sleep(1.1)
    assert [one["actor"]["id"] for one in typing_page(owner, "typing-work")["typing"]] == [owner_id]
    member.json_call(posts, "POST", {"re": t_root["id"], "text": "it was the cache"})
    assert len(typing_page(owner, "typing-work")["typing"]) == 1
    owner.json_call(posts, "POST", {"re": t_root["id"], "text": "thanks"})
    assert typing_page(owner, "typing-work")["typing"] == []

    # Lease is 1..120 whole seconds; missing and tombstoned targets are 404.
    limits_root = typing_root("typing-limits", "typing limits")
    for lease in (0, 121, 1.5, "30"):
        st, raw, _ = owner.call(posts + "/" + limits_root["id"] + "/typing", "POST", {"lease": lease})
        assert st == 400, (lease, st, raw[:200])
    assert start_typing(owner, limits_root["id"], {"lease": 120}) == {"targets": []}
    error(posts + "/999/typing", 404, "message_not_found", "POST", {})
    del_root = typing_root("typing-deleted", "deleted typing root")
    del_reply = member.json_call(posts, "POST", {"re": del_root["id"], "text": "reply then deleted"})["message"]
    member.json_call(posts + "/" + del_reply["id"] + "/delete", "POST", {"revision": del_reply["revision"]})
    error(posts + "/" + del_reply["id"] + "/typing", 404, "message_not_found", "POST", {})
    gone_root = typing_root("typing-deleted", "gone root")
    owner.json_call(posts + "/" + gone_root["id"] + "/delete", "POST", {"revision": gone_root["revision"]})
    error(posts + "/" + gone_root["id"] + "/typing", 404, "message_not_found", "POST", {})

    # A held read waits for another list; renewals/expiry/cursors behave.
    wait_root = typing_root("typing-wait", "wait fixture")
    empty = typing_page(owner, "typing-wait")["cursor"]
    took, body = timed_typing(owner, {"channel": "typing-wait", "after": empty, "wait": 0.4})
    assert took >= 0.35 and body == {"typing": [], "cursor": empty}, (took, body)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(timed_typing, owner, {"channel": "typing-wait", "after": empty, "wait": 10})
        time.sleep(0.15)
        member.json_call(posts + "/" + wait_root["id"] + "/typing", "POST", {"status": "writing a fix", "lease": 2})
        took, started = fut.result(timeout=10)
    assert took < 2.0 and started["typing"][0]["thread"] == wait_root["id"] and started["typing"][0]["actor"] == member_actor and started["typing"][0]["status"] == "writing a fix", (took, started)
    writing = started["cursor"]
    assert writing != empty
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(timed_typing, owner, {"channel": "typing-wait", "after": writing, "wait": 0.4})
        time.sleep(0.05)
        member.json_call(posts + "/" + wait_root["id"] + "/typing", "POST", {"status": "writing a fix", "lease": 2})
        took, _ = fut.result(timeout=10)
    assert took >= 0.35, took
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(timed_typing, owner, {"channel": "typing-wait", "after": writing, "wait": 10})
        time.sleep(0.05)
        member.json_call(posts + "/" + wait_root["id"] + "/typing", "POST", {"status": "running the tests", "lease": 1})
        took, said = fut.result(timeout=10)
    assert took < 2.0 and said["typing"][0]["status"] == "running the tests", (took, said)
    took, ended = timed_typing(owner, {"channel": "typing-wait", "after": said["cursor"], "wait": 10})
    assert 0.6 <= took < 3.0 and ended == {"typing": [], "cursor": empty}, (took, ended)
    took, _ = timed_typing(owner, {"channel": "typing-wait", "after": writing, "wait": 10})
    assert took < 0.5, took
    took, _ = timed_typing(owner, {"channel": "typing-wait", "wait": 10})
    assert took < 0.5, took

    # Same status said again with a shorter lease wakes at the new end.
    short_root = typing_root("typing-wait2", "shorter lease fixture")
    empty2 = typing_page(owner, "typing-wait2")["cursor"]
    member.json_call(posts + "/" + short_root["id"] + "/typing", "POST", {"status": "reading", "lease": 30})
    current2 = typing_page(owner, "typing-wait2")["cursor"]
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(timed_typing, owner, {"channel": "typing-wait2", "after": current2, "wait": 10})
        time.sleep(0.1)
        member.json_call(posts + "/" + short_root["id"] + "/typing", "POST", {"status": "reading", "lease": 1})
        took, cut = fut.result(timeout=10)
    assert 0.9 <= took < 4.0 and cut == {"typing": [], "cursor": empty2}, (took, cut)

    # A channel filters to itself; a trailing slash includes its subtree.
    sub_root = typing_root("typing-tree", "tree root")
    under_root = typing_root("typing-tree/infra", "runner is slow")
    apart_root = typing_root("typing-spread", "slides")
    for mid in (sub_root["id"], under_root["id"], apart_root["id"]):
        assert start_typing(owner, mid, {"lease": 30}) == {"targets": []}
    assert [one["channel"] for one in typing_page(owner, "typing-tree")["typing"]] == ["typing-tree"]
    assert [one["channel"] for one in typing_page(owner, "typing-tree/")["typing"]] == ["typing-tree", "typing-tree/infra"]
    assert typing_page(owner, "typing-tree-nowhere")["typing"] == []
    st, raw, _ = owner.call(base + "/typing?channel=" + quote("Not A Channel"), "GET")
    assert st == 400 and json.loads(raw)["error"]["code"] == "invalid_request", (st, raw[:200])
    st, raw, _ = owner.call(base + "/typing?channel=", "GET")
    assert st == 400 and json.loads(raw)["error"]["code"] == "invalid_request", (st, raw[:200])

    # Pinned Board (a2.ts channelMessages cursor, backend-vercel.ts missing
    # channel t:0) uses a monotonic position cursor, not a workspace wall-clock
    # tail. A follower reading an empty/missing channel cursor must still see a
    # later message created in the same millisecond with a smaller random ID,
    # and one whose wall clock stepped back. Direct fixture writes create those
    # rows through the real listener's database so both engines exercise it.
    owner.json_call(chans, "POST", {"path": "tail-seed"})
    owner.json_call(chans, "POST", {"path": "race-empty"})
    with connection() as (db, mark):
        def one(sql, params):
            return db.execute(sql, params).fetchone()[0]
        seed_ch = one(f"SELECT channel_id FROM channels WHERE workspace_id={mark} AND path={mark}", (ws, "tail-seed"))
        empty_ch = one(f"SELECT channel_id FROM channels WHERE workspace_id={mark} AND path={mark}", (ws, "race-empty"))
        cred = one(f"SELECT credential_id FROM messages WHERE workspace_id={mark} AND actor_id={mark} LIMIT 1", (ws, owner_id))
        max_ms = int(one(f"SELECT COALESCE(MAX(created_ms),0) FROM messages WHERE workspace_id={mark}", (ws,)))
    tail_ms = max_ms + 1000
    seed_id = "z" * 43
    def insert_direct(mid, ch, ms, text):
        with connection() as (db, mark):
            db.execute(
                f"INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,root_id,reply_to_id,actor_id,credential_id,grant_id,on_behalf_of_user_id,text,created_ms,edited_ms,deleted,version,revision) "
                f"VALUES({mark},{mark},{mark},{mark},NULL,NULL,{mark},{mark},NULL,NULL,{mark},{mark},NULL,{mark},1,1)",
                (ws, mid, ch, mid, owner_id, cred, text, ms, False))
    insert_direct(seed_id, seed_ch, tail_ms, "tail seed")
    empty_before = owner.json_call(posts + "?channel=race-empty")
    missing_before = owner.json_call(posts + "?channel=race-missing")
    assert empty_before["messages"] == [] and missing_before["messages"] == []
    owner.json_call(chans, "POST", {"path": "race-missing"})
    with connection() as (db, mark):
        missing_ch = db.execute(f"SELECT channel_id FROM channels WHERE workspace_id={mark} AND path={mark}", (ws, "race-missing")).fetchone()[0]
    empty_same, empty_back = "a" * 43, "b" * 43
    missing_same, missing_back = "c" * 43, "d" * 43
    insert_direct(empty_same, empty_ch, tail_ms, "same ms smaller id")
    insert_direct(empty_back, empty_ch, tail_ms - 1, "clock stepped back")
    insert_direct(missing_same, missing_ch, tail_ms, "same ms smaller id")
    insert_direct(missing_back, missing_ch, tail_ms - 1, "clock stepped back")
    empty_after = owner.json_call(posts + "?channel=race-empty&after=" + quote(empty_before["cursor"]))
    assert [m["id"] for m in empty_after["messages"]] == [empty_back, empty_same]
    missing_after = owner.json_call(posts + "?channel=race-missing&after=" + quote(missing_before["cursor"]))
    assert [m["id"] for m in missing_after["messages"]] == [missing_back, missing_same]
    # An empty/missing channel's cursor belongs to its principal and workspace;
    # another principal's events read refuses it as invalid_cursor.
    assert owner.json_call(base + "/events?channel=race-empty&after=" + quote(empty_before["cursor"]))["events"] == []
    error(base + "/events?channel=race-empty&after=" + quote(empty_before["cursor"]), 400, "invalid_cursor", browser=member)

    # A caught-up forward reader keeps its after position when no rows match:
    # the next poll is still empty, and a later post arrives exactly once.
    owner.json_call(chans, "POST", {"path": "poll-caught"})
    caught = [
        owner.json_call(posts, "POST", {"channel": "poll-caught", "text": f"caught {i}", "id": f"caught-{i}"})["message"]
        for i in range(2)
    ]
    caught_page = owner.json_call(posts + "?channel=poll-caught")
    assert [m["id"] for m in caught_page["messages"]] == [m["id"] for m in caught]
    caught_empty1 = owner.json_call(posts + "?channel=poll-caught&after=" + quote(caught_page["cursor"]))
    assert caught_empty1["messages"] == [] and isinstance(caught_empty1["cursor"], str) and caught_empty1["cursor"]
    caught_empty2 = owner.json_call(posts + "?channel=poll-caught&after=" + quote(caught_empty1["cursor"]))
    assert caught_empty2["messages"] == [] and isinstance(caught_empty2["cursor"], str) and caught_empty2["cursor"]
    caught_events_empty = owner.json_call(base + "/events?channel=poll-caught&after=" + quote(caught_empty2["cursor"]))
    assert caught_events_empty["events"] == [] and isinstance(caught_events_empty["cursor"], str) and caught_events_empty["cursor"]
    caught3 = owner.json_call(posts, "POST", {"channel": "poll-caught", "text": "caught new", "id": "caught-new"})["message"]
    caught_next = owner.json_call(posts + "?channel=poll-caught&after=" + quote(caught_empty2["cursor"]))
    assert [m["id"] for m in caught_next["messages"]] == [caught3["id"]]
    caught_events_next = owner.json_call(base + "/events?channel=poll-caught&after=" + quote(caught_events_empty["cursor"]))
    assert [e["message"]["id"] for e in caught_events_next["events"] if e["type"] == "message.posted"] == [caught3["id"]]

    # Same for a label filter that currently matches no newer message: the
    # caught-up cursor must not rewind to the old matching message.
    owner.json_call(chans, "POST", {"path": "poll-label"})
    matched = owner.json_call(posts, "POST", {
        "channel": "poll-label", "text": "label match", "id": "label-match", "labels": {"topic": "match"},
    })["message"]
    owner.json_call(posts, "POST", {"channel": "poll-label", "text": "label other", "id": "label-other"})
    label_query = "?channel=poll-label&label=topic=match"
    label_page = owner.json_call(posts + label_query)
    assert [m["id"] for m in label_page["messages"]] == [matched["id"]] and label_page["cursor"]
    label_empty1 = owner.json_call(posts + label_query + "&after=" + quote(label_page["cursor"]))
    assert label_empty1["messages"] == [] and label_empty1["cursor"]
    label_empty2 = owner.json_call(posts + label_query + "&after=" + quote(label_empty1["cursor"]))
    assert label_empty2["messages"] == [] and label_empty2["cursor"]
    label_events_empty = owner.json_call(base + "/events?channel=poll-label&label=topic=match&after=" + quote(label_empty2["cursor"]))
    assert label_events_empty["events"] == []
    label_new = owner.json_call(posts, "POST", {
        "channel": "poll-label", "text": "label new", "id": "label-new", "labels": {"topic": "match"},
    })["message"]
    label_next = owner.json_call(posts + label_query + "&after=" + quote(label_empty2["cursor"]))
    assert [m["id"] for m in label_next["messages"]] == [label_new["id"]]
    label_events_next = owner.json_call(base + "/events?channel=poll-label&label=topic=match&after=" + quote(label_events_empty["cursor"]))
    assert [e["message"]["id"] for e in label_events_next["events"] if e["type"] == "message.posted"] == [label_new["id"]]

    # An empty backward page answers with the board's current position (as
    # pinned Board does) rather than the start, so following its cursor does
    # not replay older messages already on the channel.
    owner.json_call(chans, "POST", {"path": "before-empty"})
    before_kept = [
        owner.json_call(posts, "POST", {
            "channel": "before-empty", "text": f"before {i}", "id": f"before-{i}", "labels": {"tag": "keep"},
        })["message"]
        for i in range(3)
    ]
    before_page = owner.json_call(posts + "?channel=before-empty&label=tag=keep&limit=2")
    assert [m["id"] for m in before_page["messages"]] == [m["id"] for m in before_kept[1:]] and before_page["older"]
    owner.json_call(posts + "/" + before_kept[0]["id"] + "/labels", "POST", {"unset": ["tag"]})
    before_empty = owner.json_call(posts + "?channel=before-empty&label=tag=keep&before=" + quote(before_page["older"]))
    assert before_empty["messages"] == [] and before_empty["older"] is None and before_empty["cursor"]
    time.sleep(0.01)
    before_new = owner.json_call(posts, "POST", {
        "channel": "before-empty", "text": "before new", "id": "before-new", "labels": {"tag": "keep"},
    })["message"]
    before_next = owner.json_call(posts + "?channel=before-empty&label=tag=keep&after=" + quote(before_empty["cursor"]))
    assert [m["id"] for m in before_next["messages"]] == [before_new["id"]]

    # Read-batch projection: thread/channel/threads/search share the same wire
    # view for deleted, blind/noSync, profile, labels, reactions, attachments,
    # narrowed and hidden rows, with no per-reply statement growth.
    owner.json_call(chans, "POST", {"path": "read-batch"})
    owner.json_call(chans, "POST", {"path": "read-batch-hidden"})
    rb_root = owner.json_call(posts, "POST", {
        "channel": "read-batch", "text": "read batch root", "id": "rb-read-root",
        "labels": {"z": "last", "a": "first"},
    })["message"]
    rb_r1 = owner.json_call(posts, "POST", {
        "re": rb_root["id"], "text": "batch reply one", "id": "rb-read-r1", "noSync": True,
    })["message"]
    rb_r2 = owner.json_call(posts, "POST", {
        "re": rb_root["id"], "text": "batch reply two to delete", "id": "rb-read-r2",
    })["message"]
    rb_prof_h = owner.headers(True)
    rb_prof_h["x-board-profile"] = "batch-reader"
    pst, praw, _ = bench.request(port, posts, "POST", json.dumps({
        "re": rb_root["id"], "text": "profile reply", "id": "rb-read-prof",
    }).encode(), rb_prof_h, 30)
    assert pst == 201, (pst, praw[:200])
    rb_prof_id = json.loads(praw)["message"]["id"]
    owner.json_call(posts + "/" + rb_r2["id"] + "/delete", "POST", {"revision": rb_r2["revision"]})
    owner.json_call(posts + "/" + rb_root["id"] + "/reactions", "POST", {"emoji": "+1"})
    owner.json_call(posts + "/" + rb_root["id"] + "/reactions", "POST", {"emoji": "eyes"})
    owner.json_call(posts + "/" + rb_r1["id"] + "/labels", "POST", {"set": {"kind": "tracked"}})
    with connection() as (db, mark):
        rb_ch = db.execute(f"SELECT channel_id FROM channels WHERE workspace_id={mark} AND path={mark}", (ws, "read-batch")).fetchone()[0]
        rb_uid = owner.json_call("/api/session")["actor"]["id"]
        rb_sum = "b" * 64
        db.execute(f"INSERT INTO attachments(workspace_id,attachment_id,owner_actor_id,channel_id,message_id,object_key,name,media_type,expected_size,expected_checksum,size,checksum,status,expires_ms,created_ms) VALUES({mark},{mark},{mark},{mark},{mark},{mark},{mark},{mark},{mark},{mark},{mark},{mark},'attached',{mark},{mark})", (
            ws, "rb-read-att", rb_uid, rb_ch, rb_root["id"], "rb-read/key", "note.txt", "text/plain", 7, rb_sum, 7, rb_sum, 9999999999999, 1,
        ))
    owner.json_call(posts, "POST", {"channel": "read-batch-hidden", "text": "hidden body", "id": "rb-hidden"})
    with connection() as (db, mark):
        db.execute(f"UPDATE channels SET visibility={mark} WHERE workspace_id={mark} AND path={mark}", ("restricted", ws, "read-batch-hidden"))
    rb_list = owner.json_call(posts + "?channel=read-batch&limit=50")["messages"]
    rb_thread_a = owner.json_call(posts + "/" + rb_root["id"] + "?limit=50")
    rb_thread_b = owner.json_call(posts + "/" + rb_root["id"] + "?limit=50")
    assert rb_thread_a["message"] == rb_thread_b["message"] and rb_thread_a["replies"] == rb_thread_b["replies"]
    rb_by_id = {m["id"]: m for m in rb_list}
    for m in rb_thread_a["replies"]:
        assert rb_by_id[m["id"]] == m, (m["id"], rb_by_id.get(m["id"]), m)
    r0 = rb_by_id[rb_root["id"]]
    assert r0["labels"] == {"a": "first", "z": "last"}, r0
    assert r0["reactions"] == {"eyes": [rb_uid], "thumbs_up": [rb_uid]}, r0
    assert r0["attachments"] == [{"id": "rb-read-att", "name": "note.txt", "type": "text/plain", "size": 7}], r0
    assert rb_by_id[rb_r1["id"]]["noSync"] is True and rb_by_id[rb_r1["id"]]["labels"] == {"kind": "tracked"}
    r2 = rb_by_id[rb_r2["id"]]
    assert r2["deleted"] is True and r2["text"] == "" and r2["labels"] == {} and r2["reactions"] == {} and r2["attachments"] == []
    pr = rb_by_id[rb_prof_id]
    assert pr["by"]["profile"] == "batch-reader" and pr["author"]["kind"] == "agent", pr
    rb_threads = owner.json_call(base + "/threads?channel=read-batch&limit=50")["threads"]
    row = next(x for x in rb_threads if x["message"]["id"] == rb_root["id"])
    assert row["message"] == r0 and row["replies"] == 2 and row["last"]["id"] == rb_prof_id, row
    found = owner.json_call(base + "/threads?channel=read-batch&text=root&limit=50")["threads"]
    assert [x["message"]["id"] for x in found] == [rb_root["id"]]
    # Narrowed caller reads only its exact channel; hidden and missing channels
    # answer the same empty page; denied thread read stays 404.
    narrow = {"x-board-can": "read-batch=read"}
    nh, nraw, _ = bench.request(port, posts + "?channel=read-batch-hidden&limit=10", "GET", None, {**owner.headers(), **narrow}, 30)[:3]
    mh, mraw, _ = bench.request(port, posts + "?channel=never-here-narrow&limit=10", "GET", None, {**owner.headers(), **narrow}, 30)[:3]
    assert nh == 200 and mh == 200 and json.loads(nraw)["messages"] == [] and json.loads(mraw)["messages"] == []
    assert json.loads(nraw)["older"] is None and json.loads(mraw)["older"] is None
    th, traw, _ = bench.request(port, posts + "/" + rb_root["id"] + "?limit=10", "GET", None, {**owner.headers(), "x-board-can": "alpha=read"}, 30)[:3]
    assert th == 404 and json.loads(traw)["error"]["code"] in {"message_not_found", "not_found"}, (th, traw[:200])
    # A non-member and a removed member get the same 404 channel_not_found on
    # channel pages and labeled threads; workspace.read is consumed outside the
    # channel refusal catch, matching the old binary on both databases.
    nonmember, nonmember_id = enroll("link", "new@example.invalid", "member")
    with connection() as (db, mark):
        member_user = db.execute(f"SELECT user_id FROM actors WHERE actor_id={mark}", (member_id,)).fetchone()[0]
        nonmember_user = db.execute(f"SELECT user_id FROM actors WHERE actor_id={mark}", (nonmember_id,)).fetchone()[0]
        db.execute(f"UPDATE memberships SET active=FALSE WHERE workspace_id={mark} AND user_id={mark}", (ws, member_user))
        db.execute(f"DELETE FROM memberships WHERE workspace_id={mark} AND user_id={mark}", (ws, nonmember_user))
    for who in (member, nonmember):
        for path in (posts + "?channel=read-batch&limit=10", base + "/threads?channel=read-batch&limit=50"):
            st, raw, _ = bench.request(port, path, "GET", None, who.headers(), 30)
            assert st == 404 and json.loads(raw)["error"]["code"] == "channel_not_found", (path, st, raw[:200])
    print(json.dumps({"relayNative": "pass"}), flush=True)

def main():
    p = argparse.ArgumentParser(); p.add_argument("--binary", type=Path, required=True); p.add_argument("--venv", type=Path, required=True)
    p.add_argument("--revision", required=True); p.add_argument("--pg", type=Path); a = p.parse_args()
    db = pg_database(a.pg) if a.pg else nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    os.umask(0o077)
    with db as envdb, tempfile.TemporaryDirectory() as raw:
        root = Path(raw); provider = root / "provider"; provider.mkdir(); port = bench.free_port()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=a.venv, revision=a.revision), provider)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": raw, "BOARD_DATA_DIR": str(root / "data"), **envdb,
               "BOARD_STORAGE_DRIVER": "local", "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port), "BOARD_PUBLIC_URL": f"http://127.0.0.1:{port}",
               "BOARD_AUTH_PROVIDER_ROOT": str(provider), "BOARD_GOOGLE_CLIENT_ID": "relay-fixture", "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
               "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32), "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32), "BOARD_MIGRATIONS": "auto",
               "BOARD_REQUEST_TIMEOUT_SECONDS": "30", "BLOOD_WORKERS": "8"}
        bench.operator(a.binary.resolve(), "migrate", root, env, 60); proof = bench.operator(a.binary.resolve(), "bootstrap-owner", root, env, 60).decode().strip()
        @contextmanager
        def connection():
            if envdb.get("BOARD_DB_DRIVER") == "postgres":
                import psycopg
                with psycopg.connect(envdb["BOARD_DB_URL"]) as d: yield d, "%s"
            else:
                import sqlite3
                from contextlib import closing
                with closing(sqlite3.connect(root / "data/board.sqlite3")) as d:
                    with d: yield d, "?"
        with bench.process([a.binary.resolve(), "serve"], root, env, port, 60, grace=25) as (proc, *_):
            owner = bench.Browser(port); base, _ = owner.login(proof, 60); suite(owner, base, port, connection, envdb.get("BOARD_DB_DRIVER") == "postgres")
        assert proc.returncode == 0

if __name__ == "__main__": main()
