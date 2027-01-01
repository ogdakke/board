#!/usr/bin/env python3
"""Relay native black-box messaging parity checks against the actual Plasma listener.

Disposable loopback SQLite or PostgreSQL 18 TLS/SCRAM, signed synthetic OIDC
fixture only. No production writes or credentials. Covers channels, message
writes/idempotency, tombstones, reactions, labels, pagination, typing and wire
projection gaps found against vercel/board 4909290067f3c647939959e795be4f6fce93d401.
"""
import argparse, hashlib, json, os, secrets, shutil, subprocess, sys, tempfile, time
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

def suite(owner, base, port, connection):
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
    # A channel hidden by visibility answers 403 on ensure, not a collision
    # that reveals it exists.
    owner.json_call(chans, "POST", {"path": "hidden-create"})
    with connection() as (db, mark):
        db.execute(f"UPDATE channels SET visibility={mark} WHERE workspace_id={mark} AND path={mark}", ("restricted", ws, "hidden-create"))
    hidden_again = narrowed_call(chans, "POST", {"path": "hidden-create"})
    assert hidden_again[0] == 403 and json.loads(hidden_again[1])["error"]["code"] == "forbidden", hidden_again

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
    nonmember, nonmember_id = enroll("intruder", "intruder@example.invalid", "member")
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
            owner = bench.Browser(port); base, _ = owner.login(proof, 60); suite(owner, base, port, connection)
        assert proc.returncode == 0

if __name__ == "__main__": main()
