#!/usr/bin/env python3
"""Gauge independent daemon-level negative controls for the browser SSE route.

Exercises actual native HTTP on disposable SQLite/PostgreSQL data. Fixture SQL
is used only to arrange restricted channels, retention floors, expired sessions
or to inspect a disposable database; every status/frame assertion is black-box.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import secrets
import socket
import sqlite3
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import harness  # noqa: E402
import bench  # noqa: E402


class CaseSkipped(Exception):
    pass


def cookie_header(browser):
    return "; ".join(f"{k}={v}" for k, v in browser.cookies.items())


def raw_request(port, path, headers=None, method="GET", body=b"", timeout=5.0):
    sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    sock.settimeout(timeout)
    lines = [f"{method} {path} HTTP/1.1", f"Host: 127.0.0.1:{port}", "Connection: keep-alive"]
    for key, value in (headers or {}).items():
        if "\r" in key or "\n" in key or "\r" in value or "\n" in value:
            raise ValueError("unsafe header")
        lines.append(f"{key}: {value}")
    if body:
        lines.append(f"Content-Length: {len(body)}")
    wire = ("\r\n".join(lines) + "\r\n\r\n").encode() + body
    sock.sendall(wire)
    return sock


def read_http(sock, timeout=5.0, stop_after=b"\r\n\r\n"):
    buffer = b""
    deadline = time.monotonic() + timeout
    while True:
        if stop_after is not None and stop_after in buffer:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        sock.settimeout(max(0.05, remaining))
        try:
            chunk = sock.recv(8192)
        except socket.timeout:
            break
        if not chunk:
            break
        buffer += chunk
        if len(buffer) > 200_000:
            break
    head, sep, rest = buffer.partition(b"\r\n\r\n")
    status = None
    headers = {}
    if head.startswith(b"HTTP/"):
        lines = head.decode("latin1").split("\r\n")
        try:
            status = int(lines[0].split()[1])
        except (IndexError, ValueError):
            status = None
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
    return status, headers, rest if sep else b"", buffer


def read_more(sock, initially=b"", timeout=5.0, until=None):
    """Read SSE bytes until eof, timeout, or until(buffer)."""
    buffer = bytearray(initially)
    deadline = time.monotonic() + timeout
    eof = False
    while time.monotonic() < deadline:
        if until is not None and until(bytes(buffer)):
            break
        sock.settimeout(max(0.05, min(0.5, deadline - time.monotonic())))
        try:
            chunk = sock.recv(8192)
        except socket.timeout:
            continue
        if not chunk:
            eof = True
            break
        buffer.extend(chunk)
        if len(buffer) > 500_000:
            break
    return bytes(buffer), eof


def open_stream(ctx, browser, extra=None, workspace=None, timeout=5.0):
    ws = workspace or ctx.workspace_id
    headers = {"Accept": "text/event-stream", "Cookie": cookie_header(browser)}
    headers.update(extra or {})
    sock = raw_request(ctx.port, f"/workspaces/{ws}/events/stream", headers=headers, timeout=timeout)
    status, hdrs, rest, raw = read_http(sock, timeout=timeout)
    return sock, status, hdrs, rest, raw


def require_stream(ctx, browser, extra=None, workspace=None):
    sock, status, hdrs, rest, raw = open_stream(ctx, browser, extra, workspace)
    if status != 200:
        sock.close()
        raise CaseSkipped(f"SSE route unavailable or rejected: status={status} headers={hdrs}")
    if "text/event-stream" not in hdrs.get("content-type", ""):
        sock.close()
        raise CaseSkipped(f"SSE route did not return text/event-stream: status={status} headers={hdrs}")
    return sock, hdrs, rest, raw


def login_existing(port, code):
    browser = bench.Browser(port)
    session = browser.json_call("/api/session")
    browser.csrf = session["csrf"]
    started = browser.json_call("/auth/google/start", "POST", {"enrollment": "existing"})
    auth = bench.urlsplit(started["authorizationUrl"])
    state = bench.parse_qs(auth.query)["state"][0]
    status, _, headers = browser.call(
        "/auth/google/callback?" + bench.urlencode({"state": state, "code": code})
    )
    harness.require(
        status == 303 and any(k.lower() == "location" and v == "/board/workspaces" for k, v in headers),
        f"existing {code} login failed ({status})",
    )
    established = browser.json_call("/api/session")
    harness.require(established["state"] == "signedIn", "existing login did not establish session")
    browser.csrf = established["csrf"]
    return browser


def sql_exec(ctx, statement, params=()):
    if ctx.backend == "sqlite":
        path = ctx.root / "data" / "board.sqlite3"
        conn = sqlite3.connect(path, timeout=10)
        try:
            if statement.lstrip().upper().startswith(("SELECT", "WITH")):
                return conn.execute(statement, params).fetchall()
            conn.execute(statement, params)
            conn.commit()
            return None
        finally:
            conn.close()
    import psycopg
    with psycopg.connect(ctx.env["BOARD_DB_URL"], autocommit=True, channel_binding="require") as conn:
        cur = conn.execute(statement.replace("?", "%s"), params)
        return cur.fetchall() if cur.description else None


def first_cursor(text):
    match = re.search(r"(?m)^id: (.+)$", text)
    return match.group(1).strip() if match else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=pathlib.Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--venv", required=True, type=pathlib.Path)
    parser.add_argument("--scratch", required=True, type=pathlib.Path)
    parser.add_argument("--out", required=True, type=pathlib.Path)
    parser.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    parser.add_argument("--pg-native", type=pathlib.Path)
    args = parser.parse_args()

    report = {
        "schema": 1,
        "harness": "tests/gauge/http_sse_negative.py",
        "evidenceClass": "independent-local-diagnostic-not-release-signoff",
        "productSha": args.revision,
        "binary": str(args.binary.resolve()),
        "binarySha256": harness.sha256_file(args.binary.resolve()),
        "backend": args.backend,
        "checks": [],
    }

    def check(name, fn):
        try:
            detail = fn()
            report["checks"].append({"name": name, "passed": True, "detail": str(detail or "ok")[:4000]})
        except CaseSkipped as skipped:
            report["checks"].append({"name": name, "passed": False, "detail": f"blocked: {skipped}"[:4000]})
        except Exception as error:
            report["checks"].append(
                {"name": name, "passed": False, "detail": f"{type(error).__name__}: {error}"[:4000]}
            )

    try:
        with harness.service(
            args.binary, args.venv, args.revision, args.scratch, backend=args.backend, pg_native=args.pg_native
        ) as ctx:
            nonce = secrets.token_hex(4)
            owner = ctx.browser
            channel = f"gauge-http-{nonce}"
            owner.json_call(ctx.base + "/channels", "POST", {"path": channel})
            member = harness.invited_member(owner, ctx.port, ctx.base)
            owner_actor = owner.json_call("/api/session")["actor"]["id"]
            member_actor = member.json_call("/api/session")["actor"]["id"]
            root_text = f"Gauge HTTP root {nonce}"
            root = owner.json_call(
                ctx.base + "/messages", "POST",
                {"channel": channel, "text": root_text, "id": f"gauge-http-root-{nonce}"}
            )["message"]["id"]
            report["fixture"] = {
                "workspace": ctx.workspace_id, "channel": channel, "root": root,
                "ownerActor": owner_actor, "memberActor": member_actor,
            }

            def unauthenticated_401():
                sock, status, hdrs, _, _ = open_stream(ctx, bench.Browser(ctx.port))
                sock.close()
                assert status == 401, f"expected 401, got {status}"
                assert "text/event-stream" not in hdrs.get("content-type", ""), "event stream header on denial"
                return f"status={status}"

            check("unauthenticated SSE request is 401", unauthenticated_401)

            def bearer_only_401():
                sock = raw_request(
                    ctx.port, f"/workspaces/{ctx.workspace_id}/events/stream",
                    {"Accept": "text/event-stream", "Authorization": "Bearer " + secrets.token_urlsafe(32)}
                )
                status, hdrs, _, _ = read_http(sock)
                sock.close()
                assert status == 401, f"expected 401 for bearer-only, got {status}"
                assert "text/event-stream" not in hdrs.get("content-type", "")
                return f"status={status}"

            check("bearer-only SSE request is not accepted as a browser session", bearer_only_401)

            def foreign_origin_403():
                sock, status, hdrs, _, _ = open_stream(
                    ctx, owner, {"Origin": "https://evil.example", "Sec-Fetch-Site": "same-origin"}
                )
                sock.close()
                assert status == 403, f"expected 403, got {status}"
                assert "text/event-stream" not in hdrs.get("content-type", "")
                return f"status={status}"

            check("foreign Origin is refused with 403", foreign_origin_403)

            def cross_site_403():
                sock, status, hdrs, _, _ = open_stream(
                    ctx, owner, {"Origin": ctx.origin, "Sec-Fetch-Site": "cross-site"}
                )
                sock.close()
                assert status == 403, f"expected 403, got {status}"
                return f"status={status}"

            check("Sec-Fetch-Site cross-site is refused with 403", cross_site_403)

            def same_site_403():
                sock, status, hdrs, _, _ = open_stream(
                    ctx, owner, {"Origin": ctx.origin, "Sec-Fetch-Site": "same-site"}
                )
                sock.close()
                assert status == 403, f"expected 403, got {status}"
                return f"status={status}"

            check("Sec-Fetch-Site same-site is refused with 403", same_site_403)

            def foreign_workspace_403():
                sock, status, hdrs, _, _ = open_stream(ctx, owner, workspace="foreign" + secrets.token_hex(8))
                sock.close()
                assert status == 403, f"expected 403 for foreign workspace, got {status}"
                return f"status={status}"

            check("foreign workspace SSE request is refused with 403", foreign_workspace_403)

            def accepted_stream_headers():
                sock, hdrs, rest, raw = require_stream(
                    ctx, owner, {"Origin": ctx.origin, "Sec-Fetch-Site": "same-origin"}
                )
                try:
                    assert hdrs.get("cache-control") == "no-store", hdrs
                    assert "cookie" in hdrs.get("vary", "").lower(), hdrs
                    assert "access-control-allow-origin" not in hdrs, hdrs
                    return f"status=200 content-type={hdrs.get('content-type')} cache-control={hdrs.get('cache-control')} vary={hdrs.get('vary')}"
                finally:
                    sock.close()

            check("same-origin signed browser SSE request accepted with safe headers", accepted_stream_headers)

            # Capture a cursor for downstream negative controls (needs the route).
            def get_cursor(browser):
                sock, status, hdrs, rest, raw = open_stream(ctx, browser)
                if status != 200:
                    sock.close()
                    raise CaseSkipped(f"SSE route unavailable: status={status}")
                data, _ = read_more(sock, rest, timeout=3.0, until=lambda b: first_cursor(b.decode("utf-8", "replace")) is not None)
                sock.close()
                text = data.decode("utf-8", "replace")
                cursor = first_cursor(text)
                if not cursor:
                    raise AssertionError(f"no initial checkpoint cursor observed: {text[:300]!r}")
                return cursor

            def restricted_channel_not_serialized():
                priv = f"gauge-private-{nonce}"
                owner.json_call(ctx.base + "/channels", "POST", {"path": priv})
                row = sql_exec(ctx, "SELECT channel_id FROM channels WHERE workspace_id=? AND path=?", (ctx.workspace_id, priv))
                harness.require(row and row[0], "private test channel missing")
                priv_id = row[0][0]
                sql_exec(ctx, "UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?", (ctx.workspace_id, priv_id))
                sql_exec(ctx, "INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)", (ctx.workspace_id, priv_id, owner_actor))
                member_sock, mstatus, mhdrs, mrest, _ = open_stream(ctx, member)
                if mstatus != 200:
                    member_sock.close()
                    raise CaseSkipped(f"SSE route unavailable: status={mstatus}")
                mtext, _ = read_more(member_sock, mrest, timeout=1.5)
                member_cursor = first_cursor(mtext.decode("utf-8", "replace"))
                owner_sock, ostatus, ohdrs, orest, _ = open_stream(ctx, owner)
                if ostatus != 200:
                    member_sock.close(); owner_sock.close()
                    raise CaseSkipped(f"SSE route unavailable: status={ostatus}")
                owner_text, _ = read_more(owner_sock, orest, timeout=1.0)
                secret_id = f"gauge-private-message-{nonce}"
                secret_text = f"Gauge private secret text {nonce}"
                owner.json_call(
                    ctx.base + "/messages", "POST",
                    {"channel": priv, "text": secret_text, "id": secret_id}
                )
                owner_after, _ = read_more(owner_sock, owner_text, timeout=4.0, until=lambda b: priv_id.encode() in b and b"message.created" in b)
                member_after, _ = read_more(member_sock, mtext, timeout=2.0)
                member_sock.close(); owner_sock.close()
                assert priv_id.encode() in owner_after, "positive control: owner stream did not receive restricted channel event"
                assert priv_id.encode() not in member_after, "member stream leaked hidden channel id"
                assert secret_id.encode() not in member_after, "member stream leaked hidden message id"
                assert secret_text.encode() not in member_after, "member stream leaked hidden message text"
                assert b"message.created" not in member_after or priv_id.encode() not in member_after, "member saw hidden event"
                return f"owner positive control bytes={len(owner_after)} member bytes={len(member_after)} member_cursor={bool(member_cursor)}"

            check("restricted-channel event is delivered to authorized owner and not serialized to member", restricted_channel_not_serialized)

            def cursor_cross_user_reset():
                owner_cursor = get_cursor(owner)
                sock, status, hdrs, rest, raw = open_stream(ctx, member, {"Last-Event-ID": owner_cursor})
                if status != 200:
                    sock.close()
                    raise AssertionError(f"expected 200 reset stream, got {status}")
                data, _ = read_more(sock, rest, timeout=3.0, until=lambda b: b"event: reset" in b)
                sock.close()
                text = data.decode("utf-8", "replace")
                assert "event: reset" in text, f"no reset frame for cross-user cursor: {text[:300]!r}"
                assert any(reason in text for reason in ("cursor_invalid", "scope_changed", "cursor_expired")), text[:500]
                assert "event: envelope" not in text, "cross-user cursor received envelope data"
                return text[:300]

            check("owner cursor replayed on member connection yields reset, never events", cursor_cross_user_reset)

            def retention_cursor_expired_reset():
                old_cursor = get_cursor(owner)
                # Advance the stream and retention floor beyond the captured cursor.
                owner.json_call(
                    ctx.base + "/messages", "POST",
                    {"channel": channel, "text": f"Gauge floor advance {nonce}", "id": f"gauge-floor-{nonce}"}
                )
                sql_exec(
                    ctx,
                    "UPDATE stream_heads SET retention_floor=last_seq WHERE workspace_id=?",
                    (ctx.workspace_id,),
                )
                sock, status, hdrs, rest, raw = open_stream(ctx, owner, {"Last-Event-ID": old_cursor})
                if status != 200:
                    sock.close()
                    raise AssertionError(f"expected 200 reset stream after retention expiry, got {status}")
                data, _ = read_more(sock, rest, timeout=3.0, until=lambda b: b"event: reset" in b)
                sock.close()
                text = data.decode("utf-8", "replace")
                assert "event: reset" in text, f"no reset frame for expired cursor: {text[:300]!r}"
                assert "cursor_expired" in text, f"wrong reset reason: {text[:400]!r}"
                assert "event: envelope" not in text, "expired cursor received old event data"
                return text[:300]

            check("retention-expired Last-Event-ID yields reset cursor_expired without data", retention_cursor_expired_reset)

            def logout_revokes_session_and_closes_stream():
                fresh = login_existing(ctx.port, "member")
                sock, status, hdrs, rest, raw = open_stream(ctx, fresh)
                if status != 200:
                    sock.close()
                    raise CaseSkipped(f"SSE route unavailable: status={status}")
                initial, _ = read_more(sock, rest, timeout=1.5)
                logout_headers = {
                    "Cookie": cookie_header(fresh),
                    "Origin": ctx.origin,
                    "X-Board-CSRF": fresh.csrf,
                }
                logout = raw_request(ctx.port, "/auth/logout", headers=logout_headers, method="POST")
                logout_status, _, _, raw_logout = read_http(logout, timeout=5.0)
                logout.close()
                assert logout_status == 204, f"logout expected 204, got {logout_status}: {raw_logout[:200]!r}"
                after, eof = read_more(sock, initial, timeout=12.0, until=lambda b: b'"session_ended"' in b or b"event: closed" in b)
                sock.close()
                text = after.decode("utf-8", "replace")
                assert eof or "event: closed" in text or '"session_ended"' in text, "open stream did not close after sign-out"
                assert "event: envelope" not in text[text.find("event: closed"):] if "event: closed" in text else True
                retry, retry_status, _, retry_rest, _ = open_stream(ctx, fresh)
                retry.close()
                assert retry_status == 401, f"old cookie after logout expected 401, got {retry_status}"
                return f"logout={logout_status} retry={retry_status} closed={eof or 'session_ended' in text}"

            check("sign-out closes an open stream and old session cookie is 401", logout_revokes_session_and_closes_stream)

            def expired_session_401():
                fresh = login_existing(ctx.port, "member")
                sql_exec(ctx, "UPDATE browser_sessions SET idle_until_ms=0")
                sock, status, hdrs, _, _ = open_stream(ctx, fresh)
                sock.close()
                assert status == 401, f"expired session expected 401, got {status}"
                return f"status={status}"

            check("idle-expired browser session is 401", expired_session_401)

        report["passed"] = all(x["passed"] for x in report["checks"]) and bool(report["checks"])
    except Exception as error:
        report["checks"].append(
            {"name": "fixture or harness exception", "passed": False, "detail": f"{type(error).__name__}: {error}"}
        )
        report["passed"] = False

    harness.write_report(args.out, report)
    for row in report["checks"]:
        print(f"{'PASS' if row['passed'] else 'FAIL'} {row['name']}" + ("" if row["passed"] else f": {row['detail']}"))
    print(f"Gauge HTTP SSE negative report: {args.out} passed={report['passed']}")
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
