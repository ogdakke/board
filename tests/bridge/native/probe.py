#!/usr/bin/env python3
"""Native bridge black-box: external sync, receipts, raw inbox, sources, links, watchers.
Runs against the actual built binary on disposable SQLite and PostgreSQL 18 fixtures.
"""
import argparse, hashlib, json, os, secrets, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

repo = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/b5"))
import bench
from live import database, execute


def err(browser, route, method, want, code, body=None):
    status, raw, _ = browser.call(route, method, body)
    assert status == want, (route, status, want, raw[:200])
    data = json.loads(raw)
    assert data["error"]["code"] == code, (route, data["error"], code)
    return data


def ok(browser, route, method="GET", body=None):
    status, raw, _ = browser.call(route, method, body)
    assert status in (200, 201), (route, method, status, raw[:300])
    return json.loads(raw)


def seconds_harness(browser, base, data_dir, pg, provider, auth_venv, revision, binary):
    port = browser.port
    session = ok(browser, "/api/session")
    ws = session["workspaces"][0]["id"]
    owner = session["actor"]["id"]
    for path in ("integration", "other"):
        ok(browser, base + "/channels", "POST", {"path": path})

    def read(mid):
        return ok(browser, base + "/messages/" + quote(mid, safe=""))["message"]

    def admin(command, *args):
        return execute(data_dir, pg, command, *args)

    # --- watcher registration and sync entries ---
    status, raw, _ = bench.request(port, base + "/watchers", "GET", None, {})
    assert status == 401, status
    sync_entries = [{"key": "slack", "platform": "slack"}, {"key": "github", "platform": "github"}]
    registered = ok(browser, base + "/watchers", "POST", {"watch": {}, "sync": sync_entries})
    canonical = '[["sync",[["github","github"],["slack","slack"]]]]'
    assert registered["owner"] == owner and registered["url"] is None
    assert registered["watch"] == {}
    assert registered["hash"] == hashlib.sha256(canonical.encode()).hexdigest()[:32], registered
    assert {e["key"]: e["platform"] for e in registered["sync"]} == {"slack": "slack", "github": "github"}
    listed = ok(browser, base + "/watchers")
    assert len(listed["watchers"]) == 1 and listed["watchers"][0]["hash"] == registered["hash"]
    err(browser, base + "/watchers", "POST", 501, "no_wake_by_url",
        {"watch": {}, "sync": [], "url": "https://example.invalid/wake"})
    err(browser, base + "/watchers", "POST", 501, "no_wake_by_path",
        {"watch": {}, "sync": [], "path": "/wake"})
    err(browser, base + "/watchers", "POST", 501, "unsupported_feature",
        {"watch": {"triage": {"tail": "integration"}}, "sync": []})
    err(browser, base + "/watchers", "POST", 400, "invalid_request",
        {"watch": {}, "sync": [{"key": "slack", "platform": "slack", "extra": 1}]})

    # --- managed sync and provider boundaries ---
    err(browser, base + "/syncs", "GET", 501, "no_managed_sync")
    err(browser, base + "/syncs", "POST", 501, "no_managed_sync", {"channel": "integration", "source": "slack"})
    err(browser, base + "/syncs/none/remove", "POST", 501, "no_managed_sync", {})
    err(browser, base + "/sources/slack/read?" + "target=" + quote("#general", safe=""), "GET", 404, "not_synced_here")
    err(browser, base + "/sources/slack/join", "POST", 404, "not_synced_here", {"target": "#general"})
    status, raw, _ = bench.request(port, base + "/webhooks/slack", "POST", b"{}", {"Content-Type": "application/json"})
    assert status == 404 and json.loads(raw)["error"]["code"] == "not_synced_here", (status, raw)

    # --- bearer personal access token can call board routes ---
    issued = ok(browser, "/api/tokens/issue", "POST",
                {"workspaceId": ws, "name": "bridge probe", "access": "full", "days": 1})
    token = issued["token"]
    status, raw, _ = bench.request(port, base + "/watchers", "GET", None, {"Authorization": "Bearer " + token})
    assert status == 200, (status, raw[:200])
    status, raw, _ = bench.request(port, base + "/sync/imports", "POST",
                                   json.dumps({"op": "post"}).encode(),
                                   {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    assert status == 400, (status, raw[:200])
    read_token = ok(browser, "/api/tokens/issue", "POST",
                    {"workspaceId": ws, "name": "bridge read", "access": "read", "days": 1})["token"]
    status, raw, _ = bench.request(port, base + "/sync/imports", "POST",
                                   json.dumps({"op": "post", "author": {
                                       "id": "slack:user:U_ADA", "handle": "ada", "name": "Ada", "avatar": None, "isBot": False},
                                       "from": "slack", "channel": "integration", "text": "forbidden"}).encode(),
                                   {"Authorization": "Bearer " + read_token, "Content-Type": "application/json"})
    assert status == 403 and json.loads(raw)["error"]["code"] == "forbidden", (status, raw)

    # --- raw external inbox ---
    ev = lambda id, thread, ch: {"kind": "message", "channel": ch, "thread": thread, "subthread": None,
                                 "message": id, "isRoot": False, "text": id, "context": None,
                                 "author": {"id": "slack:user:U_ADA", "handle": "ada", "name": "Ada",
                                            "avatar": None, "isBot": False}}
    pushed = ok(browser, base + "/inbox/slack", "POST", {"events": [
        {"id": "e1", "event": ev("e1", "slack:C1:100", "slack:C1"), "raw": {"n": 1}},
        {"id": "e2", "event": ev("e2", "slack:C1:100", "slack:C1"), "raw": {"n": 2}},
        {"id": "e3", "event": ev("e3", "slack:C1:200", "slack:C1"), "raw": {"n": 3}},
        {"id": "e1", "event": ev("e1", "slack:C1:100", "slack:C1"), "raw": {"n": 1}},
    ]})
    assert pushed == {"ok": True}
    listed = ok(browser, base + "/inbox/slack")
    assert len(listed["events"]) == 3, listed
    assert {e["id"] for e in listed["events"]} == {"e1", "e2", "e3"}
    for event in listed["events"]:
        assert event["sync"] == "slack" and event["channel"] == "slack:C1"
        assert event["createdAt"].endswith("Z") and event["event"]["kind"] == "message"
        assert event["raw"]["n"] in (1, 2, 3)
    assert len(ok(browser, base + "/inbox/slack?channel=" + quote("slack:C1", safe=""))["events"]) == 3
    assert len(ok(browser, base + "/inbox/slack?channel=" + quote("slack:C9", safe=""))["events"]) == 0
    leased = ok(browser, base + "/inbox/slack/next")["items"]
    assert {i["id"] for i in leased} == {"e1", "e3"}, leased
    assert all(i["attempt"] == 0 and i["lease"] and i["event"]["kind"] == "message" for i in leased)
    lease = {i["id"]: i["lease"] for i in leased}
    assert ok(browser, base + "/inbox/slack/next")["items"] == []
    err(browser, base + "/inbox/slack/e1/ack", "POST", 409, "stale_lease", {"lease": "wrong"})
    assert ok(browser, base + "/inbox/slack/e1/ack", "POST", {"lease": lease["e1"], "error": "retry later"}) == {"ok": True}
    assert ok(browser, base + "/inbox/slack/e3/ack", "POST", {"lease": lease["e3"]}) == {"ok": True}
    assert ok(browser, base + "/inbox/slack/next")["items"] == []
    ok(browser, base + "/inbox/slack", "POST", {"events": [
        {"id": "e4", "event": ev("e4", "slack:C1:300", "slack:C1"), "raw": {"n": 4}}]})
    next4 = ok(browser, base + "/inbox/slack/next?limit=1")["items"]
    assert len(next4) == 1 and next4[0]["id"] == "e4"
    assert ok(browser, base + "/inbox/slack/e4/ack", "POST", {"lease": next4[0]["lease"]}) == {"ok": True}
    err(browser, base + "/inbox/slack", "POST", 400, "invalid_request",
        {"events": [{"id": "bad", "event": ev("bad", "other:C1:1", "other:C1"), "raw": None}]})
    err(browser, base + "/inbox/slack/next?limit=51", "GET", 400, "invalid_request")
    referred = admin("SELECT count(*) FROM sync_inbox_events WHERE workspace_id=?", (ws,))
    assert referred[0][0] == 4, referred

    # --- imports: external authors, mentions, origin claims, replay ---
    ADA = {"id": "slack:user:U_ADA", "handle": "ada", "name": "Ada", "avatar": None, "isBot": False}
    GRACE = {"id": "slack:user:U_GRACE", "handle": "grace", "name": "Grace Hopper", "avatar": None, "isBot": False}
    GHOST = {"id": "slack:user:U_GHOST", "handle": "ghost", "name": "Ghost", "avatar": None, "isBot": False}
    ada_actor = owner + "+slack:user:U_ADA"
    grace_actor = owner + "+slack:user:U_GRACE"

    grace = ok(browser, base + "/sync/imports", "POST", {
        "op": "post", "author": GRACE, "from": "slack", "channel": "integration",
        "text": "here", "id": "grace-1"})["message"]
    gmsg = read(grace)
    assert gmsg["by"]["actor"] == grace_actor and gmsg["by"]["profile"] == "slack:user:U_GRACE"
    assert gmsg["by"]["principal"] == owner
    assert gmsg["author"]["kind"] == "external" and gmsg["author"]["name"] == "Grace Hopper"
    assert gmsg["author"]["platform"] == "slack" and gmsg["author"]["handle"].endswith("/grace")
    grace_handle = gmsg["author"]["handle"]
    assert gmsg["from"] == "slack" and gmsg["origin"] is None and not gmsg["noSync"]

    origin = {"channel": "slack:C1", "thread": "slack:C1:1727000000.123456", "subthread": None,
              "message": "1727000000.123456", "context": None}
    root_body = {
        "op": "post", "author": {**ADA, "person": owner}, "from": "slack", "channel": "integration",
        "text": "hello @[slack:user:U_GRACE]", "origin": origin, "labels": {"kind": "issue"},
        "mentioned": [{**GRACE, "handle": "someone", "name": "Someone Else", "person": owner}],
        "id": "ada-root",
    }
    root = ok(browser, base + "/sync/imports", "POST", root_body)["message"]
    assert ok(browser, base + "/sync/imports", "POST", root_body)["message"] == root
    err(browser, base + "/sync/imports", "POST", 409, "duplicate_id", {**root_body, "channel": "other", "origin": None, "text": "different place"})
    r = read(root)
    assert r["text"] == "hello @[" + grace_actor + "]", r["text"]
    assert r["by"] == {"actor": ada_actor, "principal": owner, "profile": "slack:user:U_ADA"}
    assert r["author"]["kind"] == "external" and r["author"]["platform"] == "slack"
    assert r["author"]["name"] == "Ada" and r["author"]["person"] == owner
    assert r["author"]["via"]["name"] and r["from"] == "slack" and r["noSync"] is False
    assert r["origin"]["thread"] == origin["thread"] and r["origin"]["message"] == origin["message"]
    assert r["labels"] == {"kind": "issue"} and r["links"] == [] and r["blocks"] == []
    # A mention only introduces; an existing actor's name and handle stay as they wrote.
    grace_now = read(grace)
    assert grace_now["author"]["name"] == "Grace Hopper" and grace_now["author"]["handle"] == grace_handle

    ghost_origin = {"channel": "slack:C1", "thread": "slack:C1:1727000001.000001", "subthread": None,
                    "message": "1727000001.000001", "context": None}
    ok(browser, base + "/sync/imports", "POST", {
        "op": "post", "author": ADA, "from": "slack", "channel": "integration",
        "text": "nobody here", "origin": ghost_origin, "mentioned": [GHOST], "id": "ghost-mention"})
    assert admin("SELECT count(*) FROM sync_external_actors WHERE workspace_id=? AND actor_id=?",
                 (ws, owner + "+slack:user:U_GHOST"))[0][0] == 0
    assert admin("SELECT count(*) FROM actors WHERE actor_id=?", (owner + "+slack:user:U_GHOST",))[0][0] == 0

    err(browser, base + "/sync/imports", "POST", 409, "already_synced", {
        "op": "post", "author": ADA, "from": "slack", "channel": "integration", "text": "other thread",
        "origin": {**origin, "message": "1727000000.999999"}})
    err(browser, base + "/sync/imports", "POST", 403, "forbidden", {
        "op": "post", "author": {**ADA, "id": "vercel:user:someone"}, "from": "slack",
        "channel": "integration", "text": "no"})
    err(browser, base + "/sync/imports", "POST", 400, "invalid_request", {
        "op": "post", "author": {**ADA, "person": owner + "+claude"}, "from": "slack",
        "channel": "integration", "text": "no"})
    err(browser, base + "/sync/imports", "POST", 403, "forbidden", {
        "op": "post", "author": ADA, "from": "slack", "channel": "integration", "text": "no",
        "source": {"key": "missing", "channel": "missing:C", "thread": "missing:C:1"}})
    err(browser, base + "/sync/imports", "POST", 400, "invalid_request", {
        "op": "post", "author": ADA, "from": "slack", "channel": "integration", "text": "no", "unknown": 1})

    # --- replies through origin, author-scoped changes and platform changes ---
    reply_origin = {"thread": origin["thread"], "message": "1727000000.123999"}
    reply = ok(browser, base + "/sync/imports", "POST", {
        "op": "post", "author": GRACE, "from": "slack", "re": root, "origin": reply_origin,
        "text": "reply from slack"})["message"]
    thread_view = ok(browser, base + "/messages/" + quote(root, safe=""))
    rr = next(m for m in thread_view["replies"] if m["id"] == reply)
    assert rr["re"] == root and rr["by"]["actor"] == grace_actor, (root, reply, rr["re"], rr["by"], rr["text"])
    err(browser, base + "/sync/imports", "POST", 409, "already_synced", {
        "op": "post", "author": GRACE, "from": "slack", "re": root,
        "origin": reply_origin, "text": "dup"})

    edited = ok(browser, base + "/sync/imports", "POST", {
        "op": "edit", "author": ADA, "from": "slack", "origin": {
            "thread": origin["thread"], "message": origin["message"]},
        "text": "edited on slack", "revision": r["revision"]})["message"]
    assert edited == root and read(root)["text"] == "edited on slack"
    assert read(root)["revision"] == r["revision"] + 1
    err(browser, base + "/sync/imports", "POST", 409, "revision_conflict", {
        "op": "edit", "author": ADA, "from": "slack", "origin": {
            "thread": origin["thread"], "message": origin["message"]},
        "text": "stale", "revision": r["revision"]})
    assert ok(browser, base + "/sync/imports", "POST", {
        "op": "edit", "author": ADA, "from": "slack", "origin": {
            "thread": "slack:C1:missing", "message": "x"}, "text": "drop"})["message"] is None

    callback = ok(browser, base + "/sync/imports", "POST", {
        "op": "post", "author": ADA, "from": None, "channel": "integration",
        "text": "callback post", "id": "callback-1"})["message"]
    assert read(callback)["from"] is None and read(callback)["origin"] is None
    ok(browser, base + "/sync/imports", "POST", {
        "op": "edit", "author": ADA, "from": None, "message": callback, "text": "callback edit"})
    assert read(callback)["text"] == "callback edit"
    err(browser, base + "/sync/imports", "POST", 403, "forbidden", {
        "op": "edit", "author": GRACE, "from": None, "message": callback, "text": "not mine"})

    # reaction and labels via platform origin
    ok(browser, base + "/sync/imports", "POST", {
        "op": "react", "author": GRACE, "from": "slack", "origin": {
            "thread": origin["thread"], "message": origin["message"]}, "emoji": "+1"})
    reacted = read(root)
    assert reacted["reactions"].get("thumbs_up") == [grace_actor], reacted["reactions"]
    ok(browser, base + "/sync/imports", "POST", {
        "op": "react", "author": GRACE, "from": "slack", "origin": {
            "thread": origin["thread"], "message": origin["message"]}, "emoji": "thumbsup", "remove": True})
    assert "thumbs_up" not in read(root)["reactions"]
    err(browser, base + "/sync/imports", "POST", 400, "invalid_request", {
        "op": "react", "author": GRACE, "from": "slack", "origin": {
            "thread": origin["thread"], "message": origin["message"]}, "emoji": "BAD EMOJI"})
    ok(browser, base + "/sync/imports", "POST", {
        "op": "labels", "author": GRACE, "from": "slack", "origin": {
            "thread": origin["thread"], "message": origin["message"]},
        "set": {"status": "done"}, "if": {"status": None}})
    assert read(root)["labels"] == {"kind": "issue", "status": "done"}
    err(browser, base + "/sync/imports", "POST", 409, "label_conflict", {
        "op": "labels", "author": GRACE, "from": "slack", "origin": {
            "thread": origin["thread"], "message": origin["message"]},
        "set": {"status": "other"}, "if": {"status": None}})
    err(browser, base + "/sync/imports", "POST", 403, "forbidden", {
        "op": "labels", "author": GRACE, "from": "slack", "origin": {
            "thread": origin["thread"], "message": origin["message"]},
        "set": {"board.task": "completed"}})
    ok(browser, base + "/sync/imports", "POST", {
        "op": "labels", "author": GRACE, "from": "slack", "origin": {
            "thread": origin["thread"], "message": origin["message"]}, "unset": ["status"]})
    assert read(root)["labels"] == {"kind": "issue"}

    # delete through origin
    doomed_origin = {"channel": "slack:C1", "thread": "slack:C1:1727000002.000001", "subthread": None,
                     "message": "1727000002.000001", "context": None}
    doomed = ok(browser, base + "/sync/imports", "POST", {
        "op": "post", "author": ADA, "from": "slack", "channel": "integration",
        "text": "to delete", "origin": doomed_origin})["message"]
    ok(browser, base + "/sync/imports", "POST", {
        "op": "delete", "author": ADA, "from": "slack", "origin": {
            "thread": doomed_origin["thread"], "message": doomed_origin["message"]}})
    dead = read(doomed)
    assert dead["deleted"] and dead["text"] == "" and dead["links"] == []
    err(browser, base + "/sync/imports", "POST", 409, "message_deleted", {
        "op": "edit", "author": ADA, "from": "slack", "origin": {
            "thread": doomed_origin["thread"], "message": doomed_origin["message"]}, "text": "late"})

    # --- links, copied attachment snapshots, and link-driven lookups ---
    board_msg = ok(browser, base + "/messages", "POST",
                   {"channel": "integration", "text": "board link target"})["message"]
    upload_headers = browser.headers(True)
    upload_headers.update({"Content-Type": "image/png", "X-Board-Channel": "integration", "X-Board-Filename": "copy.png"})
    status, raw, _ = bench.request(port, base + "/attachments", "POST", b"png-bytes", upload_headers, 30)
    assert status == 200, (status, raw[:200])
    attachment = json.loads(raw)
    links = [
        {"url": "https://example.test/a", "message": board_msg["id"], "snapshot": None, "unavailable": None},
        {"url": "https://example.test/c", "message": None, "unavailable": None,
         "snapshot": {"author": "Ada", "text": "see file", "createdAt": None, "files": [
             {"name": "copy.png", "url": None, "attachment": attachment["id"]}]}},
        {"url": "https://example.test/b", "message": None, "unavailable": "not_in_channel", "snapshot": None},
    ]
    ok(browser, base + "/sync/imports", "POST", {
        "op": "links", "author": ADA, "from": "slack", "origin": {
            "thread": origin["thread"], "message": origin["message"]}, "links": links})
    shown_links = read(root)["links"]
    assert [l["url"] for l in shown_links] == ["https://example.test/a", "https://example.test/c", "https://example.test/b"]
    assert shown_links[0]["message"] == board_msg["id"]
    assert shown_links[0]["snapshot"]["author"] == session["actor"]["name"]
    assert shown_links[0]["snapshot"]["text"] == "board link target"
    assert shown_links[1]["message"] is None
    file0 = shown_links[1]["snapshot"]["files"][0]
    assert file0["name"] == "copy.png" and file0["attachment"]["id"] == attachment["id"]
    assert shown_links[1]["snapshot"]["files"][0]["attachment"]["size"] == 9
    assert shown_links[2]["snapshot"] is None and shown_links[2]["unavailable"] == "not_in_channel"
    assert read(root)["attachments"] == []
    err(browser, base + "/sync/imports", "POST", 400, "invalid_request", {
        "op": "links", "author": ADA, "from": "slack", "origin": {
            "thread": origin["thread"], "message": origin["message"]},
        "links": [{"url": "https://example.test/x", "message": None, "snapshot": None, "unavailable": None}] * 11})

    # --- receipts, copies, thread views, find ---
    synced = ok(browser, base + "/messages/" + quote(root, safe="") + "/sync")["targets"]
    assert len(synced) == 1, synced
    assert synced[0] == {"target": origin["thread"], "key": "slack", "thread": origin["thread"],
                         "message": origin["message"], "url": None, "undelivered": None}
    rec = ok(browser, base + "/sync/receipts", "POST", {
        "kind": "thread", "message": root, "target": "slack:C1", "targetKind": "channel", "cause": "config"})
    assert rec == {"ok": True, "attached": True}, rec
    assert ok(browser, base + "/sync/receipts", "POST", {
        "kind": "thread", "message": root, "target": "slack:C1", "targetKind": "channel", "cause": "config"}) == {
            "ok": True, "attached": False}
    other_thread = ok(browser, base + "/messages", "POST", {"channel": "integration", "text": "other root"})["message"]["id"]
    assert ok(browser, base + "/sync/receipts", "POST", {
        "kind": "thread", "message": other_thread, "target": "slack:C9:900.1",
        "targetKind": "thread", "cause": "request"}) == {"ok": True, "attached": True}
    err(browser, base + "/sync/receipts", "POST", 409, "already_synced", {
        "kind": "thread", "message": root, "target": "slack:C9:900.1",
        "targetKind": "thread", "cause": "request"})
    err(browser, base + "/sync/receipts", "POST", 400, "invalid_request", {
        "kind": "thread", "message": root, "target": "slack:C2", "targetKind": "nope", "cause": "config"})
    assert ok(browser, base + "/sync/receipts", "POST", {
        "kind": "message", "message": root, "target": "slack:C1",
        "external": {"thread": origin["thread"], "message": "1727000000.555555"}}) == {"ok": True}
    after_msg = ok(browser, base + "/messages/" + quote(root, safe="") + "/sync")["targets"]
    target_map = {t["target"]: t for t in after_msg}
    assert target_map["slack:C1"] == {
        "target": "slack:C1", "key": "slack", "thread": origin["thread"],
        "message": "1727000000.555555", "url": None, "undelivered": None}, target_map
    assert target_map[origin["thread"]]["message"] == origin["message"]
    assert ok(browser, base + "/sync/receipts", "POST", {
        "kind": "files", "message": root, "target": "slack:C1", "files": ["F1", "F2"]}) == {"ok": True}
    copies = ok(browser, base + "/sync/copies?message=" + quote(root, safe=""))["copies"][root]
    assert copies["slack:C1"] == {"thread": origin["thread"], "message": "1727000000.555555", "files": ["F1", "F2"]}
    assert copies[origin["thread"]]["message"] == origin["message"]
    ok(browser, base + "/sync/receipts", "POST", {
        "kind": "files", "message": root, "target": "slack:C1", "files": None})
    copies = ok(browser, base + "/sync/copies?message=" + quote(root, safe=""))["copies"][root]
    assert copies["slack:C1"]["files"] is None
    ok(browser, base + "/sync/receipts", "POST", {
        "kind": "failed", "message": root, "target": "slack:C1", "error": "rate limited"})
    assert read(root)["undelivered"] == {"slack:C1": "rate limited"}
    assert {t["target"]: t for t in ok(browser, base + "/messages/" + quote(root, safe="") + "/sync")["targets"]}["slack:C1"]["undelivered"] == "rate limited"
    ok(browser, base + "/sync/receipts", "POST", {
        "kind": "message", "message": root, "target": "slack:C1",
        "external": {"thread": origin["thread"], "message": "1727000000.555555"}})
    assert read(root)["undelivered"] == {}
    err(browser, base + "/sync/receipts", "POST", 400, "not_a_target", {
        "kind": "files", "message": root, "target": "slack:C404", "files": []})
    err(browser, base + "/sync/receipts", "POST", 403, "forbidden", {
        "kind": "files", "message": root, "target": "missing:C1", "files": []})
    err(browser, base + "/sync/receipts", "POST", 400, "invalid_request", {
        "kind": "files", "message": root, "target": "slack:C1"})

    tv = ok(browser, base + "/sync/threads/" + quote(r["thread"], safe=""))
    assert tv["thread"] == r["thread"] and tv["root"] == root and tv["channel"] == "integration"
    assert set(tv["targets"]) == {origin["thread"], "slack:C1"}, tv
    assert tv["external"] == {origin["thread"]: origin["thread"], "slack:C1": origin["thread"]}, tv
    err(browser, base + "/sync/threads/nonexistent", "GET", 404, "thread_not_found")
    found = ok(browser, base + "/sync/find?" + "&".join([
        "post=ada-root", "thread=" + quote(origin["thread"], safe=""), "message=" + origin["message"]]))
    assert found["thread"] == r["thread"] and found["message"] == root, found
    assert ok(browser, base + "/sync/find?thread=" + quote(origin["thread"], safe="") + "&message=1727000000.555555")["message"] == root
    assert ok(browser, base + "/sync/find?post=ada-root")["message"] == root
    assert ok(browser, base + "/sync/find?thread=slack:C404") == {"thread": None, "message": None}
    err(browser, base + "/sync/copies", "GET", 400, "invalid_request")
    empty_copies = ok(browser, base + "/sync/copies?message=" + quote("unknown", safe=""))
    assert empty_copies == {"copies": {}}, empty_copies

    # --- provider links (Slack and GitHub) from local sync records only ---
    slack_link = "https://acme.enterprise.slack.com/archives/C1/p1727000000123456"
    linked = ok(browser, base + "/links?url=" + quote(slack_link, safe=""))
    assert linked["message"]["id"] == root
    missing = err(browser, base + "/links?url=" + quote("https://acme.slack.com/archives/C1/p1727000000999999", safe=""),
                  "GET", 404, "message_not_found")
    bad = err(browser, base + "/links?url=" + quote("https://acme.slack.com/archives/C1/p1727000000999999", safe=""),
              "GET", 404, "message_not_found")
    assert bad == missing
    err(browser, base + "/links", "GET", 400, "invalid_request")

    gh_origin = {"channel": "github:acme/www", "thread": "github:acme/www:12", "subthread": None,
                 "message": "345", "context": None}
    gh_root = ok(browser, base + "/sync/imports", "POST", {
        "op": "post", "author": {**ADA, "id": "github:user:42", "handle": "ada"}, "from": "github",
        "channel": "integration", "text": "review comment", "origin": gh_origin})["message"]
    for url in ("https://github.com/acme/www/pull/12#discussion_r345",
                "https://github.com/acme/www/pull/12"):
        assert ok(browser, base + "/links?url=" + quote(url, safe=""))["message"]["id"] == gh_root
    err(browser, base + "/links?url=" + quote("https://github.com/acme/www/pull/12#discussion_r999", safe=""),
        "GET", 404, "message_not_found")
    err(browser, base + "/links?url=" + quote("https://github.com/acme/www/issues/12#discussion_r345", safe=""),
        "GET", 404, "message_not_found")

    # --- noSync board post ---
    quiet = ok(browser, base + "/messages", "POST",
               {"channel": "integration", "text": "quiet", "noSync": True})["message"]
    assert quiet["noSync"] is True and quiet["from"] is None and quiet["origin"] is None
    loud = ok(browser, base + "/messages", "POST",
              {"channel": "integration", "text": "loud"})["message"]
    assert loud["noSync"] is False

    # --- event projection carries sync fields ---
    events = ok(browser, base + "/events?last=100&all=true")["events"]
    posted = [e for e in events if e["type"] == "message.posted" and e.get("message", {}).get("id") == root]
    assert posted, events[:2]
    assert posted[0]["payload"]["from"] == "slack"
    assert posted[0]["payload"]["origin"]["thread"] == origin["thread"]
    assert posted[0]["payload"]["by"]["actor"] == ada_actor
    assert isinstance(posted[0]["payload"]["links"], list)
    quiet_events = [e for e in events if e["type"] == "message.posted" and e["payload"].get("text") == "quiet"]
    assert quiet_events and quiet_events[0]["payload"]["noSync"] is True

    # --- persisted records are per workspace and restarted cleanly ---
    assert admin("SELECT count(*) FROM sync_entries WHERE workspace_id=?", (ws,))[0][0] == 2
    assert admin("SELECT count(*) FROM sync_registrations WHERE workspace_id=?", (ws,))[0][0] == 1
    return {"channels": 2, "syncEntries": 2, "imports": 6, "receipts": 8, "inboxEvents": 4}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--binary", type=Path, required=True)
    p.add_argument("--revision", required=True)
    p.add_argument("--auth-venv", type=Path, required=True)
    p.add_argument("--pg-native", type=Path, required=True)
    p.add_argument("--scratch", type=Path, required=True)
    a = p.parse_args()
    os.umask(0o077)
    a.scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.scratch, prefix="bridge-provider-") as pack:
        provider = Path(pack)
        bench.create_fixture_provider(
            SimpleNamespace(fixture_repo=repo, fixture_venv=a.auth_venv.resolve(), revision=a.revision), provider)
        for postgres in (False, True):
            with tempfile.TemporaryDirectory(dir=a.scratch, prefix="bridge-data-") as data, \
                    database(a.pg_native, postgres) as (db_env, pg):
                root = Path(data)
                port = bench.free_port()
                browser = bench.Browser(port)
                env = {
                    "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root),
                    "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
                    "BOARD_DATA_DIR": str(root / "data"), "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port),
                    "BOARD_PUBLIC_URL": browser.origin, "BOARD_AUTH_PROVIDER_ROOT": str(provider),
                    "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
                    "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
                    "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
                    "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
                    "BOARD_STORAGE_DRIVER": "local", "BOARD_MODE": "single",
                    "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "30", "BLOOD_WORKERS": "8",
                    **db_env,
                }
                bench.operator(a.binary.resolve(), "migrate", root, env, 60)
                proof = bench.operator(a.binary.resolve(), "bootstrap-owner", root, env, 60).decode().strip()
                with bench.process([a.binary.resolve(), "serve"], root, env, port, 60, grace=25) as (proc, *_):
                    base, _ = browser.login(proof, 60)
                    result = seconds_harness(browser, base, root, pg, provider, a.auth_venv, a.revision, a.binary)
                assert proc.returncode == 0
                if postgres:
                    assert not (root / "data" / "board.sqlite3").exists(), "SQLite fallback"
                print(json.dumps({"database": "PG18 TLS/SCRAM" if postgres else "SQLite", **result}), flush=True)


if __name__ == "__main__":
    main()
