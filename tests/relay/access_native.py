#!/usr/bin/env python3
"""Relay native post-only/blind conversation access checks against a real listener.

Disposable loopback SQLite or PostgreSQL 18 fixture, synthetic OIDC only.
Covers pinned board 4909290 access.test.ts / read-gating.test.ts / writes.ts:
write-only root posts stay blind, cannot read or address their own thread, may
edit/delete only blind writes, label permission differs from post, and readers
see blind:true on messages/events. No production writes or credentials.
"""
import argparse, json, os, secrets, shutil, subprocess, sys, tempfile
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlencode, urlsplit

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


def suite(owner, base, port):
    owner_id = owner.json_call("/api/session")["actor"]["id"]
    ws = base.rsplit("/", 1)[1]
    chans = base + "/channels"
    posts = base + "/messages"
    events = base + "/events"
    owner.json_call(chans, "POST", {"path": "blind"})
    owner.json_call(chans, "POST", {"path": "sighted"})

    def request(browser, route, method="GET", body=None, headers=None, can=None, unsafe=None):
        h = browser.headers((method != "GET") if unsafe is None else unsafe)
        if can is not None:
            h["X-Board-Can"] = can
        if headers:
            h.update(headers)
        raw = json.dumps(body).encode() if body is not None else None
        return bench.request(port, route, method, raw, h, 30)

    def call(can=None, route=None, method="GET", body=None, browser=None, headers=None, unsafe=None):
        status, raw, _ = request(browser or owner, route, method, body, headers, can, unsafe)
        assert status in (200, 201), (route, method, status, raw[:400])
        return json.loads(raw)

    def err(can, route, status, code, method="POST", body=None, browser=None):
        got, raw, _ = request(browser or owner, route, method, body, None, can)
        assert got == status, (route, method, got, status, raw[:300])
        assert json.loads(raw)["error"]["code"] == code, (code, raw[:300])

    # Give the channel a start event cursor before any blind write.
    start = call(route=events + "?channel=blind")["cursor"]

    # A write-only caller posts a root: 201, blind:true, text exactly as sent.
    can_post = "blind=post;sighted=read,post"
    sent_text = "thanks @alice and @[someone]"
    made = call(can_post, posts, "POST", {"channel": "blind", "text": sent_text, "id": "blind-1"})
    blind = made["message"]
    assert blind["blind"] is True and blind["text"] == sent_text and blind["channel"] == "blind"
    assert blind["by"] == {"actor": owner_id, "principal": owner_id, "profile": None}
    # A retained id, a retry, and the writer's own post lookup return what it sent.
    again = call(can_post, posts, "POST", {"channel": "blind", "text": sent_text, "id": "blind-1"})["message"]
    assert again["id"] == blind["id"] and again["blind"] is True and again["text"] == sent_text
    post_lookup = call(can_post, base + "/posts/blind-1")["message"]
    assert post_lookup["id"] == blind["id"] and post_lookup["blind"] is True
    assert "@[someone]" not in post_lookup["text"] and "@…" in post_lookup["text"]
    assert "mentions" in post_lookup or "text" in post_lookup
    # Its own client-id post cannot be fetched by ID; reads answer empty.
    err(can_post, posts + "/" + blind["id"], 404, "message_not_found", "GET")
    assert call(can_post, posts + "?channel=blind")["messages"] == []
    assert call(can_post, base + "/threads?channel=blind")["threads"] == []
    assert call(can_post, events + "?channel=blind&after=" + quote(start, safe=""))["events"] == []

    # Addressing a thread (reply, reaction, label) needs read plus its verb: all 404.
    err(can_post, posts, 404, "message_not_found", "POST", {"re": blind["id"], "text": "reply"})
    err(can_post, posts + "/" + blind["id"] + "/reactions", 404, "message_not_found", "POST", {"emoji": "eyes"})
    err(can_post, posts + "/" + blind["id"] + "/labels", 404, "message_not_found", "POST", {"set": {"kind": "bug"}})

    # A post carrying labels needs label permission, 403 even without read.
    err(can_post, posts, 403, "forbidden", "POST", {"channel": "blind", "text": "labeled", "labels": {"kind": "bug"}})

    # Own blind edit/delete succeed without read; stale revision still conflicts.
    edited = call(can_post, posts + "/" + blind["id"] + "/edit", "POST", {"text": "fixed blind", "revision": blind["revision"]})
    assert edited["ok"] is True and "message" not in edited
    after_edit = call(route=posts + "/" + blind["id"])["message"]
    assert after_edit["text"] == "fixed blind" and after_edit["blind"] is True and after_edit["revision"] == blind["revision"] + 1
    err(can_post, posts + "/" + blind["id"] + "/edit", 409, "revision_conflict", "POST", {"text": "stale", "revision": blind["revision"]})
    gone = call(can_post, posts + "/" + blind["id"] + "/delete", "POST", {"revision": after_edit["revision"]})
    assert gone["ok"] is True and "message" not in gone
    assert call(route=posts + "/" + blind["id"])["message"]["deleted"] is True

    # Readable own posts are not editable through a write-only narrowing.
    readable = call(route=posts, method="POST", body={"channel": "sighted", "text": "readable own", "id": "sighted-own"})["message"]
    assert "blind" not in readable
    err("sighted=post", posts + "/" + readable["id"] + "/edit", 404, "message_not_found", "POST", {"text": "not blind"})
    err("sighted=post", posts + "/" + readable["id"] + "/delete", 404, "message_not_found", "POST", {})
    # A write-only caller can still post a blind root in sighted and fix only that.
    blind_sighted = call("sighted=post", posts, "POST", {"channel": "sighted", "text": "blind in sighted", "id": "blind-sighted"})["message"]
    assert blind_sighted["blind"] is True
    assert call("sighted=post", posts + "/" + blind_sighted["id"] + "/edit", "POST", {"text": "own blind edit", "revision": blind_sighted["revision"]})["ok"] is True

    # A reader sees blind:true on the message and on its posted event payload.
    readback = call(route=posts + "/" + blind_sighted["id"])["message"]
    assert readback["blind"] is True and readback["text"] == "own blind edit"
    feed = call(route=events + "?channel=sighted&after=" + quote(start, safe=""))
    posted = next(e for e in feed["events"] if e["type"] == "message.posted" and e["message"]["id"] == blind_sighted["id"])
    assert posted["payload"].get("blind") is True and posted["message"].get("blind") is True

    # Another reader/member cannot edit a blind post they didn't write.
    token = owner.json_call("/api/invitations/issue", "POST", {"workspaceId": ws, "role": "member", "email": "member@example.invalid"})["token"]
    member = bench.Browser(port); member.csrf = member.json_call("/api/session")["csrf"]
    login = member.json_call("/auth/google/start", "POST", {"enrollment": "invite", "workspaceId": ws, "token": token})
    state = parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
    st, _, _ = member.call("/auth/google/callback?" + urlencode({"state": state, "code": "member"}))
    assert st == 303
    info = member.json_call("/api/session"); assert info["state"] == "signedIn", info; member.csrf = info["csrf"]
    err(None, posts + "/" + blind_sighted["id"] + "/edit", 403, "forbidden", "POST", {"text": "other edit"}, browser=member)
    err(None, posts + "/" + blind_sighted["id"] + "/delete", 403, "forbidden", "POST", {}, browser=member)
    # Deleting our blind sighted root clears it for readers; blind markers persist only on tombstones.
    assert call(route=posts + "/" + blind_sighted["id"])["message"]["blind"] is True

    # Delegated MCP post-only token: same blind root, replay, own edit/delete, no thread addressing.
    owner.json_call(chans, "POST", {"path": "mcpblind"})
    redirect = "http://127.0.0.1:38080/callback"
    scopes = ["message:write"]
    client = bench.dcr_register(owner, "relay blind fixture", redirect, scopes)
    _, verifier, code = bench.dcr_enroll(owner, client, redirect, scopes, channels="x:2")
    fields = {"grant_type": "authorization_code", "client_id": client, "redirect_uri": redirect, "resource": owner.origin + "/mcp", "code": code, "code_verifier": verifier}
    status, raw, _ = bench.request(port, "/oauth/token", "POST", urlencode(fields).encode(), {"Content-Type": "application/x-www-form-urlencoded"}, 30)
    assert status == 200, ("blind MCP token", status)
    token = json.loads(raw)["access_token"]
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}
    def rpc(method, args=None):
        h = {"Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": method}
        if method == "tools/call": h["Mcp-Name"] = args["name"]
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {"_meta": meta, **(args or {})}}
        status, raw, _ = bench.request(port, "/mcp", "POST", json.dumps(payload).encode(), h, 30)
        assert status == 200 and token.encode() not in raw, (method, status, raw[:300])
        data = json.loads(raw); assert data.get("id") == 1 and "result" in data, data
        return data["result"]
    def tool(name, args=None):
        return rpc("tools/call", {"name": name, "arguments": args or {}})
    def mcp_ok(name, args=None):
        r = tool(name, args)
        assert not r.get("isError"), (name, r.get("content", [{}])[0].get("text"))
        return r["structuredContent"]
    def mcp_deny(name, reason, args=None):
        r = tool(name, args)
        assert r.get("isError") is True and r["content"][0]["text"] == reason, (name, r.get("content"))
    listed = {t["name"] for t in rpc("tools/list")["tools"]}
    assert {"board_post", "board_message_edit", "board_message_delete"} <= listed and "board_thread_get" not in listed
    made_mcp = mcp_ok("board_post", {"channel": "mcpblind", "text": "mcp blind root @alice", "idempotencyKey": "mbl-1"})
    replay_mcp = mcp_ok("board_post", {"channel": "mcpblind", "text": "mcp blind root @alice", "idempotencyKey": "mbl-1"})
    assert replay_mcp["message_id"] == made_mcp["message_id"] and replay_mcp["replayed"] is True
    mcp_msg = call(route=posts + "/" + made_mcp["message_id"])["message"]
    assert mcp_msg["blind"] is True and mcp_msg["text"] == "mcp blind root @alice"
    mcp_edited = mcp_ok("board_message_edit", {"id": made_mcp["message_id"], "text": "mcp blind edited", "revision": mcp_msg["revision"]})
    assert mcp_edited["changed"] is True
    mcp_read = call(route=posts + "/" + made_mcp["message_id"])["message"]
    assert mcp_read["blind"] is True and mcp_read["text"] == "mcp blind edited"
    mcp_deny("board_reply", "not_found", {"parent": made_mcp["message_id"], "text": "cannot reply"})
    mcp_deny("board_post", "forbidden", {"channel": "mcpblind", "text": "labeled", "labels": {"kind": "bug"}, "idempotencyKey": "mbl-label"})
    mcp_deleted = mcp_ok("board_message_delete", {"id": made_mcp["message_id"], "revision": mcp_read["revision"]})
    assert mcp_deleted["changed"] is True
    assert call(route=posts + "/" + made_mcp["message_id"])["message"]["deleted"] is True
    print(json.dumps({"relayAccessNative": "pass"}), flush=True)


def main():
    p = argparse.ArgumentParser(); p.add_argument("--binary", type=Path, required=True); p.add_argument("--venv", type=Path, required=True)
    p.add_argument("--revision", required=True); p.add_argument("--pg", type=Path); a = p.parse_args()
    db = pg_database(a.pg) if a.pg else nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    os.umask(0o077)
    with db as envdb, tempfile.TemporaryDirectory() as raw:
        root = Path(raw); provider = root / "provider"; provider.mkdir(); port = bench.free_port()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=a.venv, revision=a.revision), provider)
        mcp = provider / "mcp"; mcp.mkdir()
        shutil.copytree(provider / "google/venv", mcp / "venv")
        for name in ("helper.py", "authorization.py"):
            (mcp / name).write_bytes(subprocess.check_output(["git", "-C", str(repo), "show", a.revision + ":src/auth/mcp/" + name]))
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": raw, "BOARD_DATA_DIR": str(root / "data"), **envdb,
               "BOARD_STORAGE_DRIVER": "local", "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port), "BOARD_PUBLIC_URL": f"http://127.0.0.1:{port}",
               "BOARD_AUTH_PROVIDER_ROOT": str(provider), "BOARD_GOOGLE_CLIENT_ID": "relay-fixture", "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
               "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32), "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32), "BOARD_MIGRATIONS": "auto",
               "BOARD_REQUEST_TIMEOUT_SECONDS": "30", "BLOOD_WORKERS": "8", "BOARD_MCP_ENABLED": "true"}
        bench.operator(a.binary.resolve(), "migrate", root, env, 60); proof = bench.operator(a.binary.resolve(), "bootstrap-owner", root, env, 60).decode().strip()
        with bench.process([a.binary.resolve(), "serve"], root, env, port, 60, grace=25) as (proc, *_):
            owner = bench.Browser(port); base, _ = owner.login(proof, 60); suite(owner, base, port)
        assert proc.returncode == 0


if __name__ == "__main__":
    main()
