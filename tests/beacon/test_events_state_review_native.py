#!/usr/bin/env python3
"""Review evidence for EventState text/before_text/text_hash on real SQLite/PostgreSQL.

Covers Sol's review requirements:
  1. rollback compatibility: 4a9ed59 reads state rows written by this build on
     feed after, feed last, and SSE resume (when --old-binary is given).
  2. deletion scrubs text, before_text and text_hash on own, moderator,
     delegated, attachment-only and task-root delete paths; direct table query;
     timing for a message with 1,000 events.
  3. visibility: historic text only to callers who can read the channel now;
     read removed after edit, channel rename, delegated narrowed grant.
  4. size: two 10,000 UTF-16-unit texts in an edit state, worst-case JSON
     escaping, row/response limits.
  5. text_hash stays internal (API, SSE, MCP, source scan).

Disposable loopback fixtures only; no production data or credentials.
"""
import argparse
import contextlib
import html as html_mod
import json
import os
import pathlib
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

repo = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/coordinator"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import bench
import providers as fixtures
from test_sse_native import Stream


class Team:
    def __init__(self, root, port, env, base, ws, owner, backend, sql_exec, sql_query):
        self.root = root
        self.port = port
        self.env = env
        self.base = base
        self.ws = ws
        self.owner = owner
        self.backend = backend
        self.sql_exec = sql_exec
        self.sql_query = sql_query
        self.origin = f"http://127.0.0.1:{port}"

    def request(self, path, method="GET", body=None, browser=None, headers=None, raw=None, timeout=30):
        h = dict(headers or {})
        if browser is not None:
            base_headers = browser.headers(method != "GET")
            base_headers.update(h)
            h = base_headers
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        status, raw_body, out_headers = bench.request(self.port, path, method, data, h, timeout)
        return status, raw_body, out_headers

    def ok(self, path, method="GET", body=None, browser=None, headers=None, raw=None, timeout=30, expect=(200, 201)):
        status, raw_body, out_headers = self.request(path, method, body, browser, headers, raw, timeout)
        assert status in expect, (method, path, status, raw_body[:300])
        try:
            return json.loads(raw_body) if raw_body else None
        except Exception:
            return raw_body

    def api(self, path, method="GET", body=None, browser=None, **kw):
        return self.ok(self.base + path, method, body, browser=browser or self.owner, **kw)

    def events_raw(self, query):
        qs = urlencode([(k, str(v)) for k, v in query.items()])
        status, raw, _ = self.request(self.base + "/events" + ("?" + qs if qs else ""), browser=self.owner)
        return status, raw.decode("utf-8", "replace")

    def events(self, browser=None, **query):
        qs = urlencode([(k, str(v)) for k, v in query.items()])
        status, raw, _ = self.request(self.base + "/events" + ("?" + qs if qs else ""), browser=browser or self.owner)
        assert status == 200, (status, raw[:300])
        return json.loads(raw)

    def post(self, channel, text, browser=None, **extra):
        body = {"channel": channel, "text": text}
        body.update(extra)
        return self.api("/messages", "POST", body, browser=browser)["message"]

    def revision(self, mid, browser=None):
        return self.api("/messages/" + mid, browser=browser)["message"]["revision"]

    def edit(self, mid, text, revision=None, browser=None):
        body = {"text": text}
        if revision is not None:
            body["revision"] = revision
        return self.api("/messages/" + mid + "/edit", "POST", body, browser=browser)["message"]

    def delete(self, mid, revision=None, browser=None):
        body = {}
        if revision is not None:
            body["revision"] = revision
        return self.api("/messages/" + mid + "/delete", "POST", body, browser=browser)["message"]

    def label(self, mid, body, browser=None):
        return self.api("/messages/" + mid + "/labels", "POST", body, browser=browser)

    def react(self, mid, emoji="eyes", remove=False, browser=None):
        return self.api("/messages/" + mid + "/reactions", "POST", {"emoji": emoji, "remove": remove}, browser=browser)

    def tasks_create(self, channel, text, browser=None):
        return self.api("/tasks", "POST", {"channel": channel, "text": text}, browser=browser)["task"]

    def state_rows(self, mid):
        return self.sql_query(
            "SELECT s.seq,s.state_json FROM event_states s JOIN events e ON e.workspace_id=s.workspace_id AND e.seq=s.seq "
            "WHERE s.workspace_id=? AND e.subject_id=? AND (e.subject_type='message' OR e.subject_type='task') ORDER BY s.seq",
            (self.ws, mid),
        )

    def assert_scrubbed(self, mid, secrets_):
        rows = self.state_rows(mid)
        assert rows, ("no event states for", mid)
        for seq, state in rows:
            for secret in secrets_:
                assert secret not in state, ("state leak", mid, seq, secret, state[:200])
            obj = json.loads(state)
            assert obj.get("text") is None, (mid, seq, "text", obj.get("text"))
            assert obj.get("before_text") is None, (mid, seq, "before_text", obj.get("before_text"))
            assert obj.get("text_hash") is None, (mid, seq, "text_hash", obj.get("text_hash"))
        message_rows = self.sql_query(
            "SELECT text,deleted FROM messages WHERE workspace_id=? AND message_id=?", (self.ws, mid)
        )
        assert len(message_rows) == 1 and message_rows[0][0] == "" and bool(message_rows[0][1]), message_rows
        event_rows = self.sql_query(
            "SELECT data_json FROM events WHERE workspace_id=? AND subject_id=? AND (subject_type='message' OR subject_type='task')",
            (self.ws, mid),
        )
        for (data_json,) in event_rows:
            for secret in secrets_:
                assert secret not in data_json, ("event payload leak", mid, secret, data_json)
        return len(rows)


def make_mcp_provider(providers_root, venv, revision):
    """Copy the fixture OAuth helper into a separate mcp provider root."""
    mcp = providers_root / "mcp"
    if mcp.exists():
        return
    mcp.mkdir()
    src = providers_root / "google" / "venv"
    shutil.copytree(src, mcp / "venv", symlinks=False,
                    ignore=lambda path, names: ["lib64"] if pathlib.Path(path) == src and "lib64" in names else [])
    for name in ("helper.py", "authorization.py"):
        raw = subprocess.check_output(["git", "-C", str(repo), "show", f"{revision}:src/auth/mcp/{name}"])
        (mcp / name).write_bytes(raw)


def invite_member(team, email="member@example.invalid", code="member", role="member"):
    inv = team.owner.json_call("/api/invitations/issue", "POST", {"workspaceId": team.ws, "email": email, "role": role})
    b = bench.Browser(team.port)
    s = b.json_call("/api/session")
    b.csrf = s["csrf"]
    start = b.json_call("/auth/google/start", "POST",
                        {"enrollment": "invite", "token": inv["token"], "workspaceId": team.ws})
    state = parse_qs(urlsplit(start["authorizationUrl"]).query)["state"][0]
    status, _, headers = b.call("/auth/google/callback?" + urlencode({"state": state, "code": code}))
    assert status == 303 and any(k.lower() == "location" and v == "/board/workspaces" for k, v in headers), status
    me = b.json_call("/api/session")
    assert me["state"] == "signedIn" and me["workspaces"][0]["id"] == team.ws, me
    b.csrf = me["csrf"]
    return b, me


def mcp_rpc(team, token, method, params=None):
    headers = {
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": method,
    }
    if method == "tools/call":
        headers["Mcp-Name"] = params["name"]
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": {
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
            },
            **(params or {}),
        },
    }
    status, raw, _ = bench.request(team.port, "/mcp", "POST", json.dumps(body).encode(), headers, 30)
    assert status == 200, ("MCP HTTP", method, status, raw[:300])
    data = json.loads(raw)
    assert data.get("id") == 1, data
    return data


def mcp_tool(team, token, name, args=None):
    payload = mcp_rpc(team, token, "tools/call", {"name": "board_" + name, "arguments": args or {}})
    assert "result" in payload, payload
    result = payload["result"]
    if result.get("isError"):
        raise AssertionError(("MCP tool failed", name, result.get("content")))
    return result.get("structuredContent", {})


def mcp_tool_error(team, token, name, args, want):
    payload = mcp_rpc(team, token, "tools/call", {"name": "board_" + name, "arguments": args or {}})
    result = payload.get("result", {})
    assert result.get("isError") is True, (name, result)
    text = result.get("content", [{}])[0].get("text")
    assert text == want, (name, text, want)
    return text


def mcp_enroll(team, label, scopes, path=None, mask=None, global_mask=None):
    redirect = "http://127.0.0.1:38080/callback"
    client = bench.dcr_register(team.owner, label, redirect, scopes)
    if path is None and global_mask is None:
        q, verifier, code = bench.dcr_enroll(team.owner, client, redirect, scopes)
    else:
        import base64, hashlib
        from html.parser import HTMLParser
        class Review(HTMLParser):
            def __init__(self):
                super().__init__()
                self.review = None
            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                if tag == "input" and a.get("name") == "review":
                    self.review = a.get("value")
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        q = {
            "response_type": "code",
            "client_id": client,
            "redirect_uri": redirect,
            "scope": " ".join(scopes),
            "state": secrets.token_urlsafe(24),
            "resource": team.origin + "/mcp",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        status, raw, _ = team.owner.call("/oauth/authorize?" + urlencode(q))
        page = Review()
        page.feed(raw.decode())
        assert status == 200 and page.review, ("consent review", status)
        text = raw.decode()
        if path is None:
            key = "x"
        else:
            needle = f'data-channel data-path="{path}"'
            at = text.find(needle)
            assert at != -1, ("consent missing channel", path)
            found = re.search(r'data-can-selected value="(e[0-9]+)"', text[at:at + 2500])
            assert found, ("consent channel key", path)
            key = found.group(1)
        headers = team.owner.headers()
        headers.update({"Content-Type": "application/x-www-form-urlencoded", "Origin": team.origin})
        values = {
            "review": page.review,
            "query": urlencode(q),
            "choice": "0",
            "decision": "approve",
            "csrf": team.owner.csrf,
            "confirm": "yes",
            "channels": f"{key}:{global_mask if global_mask is not None else mask}",
        }
        status, _, out_headers = bench.request(team.port, "/oauth/authorize", "POST", urlencode(values).encode(), headers, 30)
        assert status == 303, ("consent approval", status, out_headers)
        loc = urlsplit(dict((k.lower(), v) for k, v in out_headers)["location"])
        code = parse_qs(loc.query)["code"][0]
    fields = {
        "grant_type": "authorization_code",
        "client_id": client,
        "redirect_uri": redirect,
        "resource": team.origin + "/mcp",
        "code": code,
        "code_verifier": verifier,
    }
    status, raw, _ = bench.request(team.port, "/oauth/token", "POST", urlencode(fields).encode(),
                                   {"Content-Type": "application/x-www-form-urlencoded"}, 30)
    assert status == 200, ("token exchange", status, raw[:300])
    return json.loads(raw)["access_token"]


@contextlib.contextmanager
def serving(team, binary):
    with bench.process([binary, "serve"], team.root, team.env, team.port, 60, grace=25) as (proc, *_):
        yield proc
    assert proc.returncode == 0, ("server shutdown", proc.returncode)


def uuid_units(s):
    # Python len counts code points; compute UTF-16 code units like the server.
    return len(s.encode("utf-16-le")) // 2


def run_backend(binary, old_binary, venv, revision, scratch, pg_native, backend, report):
    tag = "postgres" if backend == "postgres" else "sqlite"
    db_ctx = fixtures.database(pg_native, True) if backend == "postgres" else contextlib.nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    metrics = {"backend": tag}
    with tempfile.TemporaryDirectory(dir=scratch, prefix=f"events-review-{tag}-") as raw_root:
        root = pathlib.Path(raw_root)
        providers = root / "providers"
        providers.mkdir()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=revision), providers)
        make_mcp_provider(providers, venv, revision)
        with db_ctx as db_env, tempfile.TemporaryDirectory(dir=scratch, prefix=f"events-review-data-{tag}-") as raw_data:
            data_root = pathlib.Path(raw_data)
            port = bench.free_port()
            origin = f"http://127.0.0.1:{port}"
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(data_root),
                "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
                "BOARD_DATA_DIR": str(data_root / "data"),
                "BOARD_STORAGE_DRIVER": "local",
                "BOARD_BIND": "127.0.0.1",
                "BOARD_PORT": str(port),
                "BOARD_PUBLIC_URL": origin,
                "BOARD_AUTH_PROVIDER_ROOT": str(providers),
                "BOARD_MCP_ENABLED": "true",
                "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
                "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
                "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
                "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
                "BOARD_MIGRATIONS": "auto",
                "BOARD_REQUEST_TIMEOUT_SECONDS": "30",
                "BOARD_STREAM_IDLE_SECONDS": "5",
                "BLOOD_WORKERS": "8",
                **db_env,
            }
            bench.operator(binary, "migrate", data_root, env, 60)
            proof = bench.operator(binary, "bootstrap-owner", data_root, env, 60).decode().strip()
            if backend == "postgres":
                import psycopg
                def sql_exec(statement, params=()):
                    with psycopg.connect(db_env["BOARD_DB_URL"], autocommit=True) as conn:
                        conn.execute(statement.replace("?", "%s"), params)
                def sql_query(statement, params=()):
                    with psycopg.connect(db_env["BOARD_DB_URL"], autocommit=True) as conn:
                        rows = conn.execute(statement.replace("?", "%s"), params).fetchall()
                        return [(tuple(r)) for r in rows]
            else:
                sqlite_path = data_root / "data" / "board.sqlite3"
                def sql_exec(statement, params=()):
                    with sqlite3.connect(sqlite_path, timeout=10) as conn:
                        conn.execute("PRAGMA foreign_keys=ON")
                        conn.execute(statement, params)
                        conn.commit()
                def sql_query(statement, params=()):
                    with sqlite3.connect(sqlite_path, timeout=10) as conn:
                        return [tuple(r) for r in conn.execute(statement, params).fetchall()]
            team = Team(data_root, port, env, "", "", None, backend, sql_exec, sql_query)
            with serving(team, binary):
                owner = bench.Browser(port)
                base, _ = owner.login(proof, 60)
                team.base = base
                team.ws = base.rsplit("/", 1)[1]
                team.owner = owner
                owner_cookie = "; ".join(k + "=" + v for k, v in owner.cookies.items())

                for ch in ("general", "scrub", "task-scrub", "size", "vis-read", "vis-old", "rollback", "agent-deny"):
                    owner.json_call(base + "/channels", "POST", {"path": ch})

                # ---- 2. Deletion scrub paths ----
                scrub_results = {}

                # Own delete, with create + edit + label + reaction states.
                s1a, s1b = "OWN_SECRET_FIRST_" + secrets.token_hex(4), "OWN_SECRET_LAST_" + secrets.token_hex(4)
                m = team.post("scrub", s1a)
                team.edit(m["id"], s1b, 1)
                team.label(m["id"], {"set": {"stage": "one"}})
                team.react(m["id"], "eyes")
                team.delete(m["id"], team.revision(m["id"]))
                scrub_results["own"] = team.assert_scrubbed(m["id"], [s1a, s1b])

                # Moderator delete: another human deletes a member's message.
                member, _ = invite_member(team)
                sm1, sm2 = "MOD_SECRET_FIRST_" + secrets.token_hex(4), "MOD_SECRET_LAST_" + secrets.token_hex(4)
                mm = team.post("scrub", sm1, browser=member)
                team.edit(mm["id"], sm2, 1, browser=member)
                team.delete(mm["id"], team.revision(mm["id"], browser=member), browser=owner)
                scrub_results["moderator"] = team.assert_scrubbed(mm["id"], [sm1, sm2])

                # Delegated delete via actual MCP board_message_delete.
                agent_delete_token = mcp_enroll(team, "delete evidence", ["board:read", "message:write"], global_mask=3)
                da1, da2 = "DELEG_SECRET_FIRST_" + secrets.token_hex(4), "DELEG_SECRET_LAST_" + secrets.token_hex(4)
                made = mcp_tool(team, agent_delete_token, "post",
                                {"channel": "scrub", "text": da1, "idempotencyKey": "review-deleg-delete"})
                dm = made["message_id"]
                ed = mcp_tool(team, agent_delete_token, "message_edit", {"id": dm, "text": da2, "revision": 1})
                assert ed.get("revision") == 2, ed
                dd = mcp_tool(team, agent_delete_token, "message_delete", {"id": dm, "revision": 2})
                assert dd.get("changed") is True, dd
                scrub_results["delegated"] = team.assert_scrubbed(dm, [da1, da2])

                # Attachment-only delete (empty text, one attachment).
                attach_headers = owner.headers(True)
                attach_headers.update({"Content-Type": "application/octet-stream",
                                       "X-Board-Channel": "scrub", "X-Board-Filename": "evidence.txt"})
                status, raw_attach, _ = bench.request(port, base + "/attachments", "POST", b"attachment only", attach_headers, 30)
                assert status == 201, (status, raw_attach[:200])
                attachment_id = json.loads(raw_attach)["attachment"]["id"]
                am = team.post("scrub", "", attachments=[attachment_id])
                assert am["text"] == "" and am["attachments"][0]["id"] == attachment_id, am
                team.delete(am["id"], team.revision(am["id"]))
                scrub_results["attachment_only"] = team.assert_scrubbed(am["id"], ["attachment only"])

                # Task-root delete with task events present.
                t1, t2 = "TASK_SECRET_FIRST_" + secrets.token_hex(4), "TASK_SECRET_LAST_" + secrets.token_hex(4)
                tm = team.tasks_create("task-scrub", t1)
                team.edit(tm["id"], t2, 1)
                claim = team.api("/tasks/" + tm["id"] + "/claim", "POST", {"lease": 60})
                assert claim.get("claim"), claim
                team.delete(tm["id"], team.revision(tm["id"]))
                scrub_results["task_root"] = team.assert_scrubbed(tm["id"], [t1, t2])
                metrics["deletion_state_rows_scrubbed"] = scrub_results

                # Cost: message with 1,000 events.
                cost_msg = team.post("scrub", "COST_SECRET_" + secrets.token_hex(4))
                cid = cost_msg["id"]
                for i in range(1000):
                    team.react(cid, "eyes", remove=(i % 2 == 1))
                cost_states_before = len(team.state_rows(cid))
                assert cost_states_before >= 1001, cost_states_before
                time.sleep(0.05)
                start = time.perf_counter()
                team.delete(cid, team.revision(cid))
                cost_ms = (time.perf_counter() - start) * 1000.0
                scrubbed_states = team.assert_scrubbed(cid, ["COST_SECRET_"])
                assert scrubbed_states >= cost_states_before + 1, (scrubbed_states, cost_states_before)

                base_msg = team.post("scrub", "BASE_SECRET_" + secrets.token_hex(4))
                time.sleep(0.05)
                start = time.perf_counter()
                team.delete(base_msg["id"], team.revision(base_msg["id"]))
                baseline_ms = (time.perf_counter() - start) * 1000.0
                team.assert_scrubbed(base_msg["id"], ["BASE_SECRET_"])
                metrics["scrub_cost"] = {
                    "events_before_delete": cost_states_before,
                    "states_after_delete": scrubbed_states,
                    "delete_ms_1000_events": round(cost_ms, 2),
                    "baseline_delete_ms": round(baseline_ms, 2),
                    "delta_ms": round(cost_ms - baseline_ms, 2),
                }
                print(f"SCRUB_COST {tag} states={scrubbed_states} delete_1k={cost_ms:.2f}ms baseline={baseline_ms:.2f}ms delta={cost_ms-baseline_ms:.2f}ms", flush=True)

                # ---- 3. Visibility ----
                mem_me = member.json_call("/api/session")
                member_id = mem_me["actor"]["id"]
                # A. read removed after edit: member sees edited message first, then loses channel read.
                va1, va2 = "VIS_READ_OLD_" + secrets.token_hex(4), "VIS_READ_NEW_" + secrets.token_hex(4)
                v1 = team.post("vis-read", va1)
                team.edit(v1["id"], va2, 1)
                before = team.events(browser=member, channel="vis-read", last="10", all="true")
                assert any(e["message"]["id"] == v1["id"] for e in before["events"]), before
                assert va2 in json.dumps(before), "member could not read before removal"
                sql_exec("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path='vis-read'", (team.ws,))
                # Ensure no explicit channel access row exists for the member.
                sql_exec("DELETE FROM channel_access WHERE workspace_id=? AND actor_id=? AND channel_id=(SELECT channel_id FROM channels WHERE workspace_id=? AND path='vis-read')", (team.ws, member_id, team.ws))
                after_removed = team.events(browser=member, channel="vis-read", last="10", all="true")
                body_removed = json.dumps(after_removed)
                assert va1 not in body_removed and va2 not in body_removed and v1["id"] not in body_removed, after_removed
                assert after_removed["events"] == [], after_removed
                all_removed = team.events(browser=member, last="100", all="true")
                body_all = json.dumps(all_removed)
                assert va1 not in body_all and va2 not in body_all and v1["id"] not in body_all, "leak after read removed"
                metrics["visibility_read_removed"] = {"before_events": len(before["events"]), "after_events": len(after_removed["events"])}

                # B. channel renamed: old path no longer matches; new path shows current channel and text.
                vb1, vb2 = "VIS_RENAME_OLD_" + secrets.token_hex(4), "VIS_RENAME_NEW_" + secrets.token_hex(4)
                v2 = team.post("vis-old", vb1)
                team.edit(v2["id"], vb2, 1)
                old_path, new_path = "vis-old", "vis-renamed-" + secrets.token_hex(2)
                team.api("/channels/rename", "POST", {"from": old_path, "to": new_path})
                old_filter = team.events(browser=member, channel=old_path, last="50", all="true")
                assert old_filter["events"] == [], old_filter
                assert vb1 not in json.dumps(old_filter) and vb2 not in json.dumps(old_filter) and v2["id"] not in json.dumps(old_filter)
                new_filter = team.events(browser=member, channel=new_path, last="50", all="true")
                body_new = json.dumps(new_filter)
                assert vb2 in body_new and v2["id"] in body_new and old_path not in body_new, new_filter
                assert any(e["message"]["channel"] == new_path for e in new_filter["events"] if e.get("message") and e["message"]["id"] == v2["id"]), new_filter
                metrics["visibility_rename"] = {"old_events": len(old_filter["events"]), "new_events": len(new_filter["events"])}

                # C. delegated caller with narrowed access (MCP grant limited to one channel).
                vc1, vc2 = "VIS_DELEG_OLD_" + secrets.token_hex(4), "VIS_DELEG_NEW_" + secrets.token_hex(4)
                allowed_ch = "agent-allow-" + secrets.token_hex(2)
                owner.json_call(base + "/channels", "POST", {"path": allowed_ch})
                owner.json_call(base + "/channels", "POST", {"path": "agent-deny-secret"})
                # Edit in a denied channel before narrowing / replay.
                denied_msg = team.post("agent-deny-secret", vc1)
                team.edit(denied_msg["id"], vc2, 1)
                allowed_msg = team.post(allowed_ch, "allowed current")
                agent_vis_token = mcp_enroll(team, "visibility evidence", ["board:read", "events:read"], path=allowed_ch, mask=1)
                replay_pages = []
                replay = mcp_tool(team, agent_vis_token, "events_replay", {"start": "retained", "limit": 50})
                replay_pages.append(replay)
                seen_cursors = set()
                for _ in range(24):
                    if any(e.get("subject", {}).get("id") == allowed_msg["id"] for page in replay_pages for e in page.get("events", [])):
                        break
                    cur = replay.get("cursor")
                    if cur in seen_cursors:
                        break
                    seen_cursors.add(cur)
                    replay = mcp_tool(team, agent_vis_token, "events_replay", {"cursor": cur, "limit": 50})
                    replay_pages.append(replay)
                replay_text = json.dumps(replay_pages)
                assert allowed_msg["id"] in replay_text, replay_pages
                assert vc1 not in replay_text and vc2 not in replay_text and denied_msg["id"] not in replay_text, "delegated leak"
                mcp_tool_error(team, agent_vis_token, "channel_messages", {"channel": "agent-deny-secret"}, "not_found")
                mcp_tool_error(team, agent_vis_token, "thread_get", {"id": denied_msg["id"]}, "not_found")
                hit = mcp_tool(team, agent_vis_token, "search", {"query": vc2})
                assert hit.get("messages") == [], hit
                status_http, raw_http, _ = bench.request(
                    port, base + "/events?last=10&all=true", "GET", None,
                    {"Authorization": "Bearer " + agent_vis_token}, 30)
                assert status_http in (401, 403) and vc1.encode() not in raw_http and vc2.encode() not in raw_http, (status_http, raw_http[:120])
                # Also human member narrowed by a board grant cannot read denied channel through /events.
                member_uid = sql_query("SELECT user_id FROM actors WHERE actor_id=?", (member_id,))[0][0]
                team.api("/grants", "POST", {"principals": [{"kind": "user", "userId": member_uid}], "can": {allowed_ch: ["read"], "agent-deny-secret": []}})
                member_denied = team.events(browser=member, channel="agent-deny-secret", last="50", all="true")
                assert member_denied["events"] == [] and vc1 not in json.dumps(member_denied) and vc2 not in json.dumps(member_denied), member_denied
                member_allowed = team.events(browser=member, channel=allowed_ch, last="50", all="true")
                assert any(e.get("message") and e["message"]["id"] == allowed_msg["id"] for e in member_allowed["events"]), member_allowed
                metrics["visibility_delegated_narrowed"] = {"pages": len(replay_pages), "allowed_events_seen": True, "denied_events": 0}

                # ---- 4. Size ----
                old_text = "\x01" * 10000
                new_text = "\x02" * 10000
                assert uuid_units(old_text) == 10000 and uuid_units(new_text) == 10000
                cursors_before = team.events()["cursor"]
                size_msg = team.post("size", old_text)
                size_id = size_msg["id"]
                rows_create = team.state_rows(size_id)
                create_state = json.loads(rows_create[-1][1])
                team.edit(size_id, new_text, 1)
                rows_edit = team.state_rows(size_id)
                edit_seq, edit_state_raw = rows_edit[-1]
                edit_state = json.loads(edit_state_raw)
                assert edit_state.get("text") == new_text and edit_state.get("before_text") == old_text, "edit state texts mismatch"
                assert edit_state.get("text_hash") is not None, edit_state
                assert len(edit_state_raw) > 100000, len(edit_state_raw)
                status_last, raw_last, _ = bench.request(
                    port, base + "/events?channel=size&last=10&all=true", "GET", None, owner.headers(), 30)
                assert status_last == 200, (status_last, raw_last[:200])
                last_doc = json.loads(raw_last)
                assert any(e["message"]["id"] == size_id for e in last_doc["events"] if e.get("message")), last_doc
                status_after, raw_after, _ = bench.request(
                    port, base + "/events?channel=size&all=true&after=" + cursors_before, "GET", None, owner.headers(), 30)
                assert status_after == 200, (status_after, raw_after[:200])
                after_doc = json.loads(raw_after)
                assert any(e["message"]["id"] == size_id for e in after_doc["events"] if e.get("message")), after_doc
                assert b"text_hash" not in raw_last and b"before_text" not in raw_last
                assert b"text_hash" not in raw_after and b"before_text" not in raw_after
                metrics["size"] = {
                    "text_utf16_units": [10000, 10000],
                    "create_state_bytes": len(rows_create[-1][1]),
                    "edit_state_bytes": len(edit_state_raw),
                    "edit_state_text_bytes": len(new_text.encode("utf-8")),
                    "last_response_bytes": len(raw_last),
                    "after_response_bytes": len(raw_after),
                }
                print(f"SIZE {tag} create_state={len(rows_create[-1][1])}B edit_state={len(edit_state_raw)}B last_resp={len(raw_last)}B after_resp={len(raw_after)}B", flush=True)

                # ---- 5. text_hash internal ----
                exposed = {}
                exposed["events_last"] = b"text_hash" in raw_last or b"before_text" in raw_last
                exposed["events_after"] = b"text_hash" in raw_after or b"before_text" in raw_after
                status_msg, raw_msg, _ = bench.request(port, base + "/messages/" + size_id, "GET", None, owner.headers(), 30)
                exposed["message"] = b"text_hash" in raw_msg or b"before_text" in raw_msg
                status_search, raw_search, _ = bench.request(port, base + "/threads?channel=size&limit=10", "GET", None, owner.headers(), 30)
                exposed["threads"] = b"text_hash" in raw_search or b"before_text" in raw_search
                # SSE frame
                stream = Stream(port, base + "/events/stream", owner_cookie)
                assert stream.status == 200, stream.status
                pmsg = team.post("size", "sse text_hash frame")
                frame = stream.frame_with(lambda f: f["event"] == "envelope")
                exposed["sse_frame"] = "text_hash" in frame.get("data", "") or "before_text" in frame.get("data", "")
                stream.close()
                # MCP read response
                agent_read_token = mcp_enroll(team, "hash evidence", ["board:read", "events:read"], global_mask=1)
                mcp_thread = mcp_tool(team, agent_read_token, "thread_get", {"id": size_id})
                mcp_replay = mcp_tool(team, agent_read_token, "events_replay", {"start": "retained", "limit": 50})
                exposed["mcp"] = "text_hash" in json.dumps(mcp_thread) or "text_hash" in json.dumps(mcp_replay)
                # Source scan: text_hash only in internal state/feed modules.
                scan = subprocess.run(["grep", "-rln", "text_hash", str(repo / "src")], capture_output=True, text=True)
                hits = sorted(str(pathlib.Path(p).relative_to(repo)) for p in scan.stdout.splitlines() if p)
                expected_internal = {"src/events/log/state.blood", "src/messages/feed.blood"}
                assert set(hits) == expected_internal, ("text_hash source refs", hits)
                assert not any(exposed.values()), exposed
                metrics["text_hash_internal"] = {"exposed": exposed, "source_refs": hits}
                print(f"TEXT_HASH_INTERNAL {tag} refs={hits}", flush=True)

                # ---- 1. Rollback compatibility (new writes, old reads) ----
                if old_binary is not None:
                    flow_sql = []
                    owner.json_call(base + "/channels", "POST", {"path": "rollback-flow"}) if False else None
                    flow_ch = "rollback-flow"
                    # channel name created separately to avoid colliding with earlier rollback channel
                    owner.json_call(base + "/channels", "POST", {"path": flow_ch})
                    before_cursor = team.events()["cursor"]
                    live_stream = Stream(port, base + "/events/stream", owner_cookie)
                    assert live_stream.status == 200
                    rb1_text = "ROLLBACK_CREATED_SECRET_" + secrets.token_hex(4)
                    rb1 = team.post(flow_ch, rb1_text)
                    first_frame = live_stream.frame_with(lambda f: f["event"] == "envelope")
                    stream_cursor = first_frame["id"]
                    rb1_edited = "ROLLBACK_EDITED_SECRET_" + secrets.token_hex(4)
                    team.edit(rb1["id"], rb1_edited, 1)
                    team.label(rb1["id"], {"set": {"stage": "rollback"}})
                    team.react(rb1["id"], "eyes")
                    rb_task = team.tasks_create(flow_ch, "ROLLBACK_TASK_SECRET_" + secrets.token_hex(4))
                    rb3 = team.post(flow_ch, "ROLLBACK_DELETED_SECRET_" + secrets.token_hex(4))
                    team.edit(rb3["id"], "ROLLBACK_DELETED_EDITED_" + secrets.token_hex(4), 1)
                    team.delete(rb3["id"], team.revision(rb3["id"]))
                    live_stream.close()
                    flow_sql = team.sql_query(
                        "SELECT count(*) FROM event_states s JOIN events e ON e.workspace_id=s.workspace_id AND e.seq=s.seq "
                        "WHERE s.workspace_id=? AND e.subject_id IN (?,?) AND (e.subject_type='message' OR e.subject_type='task')",
                        (team.ws, rb1["id"], rb3["id"]),
                    )[0][0]
                    assert flow_sql >= 4, flow_sql
                    metrics["rollback_new_states"] = flow_sql
                # End new-binary server so old can bind same port and DB.

            if old_binary is not None:
                team.env["BOARD_MIGRATIONS"] = "check"
                with serving(team, old_binary):
                    # feed after
                    status, raw_after = team.events_raw({"channel": "rollback-flow", "after": before_cursor, "all": "true"})
                    assert status == 200, ("old feed after", status, raw_after[:300])
                    after_events = json.loads(raw_after)["events"]
                    kinds_after = [e["type"] for e in after_events]
                    for want_kind in ("message.posted", "message.edited", "labels.changed", "reaction.added", "task.created", "message.deleted"):
                        assert want_kind in kinds_after, (want_kind, kinds_after)
                    assert any(e["message"]["id"] == rb1["id"] and e["message"]["text"] == rb1_edited for e in after_events if e.get("message")), "old feed after missing edited live message"
                    # feed last
                    status, raw_last = team.events_raw({"channel": "rollback-flow", "last": "50", "all": "true"})
                    assert status == 200, ("old feed last", status, raw_last[:300])
                    last_events = json.loads(raw_last)["events"]
                    assert last_events and any(e.get("message") and e["message"]["id"] == rb1["id"] for e in last_events), last_events
                    # old API still reads current live message
                    old_msg = team.api("/messages/" + rb1["id"])["message"]
                    assert old_msg["text"] == rb1_edited and old_msg["deleted"] is False, old_msg
                    # SSE resume from the new build's sealed stream cursor.
                    resumed = Stream(port, base + "/events/stream", owner_cookie, {"Last-Event-ID": stream_cursor})
                    assert resumed.status == 200, resumed.status
                    kinds_sse = []
                    deadline = time.monotonic() + 15
                    while time.monotonic() < deadline:
                        f = resumed.frame_with(lambda f: f["event"] in ("envelope", "reset", "closed"), timeout=5)
                        assert f["event"] == "envelope", f
                        env_data = json.loads(f["data"])
                        kinds_sse.append(env_data["kind"])
                        if env_data["kind"] == "message.created" and env_data["subject"]["id"] == rb3["id"]:
                            continue
                        if env_data["kind"] == "message.deleted" and env_data["subject"]["id"] == rb3["id"]:
                            break
                    resumed.close()
                    assert "message.updated" in kinds_sse and "message.deleted" in kinds_sse, kinds_sse
                    metrics["rollback_old_reads"] = {
                        "feed_after_kinds": kinds_after,
                        "feed_last_events": len(last_events),
                        "sse_resume_kinds": kinds_sse,
                    }
                    print(f"ROLLBACK {tag} after_kinds={kinds_after} last_events={len(last_events)} sse_kinds={len(kinds_sse)}", flush=True)
                    # ---- 1b. Round trip: old binary deletes rb1 without scrubbing its state rows ----
                    deleted_old = team.delete(rb1["id"], team.revision(rb1["id"]))
                    assert deleted_old.get("deleted") is True and deleted_old.get("text") == "", deleted_old
                    raw_states = team.sql_query(
                        "SELECT state_json FROM event_states s JOIN events e ON e.workspace_id=s.workspace_id AND e.seq=s.seq "
                        "WHERE s.workspace_id=? AND e.subject_id=? AND (e.subject_type='message' OR e.subject_type='task')",
                        (team.ws, rb1["id"]),
                    )
                    state_blob = json.dumps([row[0] for row in raw_states])
                    assert rb1_text in state_blob and rb1_edited in state_blob, ("old delete unexpectedly scrubbed", len(raw_states))
                    metrics["rollback_roundtrip_old_delete"] = {"state_rows": len(raw_states), "old_text_still_in_state_rows": True}
                # New binary reads again after old binary's unscrubbed delete.
                team.env["BOARD_MIGRATIONS"] = "check"
                with serving(team, binary):
                    status_rt_after, raw_rt_after = team.events_raw({"channel": flow_ch, "after": before_cursor, "all": "true"})
                    assert status_rt_after == 200, (status_rt_after, raw_rt_after[:300])
                    assert rb1_text not in raw_rt_after and rb1_edited not in raw_rt_after, "roundtrip after leak"
                    rt_after = json.loads(raw_rt_after)["events"]
                    assert any(e.get("message") and e["message"]["id"] == rb1["id"] for e in rt_after), "roundtrip after missing rb1"
                    status_rt_last, raw_rt_last = team.events_raw({"channel": flow_ch, "last": "50", "all": "true"})
                    assert status_rt_last == 200, (status_rt_last, raw_rt_last[:300])
                    assert rb1_text not in raw_rt_last and rb1_edited not in raw_rt_last, "roundtrip last leak"
                    rt_last = json.loads(raw_rt_last)["events"]
                    assert any(e.get("message") and e["message"]["id"] == rb1["id"] for e in rt_last), "roundtrip last missing rb1"
                    filter_results = {}
                    for qname, query in (
                        ("after_initial", {"channel": flow_ch, "text": rb1_text, "after": before_cursor, "all": "true"}),
                        ("after_edited", {"channel": flow_ch, "text": rb1_edited, "after": before_cursor, "all": "true"}),
                        ("last_initial", {"channel": flow_ch, "text": rb1_text, "last": "50", "all": "true"}),
                        ("last_edited", {"channel": flow_ch, "text": rb1_edited, "last": "50", "all": "true"}),
                    ):
                        status_f, raw_f = team.events_raw(query)
                        assert status_f == 200, (qname, status_f, raw_f[:200])
                        assert rb1_text not in raw_f and rb1_edited not in raw_f, (qname, "secret leaked")
                        assert json.loads(raw_f)["events"] == [], (qname, raw_f[:300])
                        filter_results[qname] = 0
                    rt_msg = team.api("/messages/" + rb1["id"])["message"]
                    assert rt_msg.get("deleted") is True and rt_msg.get("text") == "", rt_msg
                    rt_stream = Stream(port, base + "/events/stream", owner_cookie, {"Last-Event-ID": stream_cursor})
                    assert rt_stream.status == 200, rt_stream.status
                    rt_sse_kinds = []
                    rt_sse_frames = 0
                    got_rb1_delete = False
                    deadline = time.monotonic() + 15
                    while time.monotonic() < deadline:
                        f = rt_stream.frame_with(lambda f: f["event"] in ("envelope", "reset", "closed"), timeout=5)
                        assert f["event"] == "envelope", f
                        rt_sse_frames += 1
                        assert rb1_text not in f.get("data", "") and rb1_edited not in f.get("data", ""), ("SSE leak", f)
                        env_data = json.loads(f["data"])
                        rt_sse_kinds.append(env_data["kind"])
                        if env_data["kind"] == "message.deleted" and env_data["subject"]["id"] == rb1["id"]:
                            got_rb1_delete = True
                            break
                    rt_stream.close()
                    assert got_rb1_delete, rt_sse_kinds
                    rt_thread = mcp_tool(team, agent_read_token, "thread_get", {"id": rb1["id"]})
                    rt_search1 = mcp_tool(team, agent_read_token, "search", {"query": rb1_text})
                    rt_search2 = mcp_tool(team, agent_read_token, "search", {"query": rb1_edited})
                    rt_pages = []
                    rt_page = mcp_tool(team, agent_read_token, "events_replay", {"start": "retained", "limit": 50})
                    rt_pages.append(rt_page)
                    rt_cursors = set()
                    for _ in range(24):
                        cur = rt_page.get("cursor")
                        if cur in rt_cursors:
                            break
                        rt_cursors.add(cur)
                        rt_page = mcp_tool(team, agent_read_token, "events_replay", {"cursor": cur, "limit": 50})
                        rt_pages.append(rt_page)
                    mcp_blob = json.dumps({"thread": rt_thread, "search1": rt_search1, "search2": rt_search2, "pages": rt_pages})
                    assert rb1_text not in mcp_blob and rb1_edited not in mcp_blob, "MCP leak"
                    assert rt_search1.get("messages") == [] and rt_search2.get("messages") == [], (rt_search1, rt_search2)
                    rt_root = rt_thread.get("root", {})
                    assert rt_root.get("deleted") is True and rt_root.get("text") == "", rt_root
                    metrics["rollback_roundtrip_new_reads"] = {
                        "after_events": len(rt_after), "last_events": len(rt_last),
                        "text_filter_results": filter_results, "sse_frames": rt_sse_frames,
                        "sse_kinds": rt_sse_kinds, "mcp_replay_pages": len(rt_pages),
                        "secrets_absent": True,
                    }
                    print(f"ROUNDTRIP {tag} old_delete_unscrubbed_states={metrics['rollback_roundtrip_old_delete']['state_rows']} after={len(rt_after)} last={len(rt_last)} sse_frames={rt_sse_frames} mcp_pages={len(rt_pages)}", flush=True)

    report["backends"].append(metrics)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", required=True, type=pathlib.Path)
    ap.add_argument("--old-binary", type=pathlib.Path)
    ap.add_argument("--venv", required=True, type=pathlib.Path)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--scratch", required=True, type=pathlib.Path)
    ap.add_argument("--pg-native", type=pathlib.Path)
    ap.add_argument("--backend", choices=["sqlite", "postgres", "both"], default="sqlite")
    ap.add_argument("--report", type=pathlib.Path)
    a = ap.parse_args()
    os.umask(0o077)
    binary = a.binary.resolve()
    old_binary = a.old_binary.resolve() if a.old_binary else None
    scratch = a.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    report = {"binary": str(binary), "revision": a.revision, "old_binary": str(old_binary) if old_binary else None,
              "backends": []}
    backends = ["sqlite", "postgres"] if a.backend == "both" else [a.backend]
    for backend in backends:
        if backend == "postgres" and a.pg_native is None:
            raise SystemExit("--pg-native is required for postgres")
        run_backend(binary, old_binary, a.venv, a.revision, scratch, a.pg_native, backend, report)
    if a.report:
        a.report.write_text(json.dumps(report, indent=2) + "\n")
    print("PASS events state review " + " ".join(backends) + (" rollback=1" if old_binary else " rollback=skipped"), flush=True)


if __name__ == "__main__":
    main()
