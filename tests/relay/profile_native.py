#!/usr/bin/env python3
"""Relay native profile attribution checks through real HTTP and one OAuth MCP connection.

Disposable loopback SQLite or PostgreSQL 18 fixture, synthetic OIDC only. Verifies
stable default actor identity, two independent profiles on one DCR token, HTTP
x-board-profile wire (with avatar), profile ownership/sibling/principal edit-delete,
separate idempotency keys, header versus `as` precedence, typing isolation and
event attribution. No production writes or credentials.
"""
import argparse, json, os, secrets, sys, tempfile
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urlencode

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
import bench


@contextmanager
def pg_database(base):
    sys.path.insert(0, str(repo / "tests/d2"))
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
    owner_actor = owner.json_call("/api/session")["actor"]
    owner_id = owner_actor["id"]
    owner_name = owner_actor.get("name")
    ws = base.rsplit("/", 1)[1]
    chan = base + "/channels"
    posts = base + "/messages"
    owner.json_call(chan, "POST", {"path": "profiles"})

    def browser_request(route, method="GET", body=None, profile=None, browser=None):
        b = browser or owner
        headers = b.headers(method != "GET")
        if profile is not None:
            headers["X-Board-Profile"] = profile
        raw = json.dumps(body).encode() if body is not None else None
        return bench.request(port, route, method, raw, headers, 30)

    def browser_ok(route, method="GET", body=None, profile=None):
        status, raw, _ = browser_request(route, method, body, profile)
        assert status in (200, 201), (route, method, status, raw[:300])
        return json.loads(raw)

    def browser_error(route, status, code, method="POST", body=None, profile=None):
        got, raw, _ = browser_request(route, method, body, profile)
        assert got == status, (route, method, got, status, raw[:300])
        assert json.loads(raw)["error"]["code"] == code, (code, raw[:300])

    # Root unprofiled post establishes the browser principal's handle and wire.
    plain = browser_ok(posts, "POST", {"channel": "profiles", "text": "owned by the person", "id": "browser-principal-root"})["message"]
    owner_handle = plain["author"]["handle"]
    owner_via = owner_name if owner_handle == owner_id and owner_name else owner_handle
    assert plain["by"] == {"actor": owner_id, "principal": owner_id, "profile": None}
    assert plain["author"]["kind"] == "person" and "via" not in plain["author"]

    # Browser HTTP x-board-profile: RFC8941 item with avatar and a second bare name.
    avatar = "https://example.com/browser-claude.png"
    claude = browser_ok(posts, "POST", {"channel": "profiles", "text": "browser claude root", "id": "browser-claude-root"}, f"browser-claude; avatar=\"{avatar}\"")["message"]
    claude_id = owner_id + "+browser-claude"
    assert claude["by"] == {"actor": claude_id, "principal": owner_id, "profile": "browser-claude"}
    assert claude["author"]["id"] == claude_id and claude["author"]["kind"] == "agent"
    assert claude["author"]["handle"] == owner_handle + "/browser-claude" and claude["author"]["name"] == "browser-claude"
    assert claude["author"]["avatar"] == avatar and claude["author"]["via"] == {"name": owner_via, "environment": None}
    codex = browser_ok(posts, "POST", {"channel": "profiles", "text": "browser codex root", "id": "browser-codex-root"}, "browser-codex")["message"]
    codex_id = owner_id + "+browser-codex"
    assert codex["by"] == {"actor": codex_id, "principal": owner_id, "profile": "browser-codex"}
    assert codex["author"]["handle"] == owner_handle + "/browser-codex" and codex["author"]["avatar"] is None
    assert codex["author"]["via"] == {"name": owner_via, "environment": None}
    # Readback and an HTTP profile reply retain attribution; an unprofiled call has none.
    got = browser_ok(posts + "/" + quote(claude["id"], safe=""))["message"]
    assert got["by"] == claude["by"] and got["author"] == claude["author"]
    reply = browser_ok(posts, "POST", {"re": claude["id"], "text": "browser codex reply", "id": "browser-codex-reply", "noSync": True}, "browser-codex")["message"]
    assert reply["re"] == claude["id"] and reply["noSync"] is True
    assert reply["by"] == {"actor": codex_id, "principal": owner_id, "profile": "browser-codex"}
    assert browser_ok(posts + "/" + quote(claude["id"], safe=""))["replies"][0]["by"] == reply["by"]

    # Profile owns itself and descendants; sibling and principal stay outside it.
    own_edit = browser_ok(posts + "/" + codex["id"] + "/edit", "POST", {"text": "codex edited itself", "revision": codex["revision"]}, "browser-codex")
    assert own_edit["message"]["by"] == codex["by"] and own_edit["message"]["author"] == codex["author"]
    browser_error(posts + "/" + claude["id"] + "/edit", 403, "forbidden", "POST", {"text": "sibling edit", "revision": claude["revision"]}, "browser-codex")
    browser_error(posts + "/" + plain["id"] + "/edit", 403, "forbidden", "POST", {"text": "profile over principal", "revision": plain["revision"]}, "browser-codex")
    browser_error(posts + "/" + claude["id"] + "/delete", 403, "forbidden", "POST", {"revision": claude["revision"]}, "browser-codex")
    principal_edit = browser_ok(posts + "/" + codex["id"] + "/edit", "POST", {"text": "principal edited codex", "revision": own_edit["message"]["revision"]})
    assert principal_edit["message"]["by"] == codex["by"] and principal_edit["message"]["author"]["id"] == codex_id
    nested = browser_ok(posts, "POST", {"re": codex["id"], "text": "codex nested reply", "id": "browser-codex-nested"}, "browser-codex/nested")["message"]
    nested_id = owner_id + "+browser-codex/nested"
    assert nested["by"]["actor"] == nested_id and nested["by"]["profile"] == "browser-codex/nested"
    nested_edit = browser_ok(posts + "/" + nested["id"] + "/edit", "POST", {"text": "codex edited its descendant", "revision": nested["revision"]}, "browser-codex")
    assert nested_edit["message"]["text"] == "codex edited its descendant" and nested_edit["message"]["by"] == nested["by"]
    browser_error(posts + "/" + codex["id"] + "/edit", 403, "forbidden", "POST", {"text": "descendant over parent", "revision": principal_edit["message"]["revision"]}, "browser-codex/nested")
    # Malformed profile header is refused before writing.
    before = [m["id"] for m in browser_ok(posts + "?channel=profiles&limit=500")["messages"]]
    browser_error(posts, 400, "invalid_profile", "POST", {"channel": "profiles", "text": "bad profile"}, "1bad")
    browser_error(posts, 400, "invalid_profile", "POST", {"channel": "profiles", "text": "bad profile"}, "../escape")
    assert [m["id"] for m in browser_ok(posts + "?channel=profiles&limit=500")["messages"]] == before

    # HTTP reaction and typing keep profile actors distinct.
    browser_ok(posts + "/" + claude["id"] + "/reactions", "POST", {"emoji": "eyes"}, "browser-claude")
    reacted = browser_ok(posts + "/" + claude["id"])["message"]
    assert reacted["reactions"]["eyes"] == [claude_id]
    browser_ok(posts + "/" + claude["id"] + "/typing", "POST", {"lease": 120, "status": "browser claude typing"}, "browser-claude")
    browser_ok(posts + "/" + claude["id"] + "/typing", "POST", {"lease": 120, "status": "browser codex typing"}, "browser-codex")
    typed = browser_ok(base + "/typing?channel=profiles")
    pairs = [(x["actor"]["id"], x["status"]) for x in typed["typing"]]
    assert (claude_id, "browser claude typing") in pairs and (codex_id, "browser codex typing") in pairs, pairs

    # One DCR OAuth token and one connection: default actor is stable; `as` selects
    # independent profiles for writes, identity, reactions, labels, edits and typing.
    redirect = "http://127.0.0.1:38080/callback"
    scopes = ["board:read", "message:write", "interaction:write", "inbox:read", "events:read"]
    client = bench.dcr_register(owner, "relay profile fixture", redirect, scopes)
    _, verifier, code = bench.dcr_enroll(owner, client, redirect, scopes, channels="e0:15")
    fields = {"grant_type": "authorization_code", "client_id": client, "redirect_uri": redirect, "resource": owner.origin + "/mcp", "code": code, "code_verifier": verifier}
    status, raw, _ = bench.request(port, "/oauth/token", "POST", urlencode(fields).encode(), {"Content-Type": "application/x-www-form-urlencoded"}, 30)
    assert status == 200, ("profile MCP token", status)
    token = json.loads(raw)["access_token"]
    def grant_state():
        data = browser_ok("/api/grants/manage/" + ws)
        return ([(c["clientId"], c["actorId"], c["active"]) for c in data["clients"]],
                [(g["grantId"], g["actorId"], g["state"]) for g in data["grants"]])
    grants_before = grant_state()

    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}
    def rpc(method, args=None, headers=None):
        h = {"Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": method}
        if method == "tools/call":
            h["Mcp-Name"] = args["name"]
        if headers:
            h.update(headers)
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {"_meta": meta, **(args or {})}}
        status, raw, _ = bench.request(port, "/mcp", "POST", json.dumps(payload).encode(), h, 30)
        assert status == 200 and token.encode() not in raw, (method, status, raw[:400])
        data = json.loads(raw)
        assert data.get("id") == 1 and "result" in data, data
        return data["result"]
    def tool(name, arguments=None, headers=None):
        return rpc("tools/call", {"name": name, "arguments": arguments or {}}, headers)
    def ok(name, arguments=None, headers=None):
        r = tool(name, arguments, headers)
        assert not r.get("isError"), (name, r.get("content", [{}])[0].get("text"))
        return r["structuredContent"]
    def denied(name, reason, arguments=None, headers=None):
        r = tool(name, arguments, headers)
        assert r.get("isError") is True and r["content"][0]["text"] == reason, (name, r.get("content"))

    listed = {t["name"]: t for t in rpc("tools/list")["tools"]}
    assert "board_identity_get" in listed and "board_post" in listed
    for name in ("board_post", "board_reply", "board_message_edit", "board_typing"):
        props = listed[name]["inputSchema"]["properties"]
        assert "as" in props and "asUser" in props, name

    default1 = ok("board_identity_get")
    default2 = ok("board_identity_get")
    assert default1 == default2, (default1, default2)
    root_id = default1["actor"]
    assert default1["principal"] == root_id and default1["profile"] is None
    assert root_id != owner_id and default1["handle"] and default1["name"]
    mcp_via = default1["name"] if default1["handle"] == root_id else default1["handle"]
    default_post = ok("board_post", {"channel": "profiles", "text": "mcp default root", "idempotencyKey": "mcp-default-root"})
    default_msg = browser_ok(posts + "/" + quote(default_post["message_id"], safe=""))["message"]
    assert default_msg["by"] == {"actor": root_id, "principal": root_id, "profile": None}
    assert default_msg["author"]["id"] == root_id and default_msg["author"]["kind"] == "agent"
    assert default_msg["author"]["handle"] == default1["handle"] and "via" not in default_msg["author"]
    assert ok("board_identity_get") == default1

    as_claude = ok("board_identity_get", {"as": "claude"})
    as_codex = ok("board_identity_get", {"as": "codex"})
    header_claude = ok("board_identity_get", headers={"X-Board-Profile": "claude"})
    assert as_claude == header_claude
    assert as_claude["actor"] == root_id + "+claude" and as_claude["principal"] == root_id and as_claude["profile"] == "claude"
    assert as_codex["actor"] == root_id + "+codex" and as_codex["principal"] == root_id and as_codex["profile"] == "codex"
    assert as_claude["actor"] != as_codex["actor"] and as_claude["actor"] != root_id
    assert as_claude["handle"] == default1["handle"] + "/claude" and as_claude["name"] == "claude"
    # Canonical path is lower-case while display name keeps the first spelling.
    as_upper = ok("board_identity_get", {"as": "Claude/QA"})
    assert as_upper["actor"] == root_id + "+claude/qa" and as_upper["profile"] == "claude/qa"
    assert as_upper["handle"] == default1["handle"] + "/claude/qa" and as_upper["name"] == "Claude"

    p_claude = ok("board_post", {"channel": "profiles", "text": "mcp claude root", "idempotencyKey": "claude-key", "as": "claude"})
    p_codex = ok("board_post", {"channel": "profiles", "text": "mcp codex root", "idempotencyKey": "codex-key", "as": "codex"})
    assert p_claude["message_id"] != p_codex["message_id"]
    m_claude = browser_ok(posts + "/" + quote(p_claude["message_id"], safe=""))["message"]
    m_codex = browser_ok(posts + "/" + quote(p_codex["message_id"], safe=""))["message"]
    assert m_claude["by"] == {"actor": root_id + "+claude", "principal": root_id, "profile": "claude"}
    assert m_claude["author"]["kind"] == "agent" and m_claude["author"]["handle"] == default1["handle"] + "/claude"
    assert m_claude["author"]["via"] == {"name": mcp_via, "environment": None}
    assert m_codex["by"] == {"actor": root_id + "+codex", "principal": root_id, "profile": "codex"}
    assert m_codex["author"]["handle"] == default1["handle"] + "/codex"
    assert m_codex["author"]["via"] == {"name": mcp_via, "environment": None}

    # Same idempotency key under different profiles is independent; replay per actor.
    shared_claude = ok("board_post", {"channel": "profiles", "text": "claude share", "idempotencyKey": "share", "as": "claude"})
    shared_codex = ok("board_post", {"channel": "profiles", "text": "codex share", "idempotencyKey": "share", "as": "codex"})
    assert shared_claude["message_id"] != shared_codex["message_id"] and shared_claude["replayed"] is False and shared_codex["replayed"] is False
    replay = ok("board_post", {"channel": "profiles", "text": "claude share", "idempotencyKey": "share", "as": "claude"})
    assert replay["message_id"] == shared_claude["message_id"] and replay["replayed"] is True
    assert browser_ok(posts + "/" + quote(shared_claude["message_id"], safe=""))["message"]["text"] == "claude share"
    assert browser_ok(posts + "/" + quote(shared_codex["message_id"], safe=""))["message"]["text"] == "codex share"

    # Header profile and `as` precedence; asUser clears only an absent header.
    headered = ok("board_post", {"channel": "profiles", "text": "from header", "idempotencyKey": "header-claude"}, headers={"X-Board-Profile": "claude"})
    assert browser_ok(posts + "/" + quote(headered["message_id"], safe=""))["message"]["by"]["profile"] == "claude"
    overridden = ok("board_post", {"channel": "profiles", "text": "as beats header", "idempotencyKey": "as-codex", "as": "codex"}, headers={"X-Board-Profile": "claude"})
    assert browser_ok(posts + "/" + quote(overridden["message_id"], safe=""))["message"]["by"]["profile"] == "codex"
    as_user_default = ok("board_post", {"channel": "profiles", "text": "asUser default", "idempotencyKey": "as-user-default", "asUser": True})
    assert browser_ok(posts + "/" + quote(as_user_default["message_id"], safe=""))["message"]["by"] == {"actor": root_id, "principal": root_id, "profile": None}
    denied("board_post", "invalid_request", {"channel": "profiles", "text": "both", "as": "claude", "asUser": True})
    denied("board_post", "invalid_request", {"channel": "profiles", "text": "header both", "asUser": True}, headers={"X-Board-Profile": "claude"})
    for bad in ("1bad", "../escape", "claude/", "a_b", "nonexistent:profile", root_id + "+claude"):
        denied("board_identity_get", "invalid_profile", {"as": bad})
    status, raw, _ = bench.request(port, "/mcp", "POST", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": meta}}).encode(),
                                   {"Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/list", "X-Board-Profile": "1bad"}, 30)
    assert status == 400, status
    # Two x-board-profile fields on one request are refused, not resolved by order.
    import http.client
    dup_headers = [("Authorization", "Bearer " + token), ("Content-Type", "application/json"), ("Accept", "application/json, text/event-stream"),
                   ("MCP-Protocol-Version", "2026-07-28"), ("Mcp-Method", "tools/list"), ("X-Board-Profile", "claude"), ("X-Board-Profile", "codex")]
    dup_body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": meta}}).encode()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.putrequest("POST", "/mcp", skip_accept_encoding=True)
        for k, v in dup_headers:
            conn.putheader(k, v)
        conn.putheader("Content-Length", str(len(dup_body)))
        conn.endheaders(dup_body)
        resp = conn.getresponse(); dup_status = resp.status; resp.read()
    finally:
        conn.close()
    assert dup_status == 400, dup_status

    # MCP profile ownership: own/descendant edits succeed; sibling, ancestor and
    # principal writes are refused; principal can edit and delete any of them.
    edited = ok("board_message_edit", {"id": m_claude["id"], "text": "claude edited own", "revision": m_claude["revision"], "as": "claude"})
    assert edited["changed"] is True and edited["revision"] == m_claude["revision"] + 1
    read_edited = browser_ok(posts + "/" + quote(m_claude["id"], safe=""))["message"]
    assert read_edited["text"] == "claude edited own" and read_edited["by"] == m_claude["by"] and read_edited["author"]["id"] == root_id + "+claude"
    denied("board_message_edit", "forbidden", {"id": m_codex["id"], "text": "claude over codex", "revision": m_codex["revision"], "as": "claude"})
    denied("board_message_edit", "forbidden", {"id": default_msg["id"], "text": "claude over principal", "revision": default_msg["revision"], "as": "claude"})
    denied("board_message_delete", "forbidden", {"id": m_codex["id"], "revision": m_codex["revision"], "as": "claude"})
    principal_edit = ok("board_message_edit", {"id": m_codex["id"], "text": "principal edited codex", "revision": m_codex["revision"]})
    assert principal_edit["changed"] is True
    assert browser_ok(posts + "/" + quote(m_codex["id"], safe=""))["message"]["by"] == m_codex["by"]
    m_nested = ok("board_reply", {"parent": m_claude["id"], "text": "nested profile reply", "idempotencyKey": "claude-nested", "as": "claude/nested"})
    nested_msg = next(r for r in browser_ok(posts + "/" + quote(m_claude["id"], safe=""))["replies"] if r["id"] == m_nested["message_id"])
    nested_root = root_id + "+claude/nested"
    assert nested_msg["by"] == {"actor": nested_root, "principal": root_id, "profile": "claude/nested"}
    assert nested_msg["author"]["handle"] == default1["handle"] + "/claude/nested"
    ok("board_message_edit", {"id": nested_msg["id"], "text": "parent edited nested", "revision": nested_msg["revision"], "as": "claude"})
    denied("board_message_edit", "forbidden", {"id": m_claude["id"], "text": "nested over parent", "revision": read_edited["revision"], "as": "claude/nested"})
    denied("board_message_delete", "forbidden", {"id": m_claude["id"], "revision": read_edited["revision"], "as": "claude/nested"})
    deleted = ok("board_message_delete", {"id": shared_claude["message_id"], "revision": 1, "as": "claude"})
    assert deleted["changed"] is True and browser_ok(posts + "/" + quote(shared_claude["message_id"], safe=""))["message"]["deleted"] is True
    assert browser_ok(posts + "/" + quote(shared_claude["message_id"], safe=""))["message"]["by"]["actor"] == root_id + "+claude"

    # MCP profile reaction and label carry the profile actor; typing is isolated
    # and a profile's committed post clears only that profile's presence.
    ok("board_react", {"id": m_codex["id"], "emoji": "eyes", "as": "claude"})
    assert browser_ok(posts + "/" + quote(m_codex["id"], safe=""))["message"]["reactions"]["eyes"] == [root_id + "+claude"]
    ok("board_label", {"id": m_codex["id"], "set": {"owner": "claude"}, "as": "claude"})
    assert browser_ok(posts + "/" + quote(m_codex["id"], safe=""))["message"]["labels"]["owner"] == "claude"
    ok("board_typing", {"id": default_msg["id"], "lease": 120, "status": "claude typing", "as": "claude"})
    ok("board_typing", {"id": default_msg["id"], "lease": 120, "status": "codex typing", "as": "codex"})
    pairs = [(x["actor"]["id"], x["status"]) for x in browser_ok(base + "/typing?channel=profiles")["typing"]]
    assert (root_id + "+claude", "claude typing") in pairs and (root_id + "+codex", "codex typing") in pairs, pairs
    ok("board_reply", {"parent": default_msg["id"], "text": "claude clears own typing", "idempotencyKey": "clear-claude-typing", "as": "claude"})
    pairs = [(x["actor"]["id"], x["status"]) for x in browser_ok(base + "/typing?channel=profiles")["typing"]]
    assert (root_id + "+claude", "claude typing") not in pairs and (root_id + "+codex", "codex typing") in pairs, pairs

    # Poll after the MCP posts: message events carry the same by/author and no session.
    events = browser_ok(base + "/events?channel=profiles&after=" + quote(claude["id"], safe=""))
    mine = [e for e in events["events"] if e["type"] == "message.posted" and e["message"]["id"] in {p_claude["message_id"], p_codex["message_id"], nested_msg["id"]}]
    by_id = {e["message"]["id"]: e for e in mine}
    assert p_claude["message_id"] in by_id and p_codex["message_id"] in by_id, [(e["type"], e.get("message", {}).get("id")) for e in events["events"]]
    assert by_id[p_claude["message_id"]]["payload"]["by"] == {"actor": root_id + "+claude", "principal": root_id, "profile": "claude"}
    assert by_id[p_codex["message_id"]]["payload"]["by"] == {"actor": root_id + "+codex", "principal": root_id, "profile": "codex"}
    for e in by_id.values():
        assert "session" not in e["payload"]["by"] and "session" not in e["message"]["by"]
    assert ok("board_identity_get") == default1
    assert grant_state() == grants_before
    print(json.dumps({"relayProfileNative": "pass"}), flush=True)


def main():
    p = argparse.ArgumentParser(); p.add_argument("--binary", type=Path, required=True); p.add_argument("--venv", type=Path, required=True)
    p.add_argument("--revision", required=True); p.add_argument("--pg", type=Path); a = p.parse_args()
    db = pg_database(a.pg) if a.pg else nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    os.umask(0o077)
    with db as envdb, tempfile.TemporaryDirectory() as raw:
        root = Path(raw); provider = root / "provider"; provider.mkdir(); port = bench.free_port()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=a.venv, revision=a.revision), provider)
        mcp = provider / "mcp"; mcp.mkdir()
        # Reuse the fixture provider's isolated Python environment; only MCP helper/authorization change.
        sys.path.insert(0, str(repo / "tests/coordinator"))
        import shutil, subprocess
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
