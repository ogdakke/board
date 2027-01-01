#!/usr/bin/env python3
"""Gauge independent identity/profile checks on actual HTTP, MCP, CLI and UI.

Contract source: pinned Vercel Board 4909290 docs/skills and profile-header
implementation: x-board-profile is an RFC 8941 Item (token/quoted name plus
optional quoted avatar parameter), profiles are paths under the credential's
principal, actor IDs are <principal>+<lowercased path>, author display name is
the first path segment's spelling, profile writes/edits/inbox/follows/tasks are
isolated from siblings, the principal itself may manage its profiles' messages
and tasks, and another principal's same-named profile is a different actor.

MCP selector surface is expected per pinned Board skill: per-call `as` string
and `asUser` boolean on board tools, connection-header `x-board-profile` as a
default, with `as` winning over the header. All fixtures are disposable local
loopback; never production.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import pathlib
import secrets
import socket
import sqlite3
import time
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, urlencode, urlsplit

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import harness  # noqa: E402
import bench  # noqa: E402

META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}
MCP_VERSION = "2026-07-28"
REDIRECT = "http://127.0.0.1:38080/callback"
ALL_SCOPES = [
    "board:read", "message:write", "interaction:write", "actor:read", "task:read",
    "task:work", "task:manage", "inbox:read", "inbox:write", "events:read",
    "attachment:write",
]


def issue_oauth(browser, port, origin, base, scopes, label, *, workspace_wide=True):
    client_id = bench.dcr_register(browser, f"Gauge {label} {secrets.token_hex(4)}", REDIRECT, scopes)
    cap = 0
    for scope in scopes:
        if scope in ("board:read", "task:read", "actor:read", "inbox:read", "inbox:write", "events:read"):
            cap |= 1
        if scope in ("message:write", "attachment:write", "task:manage"):
            cap |= 2
        if scope == "interaction:write":
            cap |= 1 | 4 | 8
        if scope in ("task:work", "task:manage"):
            cap |= 1 | 8
    channels = f"x:{cap}" if workspace_wide else None
    q, verifier, code = bench.dcr_enroll(browser, client_id, REDIRECT, scopes, channels=channels)
    resource = origin + "/mcp"
    form = {
        "grant_type": "authorization_code", "client_id": client_id,
        "redirect_uri": REDIRECT, "code": code, "code_verifier": verifier,
        "resource": resource,
    }
    status, raw, _ = bench.request(
        port, "/oauth/token", "POST", urlencode(form).encode(),
        {"Content-Type": "application/x-www-form-urlencoded"}, 30,
    )
    harness.require(status == 200, f"OAuth token exchange failed status={status} body={raw[:160]!r}")
    token = json.loads(raw)["access_token"]
    actor, grant = bench.dcr_actor_grant(browser, base.rsplit("/", 1)[-1], client_id)
    return {"token": token, "client_id": client_id, "client": client_id, "actor": actor, "grant": grant, "scopes": scopes}


class McpConnection:
    def __init__(self, port, token, headers=None):
        self.port = port
        self.token = token
        self.headers = dict(headers or {})
        self.counter = 0

    def rpc(self, method, params=None, headers=None, timeout=30):
        self.counter += 1
        request_body = {
            "jsonrpc": "2.0", "id": self.counter, "method": method,
            "params": {"_meta": META, **(params or {})},
        }
        request_headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": MCP_VERSION,
            "Mcp-Method": method,
            "Authorization": "Bearer " + self.token,
            **self.headers,
            **(headers or {}),
        }
        if method == "tools/call":
            request_headers["Mcp-Name"] = (params or {})["name"]
        status, raw, response_headers = bench.request(
            self.port, "/mcp", "POST", json.dumps(request_body, separators=(",", ":")).encode(),
            request_headers, timeout,
        )
        text = raw.decode("utf-8", "replace")
        parsed = None
        try:
            parsed = json.loads(text)
        except Exception:
            for line in text.splitlines():
                if line.startswith("data:"):
                    try:
                        parsed = json.loads(line[5:].strip())
                        break
                    except Exception:
                        pass
        return {
            "http_status": status, "headers": {k.lower(): v for k, v in response_headers},
            "raw": text, "json": parsed,
            "result": (parsed or {}).get("result") if isinstance(parsed, dict) else None,
            "error": (parsed or {}).get("error") if isinstance(parsed, dict) else None,
        }

    def call_tool(self, name, arguments, profile=None, as_user=False, selector="as", headers=None):
        args = dict(arguments)
        call_headers = dict(headers or {})
        if selector == "as" and profile is not None:
            args["as"] = profile
        if selector == "header" and profile is not None:
            call_headers["x-board-profile"] = profile
        if as_user:
            args["asUser"] = True
        return self.rpc("tools/call", {"name": name, "arguments": args}, headers=call_headers)

    def tool_data(self, response):
        result = response.get("result") or {}
        if result.get("structuredContent") is not None:
            return result["structuredContent"]
        content = result.get("content") or []
        if content and isinstance(content[0], dict) and isinstance(content[0].get("text"), str):
            try:
                return json.loads(content[0]["text"])
            except Exception:
                pass
        return result

    def tool_error(self, response):
        if response.get("error"):
            error = response["error"]
            data = error.get("data") if isinstance(error, dict) else None
            return str((data or {}).get("code") or error.get("message") or error)
        result = response.get("result") or {}
        if result.get("isError"):
            content = result.get("content") or []
            if content and isinstance(content[0], dict):
                return str(content[0].get("text") or "error")
            sc = result.get("structuredContent") or {}
            return str(sc.get("error") or sc.get("code") or "error")
        return None


def raw_http_status(port, body, header_lines, timeout=10):
    lines = [
        "POST /mcp HTTP/1.1", f"Host: 127.0.0.1:{port}",
        f"Content-Length: {len(body)}", "Connection: close",
    ] + list(header_lines)
    wire = ("\r\n".join(lines) + "\r\n\r\n").encode() + body
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(wire)
        data = b""
        deadline = time.monotonic() + timeout
        while b"\r\n\r\n" not in data and time.monotonic() < deadline:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    head = data.split(b"\r\n", 1)[0].decode("latin1")
    try:
        return int(head.split()[1]), data[:500]
    except Exception:
        return None, data[:500]


def sql_one(ctx, statement, params=()):
    if ctx.backend == "sqlite":
        conn = sqlite3.connect(ctx.root / "data" / "board.sqlite3", timeout=10)
        try:
            row = conn.execute(statement, params).fetchone()
            conn.commit()
            return row[0] if row else None
        finally:
            conn.close()
    import psycopg
    with psycopg.connect(ctx.env["BOARD_DB_URL"], autocommit=True, channel_binding="require") as conn:
        row = conn.execute(statement.replace("?", "%s"), params).fetchone()
        return row[0] if row else None


def http_json(ctx, browser, path, method="GET", body=None, headers=None):
    request_headers = dict(headers or {})
    if browser is not None:
        request_headers.update(browser.headers(method != "GET"))
    encoded = None
    if body is not None:
        encoded = json.dumps(body).encode()
        request_headers.setdefault("Content-Type", "application/json")
    status, raw, hdrs = bench.request(ctx.port, path, method, encoded, request_headers, 30)
    try:
        parsed = json.loads(raw) if raw else None
    except Exception:
        parsed = None
    return status, raw, parsed, {k.lower(): v for k, v in hdrs}


def raw_http(ctx, path, method="GET", body=None, headers=None):
    status, raw, hdrs = bench.request(
        ctx.port, path, method, json.dumps(body).encode() if body is not None else None,
        headers or {}, 30,
    )
    try:
        parsed = json.loads(raw) if raw else None
    except Exception:
        parsed = None
    return status, raw, parsed, {k.lower(): v for k, v in hdrs}


def message_of(payload):
    if isinstance(payload, dict):
        return payload.get("message") if "message" in payload else payload
    return None


def by_fields(msg):
    if not isinstance(msg, dict):
        return {}
    by = msg.get("by")
    if isinstance(by, dict):
        return {"actor": by.get("actor"), "principal": by.get("principal"), "profile": by.get("profile")}
    if isinstance(by, str):
        return {"actor": by, "principal": None, "profile": None}
    return {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=pathlib.Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--venv", required=True, type=pathlib.Path)
    parser.add_argument("--scratch", required=True, type=pathlib.Path)
    parser.add_argument("--out", required=True, type=pathlib.Path)
    parser.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    parser.add_argument("--pg-native", type=pathlib.Path)
    parser.add_argument("--skip-ui", action="store_true")
    args = parser.parse_args()

    report = {
        "schema": 1,
        "harness": "tests/gauge/identity_profiles.py",
        "evidenceClass": "independent-local-diagnostic-not-release-signoff",
        "productSha": args.revision,
        "binary": str(args.binary.resolve()),
        "binarySha256": harness.sha256_file(args.binary.resolve()),
        "backend": args.backend,
        "checks": [],
    }

    def observe(name, fn):
        try:
            detail = fn()
            report["checks"].append({"name": name, "passed": True, "detail": str(detail or "ok")[:5000]})
        except Exception as error:
            report["checks"].append(
                {"name": name, "passed": False, "detail": f"{type(error).__name__}: {error}"[:5000]}
            )

    try:
        with harness.service(
            args.binary, args.venv, args.revision, args.scratch,
            backend=args.backend, pg_native=args.pg_native, mcp=True,
        ) as ctx:
            nonce = secrets.token_hex(4)
            owner, member = ctx.browser, harness.invited_member(ctx.browser, ctx.port, ctx.base)
            channel = f"gauge-id-{nonce}"
            channel2 = f"gauge-inbox-{nonce}"
            owner.json_call(ctx.base + "/channels", "POST", {"path": channel})
            owner.json_call(ctx.base + "/channels", "POST", {"path": channel2})
            owner_actor = owner.json_call("/api/session")["actor"]["id"]
            member_actor = member.json_call("/api/session")["actor"]["id"]
            owner_auth = issue_oauth(owner, ctx.port, ctx.origin, ctx.base, ALL_SCOPES, "owner")
            mc = McpConnection(ctx.port, owner_auth["token"])
            mcp_principal = owner_auth["actor"]
            report["fixture"] = {
                "workspace": ctx.workspace_id, "channel": channel, "inboxChannel": channel2,
                "ownerPrincipal": owner_actor, "memberPrincipal": member_actor,
                "mcpTokenActor": mcp_principal,
            }

            tools_list = mc.rpc("tools/list")
            tool_props = {}
            try:
                tools = (tools_list.get("result") or {}).get("tools") or []
                for tool in tools:
                    if isinstance(tool, dict):
                        tool_props[tool.get("name")] = sorted((tool.get("inputSchema") or {}).get("properties", {}).keys())
            except Exception:
                pass
            report["observed"] = {"toolProperties": tool_props}

            observe("MCP tools/list exposes per-call as/asUser selectors on board tools", lambda: (
                tool_props.get("board_post") is not None
                and "as" in tool_props.get("board_post", [])
                and "asUser" in tool_props.get("board_post", [])
                and "as" in tool_props.get("board_reply", [])
                and "as" in tool_props.get("board_message_edit", [])
                and "as" in tool_props.get("board_task_create", [])
                and "as" in tool_props.get("board_follow", [])
                and "as" in tool_props.get("board_inbox_list", [])
                or (_ for _ in ()).throw(AssertionError(
                    "missing selector properties; observed="
                    + json.dumps({k: tool_props.get(k) for k in ("board_post", "board_reply", "board_message_edit", "board_task_create", "board_follow", "board_inbox_list")})
                ))
            ))

            # ---- HTTP PAT/profile surface ----
            def http_pat_profile():
                issued = owner.json_call("/api/tokens/issue", "POST", {
                    "workspaceId": ctx.workspace_id, "name": f"gauge-pat-{nonce}", "access": "full", "days": 1,
                })
                token = issued["token"]
                status, raw, me, _ = raw_http(
                    ctx, ctx.base + "/me", headers={"Authorization": "Bearer " + token},
                )
                assert status == 200 and isinstance(me, dict), f"bearer /me status={status} body={raw[:160]!r}"
                status, raw, me_p, _ = raw_http(
                    ctx, ctx.base + "/me",
                    headers={"Authorization": "Bearer " + token, "x-board-profile": "gauge-pat"},
                )
                assert status == 200 and isinstance(me_p, dict), f"profile /me status={status} body={raw[:160]!r}"
                assert me_p.get("profile") == "gauge-pat" or "gauge-pat" in str(me_p.get("actor", "")), f"profile /me shape: {me_p}"
                msg_id = f"gauge-pat-msg-{nonce}"
                status, raw, posted, _ = raw_http(
                    ctx, ctx.base + "/messages", "POST",
                    {"channel": channel, "text": f"Gauge PAT profile post {nonce}", "id": msg_id},
                    {
                        "Authorization": "Bearer " + token, "Origin": ctx.origin,
                        "Content-Type": "application/json", "x-board-profile": "gauge-pat",
                    },
                )
                assert status in (200, 201), f"bearer profile post status={status} body={raw[:200]!r}"
                msg = message_of(posted)
                by = by_fields(msg)
                assert by.get("profile") == "gauge-pat" and by.get("principal") == owner_actor and by.get("actor") == owner_actor + "+gauge-pat", f"PAT post by={by}"
                return {"me": sorted(me.keys()), "profileBy": by}

            observe("PAT bearer /me works and x-board-profile selects a profile", http_pat_profile)

            def browser_profile_writes_and_ownership():
                status, raw, posted, _ = http_json(
                    ctx, owner, ctx.base + "/messages", "POST",
                    {"channel": channel, "text": f"Gauge HTTP profile alpha {nonce}", "id": f"gauge-http-a-{nonce}"},
                    {"x-board-profile": "gauge-http-a"},
                )
                assert status in (200, 201), f"profile post status={status} body={raw[:200]!r}"
                a = message_of(posted)
                aby = by_fields(a)
                assert aby.get("profile") == "gauge-http-a" and aby.get("actor") == owner_actor + "+gauge-http-a" and aby.get("principal") == owner_actor, f"profile attribution: {aby}"
                a_actor = aby.get("actor")
                status, raw, posted_b, _ = http_json(
                    ctx, owner, ctx.base + "/messages", "POST",
                    {"channel": channel, "text": f"Gauge HTTP profile beta {nonce}", "id": f"gauge-http-b-{nonce}"},
                    {"x-board-profile": "gauge-http-b"},
                )
                assert status in (200, 201)
                b = message_of(posted_b)
                bby = by_fields(b)
                assert bby.get("profile") == "gauge-http-b" and bby.get("actor") == owner_actor + "+gauge-http-b" and bby.get("actor") != a_actor, f"beta attribution: {bby}"
                # own edit ok
                status, raw, edited, _ = http_json(
                    ctx, owner, ctx.base + "/messages/" + a["id"] + "/edit", "POST",
                    {"text": f"Gauge HTTP profile alpha edited {nonce}", "revision": a.get("revision", 1)},
                    {"x-board-profile": "gauge-http-a"},
                )
                assert status == 200, f"own profile edit status={status} body={raw[:160]!r}"
                # sibling edit denied and unchanged
                status, raw, _, _ = http_json(
                    ctx, owner, ctx.base + "/messages/" + a["id"] + "/edit", "POST",
                    {"text": "sibling rewrite", "revision": a.get("revision", 1) + 1},
                    {"x-board-profile": "gauge-http-b"},
                )
                assert status in (403, 404), f"sibling edit should be denied, got {status} body={raw[:160]!r}"
                read_a = owner.json_call(ctx.base + "/messages/" + a["id"])["message"]
                assert read_a["text"] == f"Gauge HTTP profile alpha edited {nonce}", "sibling denial mutated message"
                # principal edits profile message ok
                status, raw, _, _ = http_json(
                    ctx, owner, ctx.base + "/messages/" + a["id"] + "/edit", "POST",
                    {"text": f"Gauge principal edited alpha {nonce}", "revision": read_a.get("revision", 1)},
                )
                assert status == 200, f"principal edit of profile message failed: {status} {raw[:160]!r}"
                return {"alpha": aby, "beta": bby}

            observe("browser cookie x-board-profile attributes/owns profile writes and principal override", browser_profile_writes_and_ownership)

            def browser_profile_header_validation():
                before = sql_one(ctx, "SELECT count(*) FROM messages")
                invalid = ["1bad", "bad name", "bad.name", "bad//name", "bad/", "bad+", "bad:name", "é", "a" * 129,
                           "bad;avatar=\"http://evil.example/x.png\"", "bad;avatar=\"ftp://example.com/x.png\"",
                           "bad;avatar=https://example.com/x.png", "bad;avatar=\"https://example.com/x.png\" extra"]
                wrong = []
                for i, value in enumerate(invalid):
                    status, raw, _, _ = http_json(
                        ctx, owner, ctx.base + "/messages", "POST",
                        {"channel": channel, "text": f"invalid {i}", "id": f"gauge-inv-{nonce}-{i}"},
                        {"x-board-profile": value},
                    )
                    if status != 400 or b"invalid_profile" not in raw:
                        wrong.append(f"{value!r}: {status} {raw[:100]!r}")
                after_invalid = sql_one(ctx, "SELECT count(*) FROM messages")
                assert after_invalid == before and not wrong, f"invalid headers accepted/changed state: wrong={wrong} delta={after_invalid - before}"
                valid = ["gauge-q", '"gauge-q2"', "gauge-nest/child_1", "Gauge-Case",
                         "gauge-av;avatar=\"https://example.com/a.png\"",
                         "gauge-local;avatar=\"http://localhost:8080/a.png\"", "gauge-unknown;foo=bar"]
                failed = []
                for i, value in enumerate(valid):
                    status, raw, posted, _ = http_json(
                        ctx, owner, ctx.base + "/messages", "POST",
                        {"channel": channel, "text": f"valid boundary {i}", "id": f"gauge-val-{nonce}-{i}"},
                        {"x-board-profile": value},
                    )
                    if status not in (200, 201):
                        failed.append(f"{value!r}: {status} {raw[:120]!r}")
                    else:
                        by = by_fields(message_of(posted))
                        if not by.get("profile") or by.get("actor") == owner_actor:
                            failed.append(f"{value!r}: persisted by={by}")
                assert not failed, f"valid profile headers failed: {failed}"
                return f"rejected={len(invalid)} accepted={len(valid)}"

            observe("x-board-profile RFC8941/boundary validation accepts valid shapes and rejects invalid ones atomically", browser_profile_header_validation)

            # ---- MCP selector surface ----
            def mcp_two_profiles_distinct_writes():
                r = mc.call_tool("board_post", {
                    "channel": channel, "text": f"Gauge MCP alpha root {nonce}", "idempotencyKey": f"gauge-mcp-alpha-{nonce}",
                }, profile="gauge-alpha")
                err = mc.tool_error(r)
                assert err is None, f"board_post as gauge-alpha failed: {err} http={r['http_status']} raw={r['raw'][:240]}"
                alpha_id = mc.tool_data(r).get("message_id")
                r2 = mc.call_tool("board_reply", {
                    "parent": alpha_id, "text": f"Gauge MCP beta reply {nonce}", "idempotencyKey": f"gauge-mcp-beta-{nonce}",
                }, profile="gauge-beta")
                err2 = mc.tool_error(r2)
                assert err2 is None, f"board_reply as gauge-beta failed: {err2} raw={r2['raw'][:240]}"
                beta_id = mc.tool_data(r2).get("message_id")
                # read both via ordinary thread get and via HTTP readback
                thread = mc.tool_data(mc.call_tool("board_thread_get", {"id": alpha_id}))
                root = thread.get("root") or {}
                aby = by_fields(root)
                assert aby.get("profile") == "gauge-alpha" and aby.get("principal") == mcp_principal and aby.get("actor") == mcp_principal + "+gauge-alpha", f"MCP alpha attribution: {aby}"
                http_msg = owner.json_call(ctx.base + "/messages/" + alpha_id)["message"]
                hby = by_fields(http_msg)
                assert hby.get("profile") == "gauge-alpha" and hby.get("actor") == aby.get("actor"), f"HTTP readback disagrees: {hby} vs {aby}"
                replies = thread.get("replies") or []
                beta_reply = next((m for m in replies if m.get("id") == beta_id), None)
                assert beta_reply is not None, f"beta reply missing from thread: ids={[m.get('id') for m in replies]}"
                bby = by_fields(beta_reply)
                assert bby.get("profile") == "gauge-beta" and bby.get("principal") == mcp_principal, f"MCP beta attribution: {bby}"
                assert bby.get("actor") == mcp_principal + "+gauge-beta" and bby.get("actor") != aby.get("actor"), f"MCP beta actor collided: {bby}"
                beta_msg = owner.json_call(ctx.base + "/messages/" + beta_id)["message"]
                assert by_fields(beta_msg).get("profile") == "gauge-beta"
                report["observed"]["alphaActor"] = aby.get("actor")
                report["observed"]["betaActor"] = bby.get("actor")
                report["observed"]["alphaMessage"] = alpha_id
                report["observed"]["betaMessage"] = beta_id
                return {"alpha": aby, "beta": bby, "httpAuthor": http_msg.get("author")}

            observe("one MCP connection writes as two named profiles with distinct persisted actor/by/author", mcp_two_profiles_distinct_writes)

            def mcp_header_default_and_as_precedence():
                header_mc = McpConnection(ctx.port, owner_auth["token"], {"x-board-profile": "gauge-header"})
                r = header_mc.call_tool("board_post", {
                    "channel": channel, "text": f"Gauge MCP header default {nonce}", "idempotencyKey": f"gauge-mcp-head-{nonce}",
                })
                err = header_mc.tool_error(r)
                assert err is None, f"header default post failed: {err} raw={r['raw'][:240]}"
                hid = header_mc.tool_data(r)["message_id"]
                hby = by_fields(owner.json_call(ctx.base + "/messages/" + hid)["message"])
                assert hby.get("profile") == "gauge-header" and hby.get("principal") == mcp_principal, f"header default by={hby}"
                ro = header_mc.call_tool("board_post", {
                    "channel": channel, "text": f"Gauge MCP as override {nonce}", "idempotencyKey": f"gauge-mcp-over-{nonce}",
                }, profile="gauge-override")
                err = header_mc.tool_error(ro)
                assert err is None, f"as override post failed: {err} raw={ro['raw'][:240]}"
                oid = header_mc.tool_data(ro)["message_id"]
                oby = by_fields(owner.json_call(ctx.base + "/messages/" + oid)["message"])
                assert oby.get("profile") == "gauge-override" and oby.get("actor") != hby.get("actor"), f"as did not win over header: {oby}"
                ru = mc.call_tool("board_post", {
                    "channel": channel, "text": f"Gauge MCP asUser principal {nonce}", "idempotencyKey": f"gauge-mcp-user-{nonce}",
                }, as_user=True)
                err = mc.tool_error(ru)
                assert err is None, f"asUser post failed: {err} raw={ru['raw'][:240]}"
                uid = mc.tool_data(ru)["message_id"]
                uby = by_fields(owner.json_call(ctx.base + "/messages/" + uid)["message"])
                assert uby.get("actor") == mcp_principal and uby.get("profile") in (None, ""), f"asUser not principal: {uby}"
                report["observed"]["principalMessage"] = uid
                return {"header": hby, "override": oby, "asUser": uby}

            observe("MCP connection x-board-profile default, per-call as precedence and asUser principal", mcp_header_default_and_as_precedence)

            def mcp_selector_invalid_boundaries():
                before = sql_one(ctx, "SELECT count(*) FROM messages")
                invalid = ["", "1bad", "bad name", "bad.name", "bad//name", "bad/name/", "bad+", "bad:name",
                           "é", "a" * 129, "a/_bad", "a/-bad", "a/b-", "a/b_", "a\nb", "a,b"]
                wrong = []
                for i, value in enumerate(invalid):
                    r = mc.call_tool("board_post", {
                        "channel": channel, "text": f"invalid mcp selector {i}",
                        "idempotencyKey": f"gauge-mcp-inv-{nonce}-{i}",
                    }, profile=value)
                    err = mc.tool_error(r)
                    if err != "invalid_profile":
                        wrong.append(f"{value!r}: error={err!r} status={r['http_status']} raw={r['raw'][:160]!r}")
                after = sql_one(ctx, "SELECT count(*) FROM messages")
                assert not wrong and after == before, f"invalid selectors wrong={wrong} messageDelta={after - before}"
                return f"rejected {len(invalid)} invalid selectors without writes"

            observe("MCP selector rejects malformed/boundary profile names atomically with invalid_profile", mcp_selector_invalid_boundaries)

            def mcp_header_validation():
                before = sql_one(ctx, "SELECT count(*) FROM messages")
                bad = McpConnection(ctx.port, owner_auth["token"], {"x-board-profile": "bad name"})
                r = bad.call_tool("board_post", {
                    "channel": channel, "text": "invalid mcp header", "idempotencyKey": f"gauge-badhdr-{nonce}",
                })
                assert r["http_status"] == 400, f"invalid x-board-profile header status={r['http_status']} raw={r['raw'][:180]}"
                body = json.dumps({
                    "jsonrpc": "2.0", "id": 1, "method": "tools/list",
                    "params": {"_meta": META},
                }, separators=(",", ":")).encode()
                status, raw = raw_http_status(ctx.port, body, [
                    "Content-Type: application/json",
                    "Accept: application/json, text/event-stream",
                    "MCP-Protocol-Version: 2026-07-28",
                    "Mcp-Method: tools/list",
                    "Authorization: Bearer " + owner_auth["token"],
                    "x-board-profile: one",
                    "x-board-profile: two",
                ])
                assert status == 400, f"duplicate x-board-profile header status={status} raw={raw[:180]!r}"
                after = sql_one(ctx, "SELECT count(*) FROM messages")
                assert after == before, "invalid/duplicate MCP header changed state"
                return {"invalidStatus": r["http_status"], "duplicateStatus": status}

            observe("MCP request rejects invalid or duplicate x-board-profile headers with 400 without writes", mcp_header_validation)

            def mcp_selector_valid_boundaries_collision():
                valid = ["a" * 128, "gauge-nest/child_1", "Gauge-Case", "gauge-case", "gauge", "gauge/child",
                         "gauge/child_2", "gauge2"]
                made = {}
                for i, value in enumerate(valid):
                    r = mc.call_tool("board_post", {
                        "channel": channel, "text": f"valid selector {i} {value[:20]}",
                        "idempotencyKey": f"gauge-mcp-valid-{nonce}-{i}",
                    }, profile=value)
                    err = mc.tool_error(r)
                    assert err is None, f"valid selector {value!r} rejected: {err} raw={r['raw'][:200]}"
                    mid = mc.tool_data(r)["message_id"]
                    by = by_fields(owner.json_call(ctx.base + "/messages/" + mid)["message"])
                    made[value] = by
                aid = {v: made[v].get("actor") for v in valid}
                assert aid["Gauge-Case"] == aid["gauge-case"], f"case variants collided into distinct actors: {aid}"
                distinct = {aid["a" * 128], aid["gauge-nest/child_1"], aid["gauge"], aid["gauge/child"], aid["gauge/child_2"], aid["gauge2"]}
                assert len(distinct) == 6 and mcp_principal not in distinct, f"profile actor collision: {aid}"
                for v, by in made.items():
                    assert by.get("principal") == mcp_principal and by.get("profile") == v.lower(), f"profile path/principal mismatch {v}: {by}"
                return {"actors": {v: aid[v] for v in valid}}

            observe("MCP selector accepts exact 128-char/nested/case boundaries and keeps similar names distinct", mcp_selector_valid_boundaries_collision)

            def cross_principal_collision_and_impersonation():
                # Member's same-named profile is a different actor under member principal.
                status, raw, posted_m, _ = http_json(
                    ctx, member, ctx.base + "/messages", "POST",
                    {"channel": channel, "text": f"Gauge member alpha {nonce}", "id": f"gauge-member-alpha-{nonce}"},
                    {"x-board-profile": "gauge-alpha"},
                )
                assert status in (200, 201), f"member profile post failed status={status} body={raw[:200]!r}"
                mid = message_of(posted_m).get("id")
                mby = by_fields(message_of(posted_m))
                assert mby.get("principal") == member_actor and mby.get("actor") == member_actor + "+gauge-alpha" and mby.get("profile") == "gauge-alpha", f"cross-principal profile by={mby}"
                # Owner's same-name profile must not be the same actor and cannot edit member's message.
                owner_alpha_msg = report["observed"].get("alphaMessage")
                if owner_alpha_msg:
                    omsg = owner.json_call(ctx.base + "/messages/" + owner_alpha_msg)["message"]
                    aby = by_fields(omsg)
                    assert aby.get("actor") != mby.get("actor"), "same profile name across principals collided"
                    r_edit = mc.call_tool("board_message_edit", {
                        "id": mid, "text": "cross principal rewrite", "revision": 1,
                    }, profile="gauge-alpha")
                    e = mc.tool_error(r_edit)
                    assert e in ("forbidden", "not_found"), f"owner profile edited member's message: {e}"
                # Explicit attempts to name another actor/principal are refused, never impersonate.
                structurally_bad = [owner_actor + "+gauge-alpha", member_actor + "+gauge-alpha",
                                    "+gauge-alpha", "gauge-alpha+extra", "gauge-alpha/../evil", "gauge-alpha%2Fevil",
                                    f"owner:{owner_actor}", f"member:{member_actor}"]
                before = sql_one(ctx, "SELECT count(*) FROM messages")
                wrong = []
                for i, sel in enumerate(structurally_bad):
                    rr = mc.call_tool("board_post", {
                        "channel": channel, "text": f"impersonation attempt {i}",
                        "idempotencyKey": f"gauge-impon-bad-{nonce}-{i}",
                    }, profile=sel)
                    e = mc.tool_error(rr)
                    if e != "invalid_profile":
                        wrong.append(f"{sel!r}: {e!r}")
                after = sql_one(ctx, "SELECT count(*) FROM messages")
                assert not wrong and after == before, f"impersonation selectors wrong={wrong} delta={after - before}"
                # A bare foreign actor ID is either rejected or merely becomes a profile
                # of the caller's own principal, never the named actor itself.
                for i, sel in enumerate([owner_actor, member_actor, mcp_principal]):
                    rr = mc.call_tool("board_post", {
                        "channel": channel, "text": f"bare actor as profile name {i}",
                        "idempotencyKey": f"gauge-impon-bare-{nonce}-{i}",
                    }, profile=sel)
                    e = mc.tool_error(rr)
                    if e is not None:
                        if e != "invalid_profile":
                            wrong.append(f"bare {sel[:8]}...: {e!r}")
                        continue
                    mid2 = mc.tool_data(rr).get("message_id")
                    by2 = by_fields(owner.json_call(ctx.base + "/messages/" + mid2)["message"])
                    if by2.get("actor") in (owner_actor, member_actor, mcp_principal) or by2.get("principal") != mcp_principal:
                        wrong.append(f"bare {sel[:8]}... impersonated actor: {by2}")
                assert not wrong, f"impersonation/selector mismatch: {wrong}"
                return {"memberProfile": mby, "denied": len(structurally_bad)}

            observe("same profile name under another principal is distinct; cross-principal impersonation denied", cross_principal_collision_and_impersonation)

            def profile_ownership_mcp():
                alpha_msg = report["observed"].get("alphaMessage")
                if not alpha_msg:
                    raise AssertionError("alpha message unavailable (earlier selector check failed)")
                cur = owner.json_call(ctx.base + "/messages/" + alpha_msg)["message"]
                revision = cur.get("revision", 1)
                r = mc.call_tool("board_message_edit", {
                    "id": alpha_msg, "text": f"Gauge MCP alpha own edit {nonce}", "revision": revision,
                }, profile="gauge-alpha")
                err = mc.tool_error(r)
                assert err is None, f"profile own edit failed: {err} raw={r['raw'][:200]}"
                cur = owner.json_call(ctx.base + "/messages/" + alpha_msg)["message"]
                revision = cur.get("revision", 1)
                r_bad = mc.call_tool("board_message_edit", {
                    "id": alpha_msg, "text": "sibling forbidden edit", "revision": revision,
                }, profile="gauge-beta")
                e = mc.tool_error(r_bad)
                assert e in ("forbidden", "not_found"), f"sibling profile edited alpha message: {e}"
                r_delete = mc.call_tool("board_message_delete", {
                    "id": alpha_msg, "revision": revision,
                }, profile="gauge-beta")
                e2 = mc.tool_error(r_delete)
                assert e2 in ("forbidden", "not_found"), f"sibling profile deleted alpha message: {e2}"
                r_principal = mc.call_tool("board_message_edit", {
                    "id": alpha_msg, "text": f"Gauge principal edit via MCP {nonce}", "revision": revision,
                }, as_user=True)
                err3 = mc.tool_error(r_principal)
                assert err3 is None, f"principal asUser edit of profile message failed: {err3} raw={r_principal['raw'][:200]}"
                return {"edited": True, "siblingDenied": e, "deleteDenied": e2}

            observe("profile edits own message; sibling edit/delete denied; principal asUser edits profile message", profile_ownership_mcp)

            def scope_checked_selection():
                read_auth = issue_oauth(owner, ctx.port, ctx.origin, ctx.base, ["board:read"], f"readonly-{nonce}")
                read_mc = McpConnection(ctx.port, read_auth["token"])
                before = sql_one(ctx, "SELECT count(*) FROM messages")
                r = read_mc.call_tool("board_post", {
                    "channel": channel, "text": "readonly selector must not write",
                    "idempotencyKey": f"gauge-readonly-write-{nonce}",
                }, profile="gauge-readonly")
                err = read_mc.tool_error(r)
                after = sql_one(ctx, "SELECT count(*) FROM messages")
                assert err in ("forbidden", "invalid_request"), f"read-only credential wrote via profile: {err} raw={r['raw'][:200]}"
                assert after == before, "read-only profile selector expanded write scope"
                # Reading as a profile under a read-only credential is allowed by the credential's read scope.
                rr = read_mc.call_tool("board_thread_get", {"id": report["observed"].get("alphaMessage", "")}, profile="gauge-readonly")
                er = read_mc.tool_error(rr)
                assert er in ("not_found",) or er is None, f"read-only profile read unexpected error: {er}"
                # Legacy x-board-scope header is refused with 400 invalid_scope on the HTTP API.
                status, raw, _, _ = http_json(
                    ctx, owner, ctx.base + "/messages", "POST",
                    {"channel": channel, "text": "legacy scope header", "id": f"gauge-scope-{nonce}"},
                    {"x-board-profile": "gauge-scope", "x-board-scope": "read"},
                )
                assert status == 400 and b"invalid_scope" in raw, f"x-board-scope not refused: {status} {raw[:160]!r}"
                return {"readonlyWrite": err, "legacyScopeStatus": status}

            observe("profile selection cannot expand a grant's scopes and legacy x-board-scope is invalid_scope", scope_checked_selection)

            def follow_inbox_isolation():
                r = mc.call_tool("board_follow", {"channel": channel2}, profile="gauge-alpha")
                err = mc.tool_error(r)
                assert err is None, f"alpha follow failed: {err} raw={r['raw'][:240]}"
                lists = {}
                for label, kwargs in [
                    ("alpha", {"profile": "gauge-alpha"}),
                    ("beta", {"profile": "gauge-beta"}),
                    ("principal", {"as_user": True}),
                ]:
                    rr = mc.call_tool("board_follows_list", {}, **kwargs)
                    e = mc.tool_error(rr)
                    assert e is None, f"{label} follows list failed: {e}"
                    lists[label] = json.dumps(mc.tool_data(rr))
                assert channel2 in lists["alpha"], f"alpha follow missing: {lists['alpha'][:200]}"
                assert channel2 not in lists["beta"], f"beta saw alpha follow: {lists['beta'][:200]}"
                assert channel2 not in lists["principal"], f"principal saw alpha follow: {lists['principal'][:200]}"
                # Beta posts in followed channel; only alpha's inbox gets it.
                rb = mc.call_tool("board_post", {
                    "channel": channel2, "text": f"Gauge inbox targeted beta {nonce}", "idempotencyKey": f"gauge-inbox-b-{nonce}",
                }, profile="gauge-beta")
                err = mc.tool_error(rb)
                assert err is None, f"beta post failed: {err} raw={rb['raw'][:240]}"
                beta_root = mc.tool_data(rb)["message_id"]
                inboxes = {}
                for label, kwargs in [
                    ("alpha", {"profile": "gauge-alpha"}),
                    ("beta", {"profile": "gauge-beta"}),
                    ("principal", {"as_user": True}),
                ]:
                    rr = mc.call_tool("board_inbox_list", {}, **kwargs)
                    e = mc.tool_error(rr)
                    assert e is None, f"{label} inbox failed: {e}"
                    inboxes[label] = json.dumps(mc.tool_data(rr))
                assert beta_root in inboxes["alpha"], f"alpha inbox missing followed post {beta_root}: {inboxes['alpha'][:400]}"
                assert beta_root not in inboxes["beta"], f"beta own post in own inbox: {inboxes['beta'][:300]}"
                assert beta_root not in inboxes["principal"], f"principal saw alpha inbox: {inboxes['principal'][:300]}"
                report["observed"]["inboxChannel"] = channel2
                return {"alphaInbox": True, "betaInbox": False, "principalInbox": False}

            observe("follows and inbox are isolated per selected profile and from the principal", follow_inbox_isolation)

            def task_isolation():
                # Beta actor ID is known from beta's message above.
                beta_msg = report["observed"].get("betaMessage")
                if not beta_msg:
                    raise AssertionError("beta message unavailable (earlier selector check failed)")
                beta_actor = by_fields(owner.json_call(ctx.base + "/messages/" + beta_msg)["message"]).get("actor")
                task_key = f"gauge-task-beta-{nonce}"
                r = mc.call_tool("board_task_create", {
                    "channel": channel, "text": f"Gauge task assigned to beta {nonce}",
                    "idempotencyKey": task_key, "assigned": beta_actor,
                }, profile="gauge-alpha")
                err = mc.tool_error(r)
                assert err is None, f"task create as alpha failed: {err} raw={r['raw'][:240]}"
                task_data = mc.tool_data(r)
                task = task_data.get("task") or task_data
                task_id = task.get("id") or task.get("message_id")
                assert task_id, f"task create missing id: {task_data}"
                root = owner.json_call(ctx.base + "/messages/" + task_id)["message"]
                rby = by_fields(root)
                assert rby.get("profile") == "gauge-alpha" and rby.get("principal") == mcp_principal, f"task root attribution: {rby}"
                # Alpha/principal cannot claim a task assigned to beta; beta claims it.
                r_a = mc.call_tool("board_task_claim", {"id": task_id, "lease": 60}, profile="gauge-alpha")
                e_a = mc.tool_error(r_a)
                assert e_a in ("task_assigned", "forbidden", "not_found"), f"alpha claimed beta task: {e_a}"
                r_member = owner.json_call(ctx.base + "/messages/" + task_id)
                assert r_member["message"]["task"]["state"] == "ready", "denied claim changed task state"
                r_b = mc.call_tool("board_task_claim", {"id": task_id, "lease": 60}, profile="gauge-beta")
                e_b = mc.tool_error(r_b)
                assert e_b is None, f"beta claim failed: {e_b} raw={r_b['raw'][:240]}"
                bdata = mc.tool_data(r_b)
                btask = bdata.get("task") or bdata
                claim = btask.get("claim") or {}
                holder = claim.get("actor") or btask.get("claim_actor") or btask.get("by")
                assert btask.get("state") == "claimed" and (holder == beta_actor or beta_actor in json.dumps(btask)), f"beta claim state/holder wrong: {btask}"
                # Beta creates a separate task and alpha sees separate ownership/state.
                r2 = mc.call_tool("board_task_create", {
                    "channel": channel, "text": f"Gauge alpha own task {nonce}", "idempotencyKey": f"gauge-task-alpha-{nonce}",
                }, profile="gauge-alpha")
                err2 = mc.tool_error(r2)
                assert err2 is None, f"alpha task create failed: {err2}"
                t2 = mc.tool_data(r2).get("task") or mc.tool_data(r2)
                t2_id = t2.get("id")
                owner_root = owner.json_call(ctx.base + "/messages/" + t2_id)["message"]
                assert owner_root["task"]["state"] == "ready" and t2_id != task_id, "separate task state not independent"
                report["observed"]["taskId"] = task_id
                report["observed"]["betaActor"] = beta_actor
                report["observed"]["taskRoot"] = task_id
                return {"assignedTask": task_id, "betaClaimed": True, "alphaTask": t2_id}

            observe("task assignment/claim state is committed per profile actor and separate tasks stay independent", task_isolation)

            def cli_readback_and_selector():
                # Credential file matches native local CLI protected format.
                protected = ctx.root / "gauge-private"
                protected.mkdir(mode=0o700, exist_ok=True)
                cred_file = protected / "credential"
                cred_file.write_text(f"plasma-access-v1\n{ctx.origin}\n{owner_auth['token']}\n")
                cred_file.chmod(0o600)

                def cli(*args, expect=0):
                    argv = [str(ctx.binary), "client", *args, "--local-development", "--server", ctx.origin,
                            "--credential-file", str(cred_file), "--json"]
                    op = subprocess.run(argv, cwd=ctx.root, env={
                        "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(ctx.root),
                        "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
                    }, capture_output=True, timeout=60)
                    if op.returncode != expect:
                        raise AssertionError(f"CLI exit {op.returncode} (wanted {expect}) for {args[:3]}: {op.stdout[:300]!r} {op.stderr[:200]!r}")
                    out = op.stdout.decode("utf-8", "replace").strip()
                    try:
                        return json.loads(out)
                    except Exception:
                        raise AssertionError(f"CLI output not JSON for {args[:3]}: {out[:300]!r}")

                # Write as profile via CLI --as as a reply in the shared profile thread.
                alpha_msg = report["observed"].get("alphaMessage")
                if not alpha_msg:
                    raise AssertionError("alpha thread unavailable for CLI profile write")
                cli_key = f"gauge-cli-profile-{nonce}"
                posted = cli("reply", "--root", alpha_msg, "--parent", alpha_msg,
                             "--text", f"Gauge CLI profile post {nonce}", "--id", cli_key, "--as", "gauge-cli")
                cli_msg_id = posted.get("message_id") or posted.get("id")
                assert cli_msg_id, f"CLI profile post response: {posted}"
                cur = owner.json_call(ctx.base + "/messages/" + cli_msg_id)["message"]
                cby = by_fields(cur)
                assert cby.get("profile") == "gauge-cli" and cby.get("principal") == mcp_principal and cby.get("actor") == mcp_principal + "+gauge-cli", f"CLI --as attribution: {cby}"
                # Read back all three profile bylines via CLI thread show.
                thread = cli("thread", "show", alpha_msg, "--as", "gauge-alpha")
                blob = json.dumps(thread)
                assert "gauge-alpha" in blob and "gauge-beta" in blob and "gauge-cli" in blob, f"CLI thread readback missing profile bylines: {blob[:500]}"
                # CLI selector isolation for follows: alpha sees channel2, beta does not
                fa = cli("follows", "--as", "gauge-alpha")
                fb = cli("follows", "--as", "gauge-beta")
                assert channel2 in json.dumps(fa) and channel2 not in json.dumps(fb), f"CLI follows not selector-scoped: alpha={json.dumps(fa)[:300]} beta={json.dumps(fb)[:300]}"
                report["observed"]["cliMessage"] = cli_msg_id
                return {"cliMessage": cli_msg_id, "cliBy": cby}

            observe("native CLI --as writes profile attribution and reads selector-scoped follows/bylines", cli_readback_and_selector)

            if not args.skip_ui:
                def ui_readback():
                    alpha_msg = report["observed"].get("alphaMessage")
                    beta_msg = report["observed"].get("betaMessage")
                    cli_msg = report["observed"].get("cliMessage")
                    if not (alpha_msg and beta_msg):
                        raise AssertionError("profile messages unavailable for UI readback")
                    config = {
                        "origin": ctx.origin, "workspace": ctx.workspace_id, "channel": channel,
                        "root": alpha_msg, "alphaActor": report["observed"].get("alphaActor"),
                        "betaActor": report["observed"].get("betaActor"),
                        "profileMessages": [alpha_msg, beta_msg] + ([cli_msg] if cli_msg else []),
                        "taskId": report["observed"].get("taskId") or alpha_msg,
                        "betaRoot": beta_msg,
                        "expectedProfiles": ["gauge-alpha", "gauge-beta"] + (["gauge-cli"] if cli_msg else []),
                        "owner": harness.session_payload(owner),
                        "report_path": str(ctx.root / "ui-identity-report.json"),
                    }
                    proc = subprocess.run(
                        ["node", str(HERE / "ui_profile_readback.mjs")], cwd=REPO, input=json.dumps(config),
                        text=True, capture_output=True, timeout=120,
                    )
                    ui_report = None
                    ui_path = ctx.root / "ui-identity-report.json"
                    if ui_path.is_file():
                        ui_report = json.loads(ui_path.read_text())
                        report["observed"]["uiIdentity"] = ui_report
                    assert proc.returncode == 0 and ui_report and ui_report.get("passed"), f"UI readback failed: {proc.stdout[-500:]} {proc.stderr[-500:]} report={ui_report}"
                    return ui_report

                observe("built browser UI displays distinct profile authors and task claim holder accurately", ui_readback)

        report["passed"] = all(x["passed"] for x in report["checks"]) and bool(report["checks"])
    except Exception as error:
        report["checks"].append({"name": "fixture or harness exception", "passed": False, "detail": f"{type(error).__name__}: {error}"})
        report["passed"] = False

    harness.write_report(args.out, report)
    for row in report["checks"]:
        print(f"{'PASS' if row['passed'] else 'FAIL'} {row['name']}" + ("" if row["passed"] else f": {row['detail']}"))
    print(f"Gauge identity profile report: {args.out} passed={report['passed']}")
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
