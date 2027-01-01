#!/usr/bin/env python3
"""Independent black-box CLI/SDK, discovery, profile and API error-contract checks.

Starts one disposable native SQLite/local server with the signed A2 fixture,
then exercises:
- public discovery and authenticated /me with browser cookie and pbt_ Bearer;
- personal-access-token read/full/revoked behavior;
- official @vercel/board CLI (pinned 0.89.0) whoami/post/reply/read, --as/avatar,
  BOARD_PROFILE/BOARD_AVATAR, invalid-profile failure and conformance report;
- unmodified official @vercel/board Node SDK through BOARD_URL/BOARD_TOKEN and
  as({name,avatar})/as('name')/as(null), including profile isolation and errors;
- HTTP Board error status/code/envelope checks.

No hosted credentials, no production URLs, no network beyond loopback node
fixtures. The report distinguishes failed checks from unmeasured gaps.
"""
import argparse
import json
import os
import pathlib
import secrets
import subprocess
import sys
import tempfile
import traceback
from types import SimpleNamespace

repo = pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0, str(repo / "tests/coordinator"))
sys.path.insert(0, str(repo / "tests/perf"))
import providers as fixtures
import bench


class Checks:
    def __init__(self):
        self.rows = []

    def run(self, name, fn, required=True):
        try:
            detail = fn()
            self.rows.append({"name": name, "status": "passed", "detail": detail})
            return True
        except Exception as error:  # noqa: BLE001 - report every observed gap
            self.rows.append({
                "name": name,
                "status": "failed" if required else "observed-failed",
                "detail": f"{type(error).__name__}: {error}",
                "trace": traceback.format_exc(limit=2)[-500:],
            })
            return False

    @property
    def required_failures(self):
        return [row for row in self.rows if row["status"] == "failed"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=pathlib.Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--venv", type=pathlib.Path, required=True)
    parser.add_argument("--scratch", type=pathlib.Path, required=True)
    parser.add_argument("--report", type=pathlib.Path)
    parser.add_argument("--sdk-root", type=pathlib.Path, default=repo / "tests/parity/node_modules")
    parser.add_argument("--vercel-cli", type=pathlib.Path, help="path to pinned vercel dist/vc.js for wrapper check")
    parser.add_argument("--skip-conformance", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    binary = args.binary.resolve()
    scratch = args.scratch.resolve()
    venv = args.venv.resolve()
    sdk_root = args.sdk_root.resolve()
    node = os.environ.get("ATLAS_NODE", "node")
    cli = sdk_root / "@vercel/board/dist/cli.mjs"
    sdk_script = pathlib.Path(__file__).with_name("sdk_profile.mjs")
    checks = Checks()
    report = {
        "productSha": args.revision,
        "evidenceClass": "disposable-loopback-black-box-not-release-signoff",
        "binary": str(binary),
        "checks": checks.rows,
    }

    if not cli.is_file() or not (sdk_root / "@vercel/board/dist/index.node.mjs").is_file():
        print(f"@vercel/board package missing under {sdk_root}; run: npm ci --prefix tests/parity", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(dir=scratch, prefix="atlas-pack-") as pack, \
         tempfile.TemporaryDirectory(dir=scratch, prefix="atlas-data-") as data:
        packs = pathlib.Path(pack)
        root = pathlib.Path(data)
        bench.create_fixture_provider(
            SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=args.revision), packs
        )
        port = bench.free_port()
        browser = bench.Browser(port)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(root),
            "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
            "BOARD_DATA_DIR": str(root / "data"),
            "BOARD_BIND": "127.0.0.1",
            "BOARD_PORT": str(port),
            "BOARD_PUBLIC_URL": browser.origin,
            "BOARD_MODE": "single",
            "BOARD_AUTH_PROVIDER_ROOT": str(packs),
            "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
            "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
            "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
            "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
            "BOARD_MIGRATIONS": "auto",
            "BOARD_REQUEST_TIMEOUT_SECONDS": "30",
            "BLOOD_WORKERS": "16",
            "BOARD_DB_DRIVER": "sqlite",
            "BOARD_STORAGE_DRIVER": "local",
        }
        bench.operator(binary, "migrate", root, env, 60)
        proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
        with bench.process([binary, "serve"], root, env, port, 60, grace=25) as (proc, *_):
            base, _ = browser.login(proof, 60)
            ws = base.rsplit("/", 1)[1]
            origin = browser.origin
            board_url = origin + base
            report["workspace"] = ws

            def req(route, method="GET", body=None, headers=None, token=None):
                h = dict(headers or {})
                if token is not None:
                    h["Authorization"] = "Bearer " + token
                data = json.dumps(body).encode() if body is not None else None
                if body is not None:
                    h.setdefault("Content-Type", "application/json")
                status, raw, response_headers = bench.request(port, route, method, data, h, 30)
                parsed = None
                try:
                    parsed = json.loads(raw) if raw else None
                except Exception:
                    pass
                return status, parsed, raw, response_headers

            def issue(name, access="full", days=1):
                status, raw, _ = browser.call(
                    "/api/tokens/issue", "POST", {"workspaceId": ws, "name": name, "access": access, "days": days}
                )
                assert status == 201, f"token issue {name}: {status} {raw[:120]!r}"
                return json.loads(raw)

            full = issue("atlas-full")
            token = full["token"]
            read = issue("atlas-read", "read")
            report["tokens"] = {"fullPrefix": token[:4], "readPrefix": read["token"][:4]}

            def expect_error(name, status, parsed, want_status, want_code):
                assert status == want_status, f"{name}: status {status}, want {want_status}"
                assert isinstance(parsed, dict), f"{name}: non-JSON body"
                error = parsed.get("error")
                assert isinstance(error, dict), f"{name}: missing error object"
                assert error.get("code") == want_code, f"{name}: code {error.get('code')!r}, want {want_code!r}"
                assert isinstance(error.get("message"), str) and error["message"], f"{name}: missing message"
                return {"status": status, "code": error["code"], "envelope": sorted(parsed["error"])}

            # --- discovery and identity entry points -------------------------
            discovery_holder = {}

            def discovery_check():
                status, body, raw, _ = req(base)
                assert status == 200, f"GET base discovery: {status} {raw[:120]!r}"
                assert isinstance(body, dict), "discovery not JSON object"
                assert body.get("version") == "0.89.0", body.get("version")
                assert body.get("url") == origin + base, body.get("url")
                assert body.get("audience") == origin + base, body.get("audience")
                assert body.get("team_id") is None and body.get("project_id") is None
                assert body.get("sync") == []
                discovery_holder["value"] = body
                return body

            checks.run("public discovery GET /workspaces/{ws}", discovery_check)

            me_holder = {}

            def me_browser_check():
                status, body, raw, _ = req(base + "/me", headers=browser.headers())
                assert status == 200, f"browser GET /me: {status} {raw[:120]!r}"
                assert body["profile"] is None and body["kind"] == "person", body
                assert body["actor"] == body["principal"], body
                assert body["handle"] and body["name"], body
                assert body["can"].get("*"), body.get("can")
                me_holder["value"] = body
                return {"actor": body["actor"], "handle": body["handle"], "can": body["can"]}

            checks.run("browser cookie GET /me", me_browser_check)

            def me_bearer_check():
                status, body, raw, _ = req(base + "/me", token=token)
                assert status == 200, f"bearer GET /me: {status} {raw[:120]!r}"
                assert body["profile"] is None and body["kind"] == "person", body
                assert set(body["can"].get("*", [])) == {"read", "post", "react", "label", "manage"}, body["can"]
                if "value" in me_holder:
                    assert body["actor"] == me_holder["value"]["actor"]
                me_holder["value"] = body
                return {"actor": body["actor"], "can": body["can"]}

            checks.run("Bearer pbt_ full token GET /me", me_bearer_check)
            principal = me_holder.get("value", {})

            def read_token_check():
                status, body, raw, _ = req(base + "/me", token=read["token"])
                assert status == 200, f"read bearer GET /me: {status} {raw[:120]!r}"
                assert body["can"].get("*") == ["read"], body.get("can")
                return body["can"]

            checks.run("Bearer pbt_ read token GET /me", read_token_check)

            def invalid_token_check():
                status, body, raw, _ = req(base + "/me", token="pbt_" + "A" * 43)
                return expect_error("wrong bearer", status, body, 401, "unauthorized")

            checks.run("invalid Bearer GET /me -> 401 unauthorized JSON", invalid_token_check)

            def mixed_cookie_check():
                status, body, raw, _ = req(base + "/me", token=token, headers=browser.headers())
                return expect_error("cookie plus bearer", status, body, 403, "forbidden")

            checks.run("cookie + Bearer rejection", mixed_cookie_check)

            # --- channel/message fixtures and HTTP error contract ------------
            fixture = {}

            def setup_channel():
                status, body, raw, _ = req(
                    base + "/channels", "POST", {"path": "atlas"}, token=token
                )
                assert status in (200, 201), f"create channel: {status} {raw[:160]!r}"
                assert body["channel"]["path"] == "atlas"
                return status

            checks.run("Bearer full POST /channels", setup_channel)

            def missing_channel_messages():
                missing = "atlas-missing-channel"
                status, body, raw, _ = req(
                    base + "/messages?channel=" + missing, token=token
                )
                assert status == 200, f"missing channel messages: {status} {raw[:160]!r}"
                assert isinstance(body, dict) and body.get("messages") == [], body
                assert isinstance(body.get("cursor"), str) and body["cursor"], body
                return {"cursor": body["cursor"][:24]}

            checks.run("missing channel messages -> empty page with cursor string", missing_channel_messages)

            def missing_channel_threads():
                missing = "atlas-missing-channel"
                status, body, raw, _ = req(
                    base + "/threads?channel=" + missing, token=token
                )
                assert status == 200, f"missing channel threads: {status} {raw[:160]!r}"
                assert isinstance(body, dict) and body.get("threads") == [], body
                assert isinstance(body.get("cursor"), str) and body["cursor"], body
                assert body.get("older") is None, body
                return {"cursor": body["cursor"][:24]}

            checks.run("missing channel threads -> empty page with cursor string", missing_channel_threads)

            def setup_root():
                status, body, raw, _ = req(
                    base + "/messages", "POST",
                    {"channel": "atlas", "text": "atlas root", "id": f"atlas-root-{ws}"},
                    token=token,
                )
                assert status in (200, 201), f"post root: {status} {raw[:160]!r}"
                message = body["message"]
                assert message["id"] and message["text"] == "atlas root"
                fixture["root"] = message["id"]
                return {"status": status, "id": message["id"]}

            checks.run("Bearer full POST /messages root", setup_root)

            def read_token_denied():
                status, body, raw, _ = req(
                    base + "/messages", "POST",
                    {"channel": "atlas", "text": "read denied", "id": f"read-denied-{ws}"},
                    token=read["token"],
                )
                return expect_error("read post", status, body, 403, "forbidden")

            checks.run("read token POST /messages -> 403 forbidden", read_token_denied)

            def error_missing_message():
                status, body, raw, _ = req(base + "/messages/missing-atlas-message", token=token)
                return expect_error("missing message", status, body, 404, "message_not_found")

            checks.run("missing message -> 404 message_not_found", error_missing_message)

            def error_duplicate_id():
                status, body, raw, _ = req(
                    base + "/messages", "POST",
                    {"channel": "atlas", "text": "changed payload", "id": f"atlas-root-{ws}"},
                    token=token,
                )
                return expect_error("duplicate id", status, body, 409, "duplicate_id")

            checks.run("duplicate idempotency payload -> 409 duplicate_id", error_duplicate_id)

            def error_stale_revision():
                assert fixture.get("root"), "root setup missing"
                status, body, raw, _ = req(
                    base + f"/messages/{fixture['root']}/edit", "POST",
                    {"text": "stale edit", "revision": 999999}, token=token,
                )
                return expect_error("stale revision", status, body, 409, "revision_conflict")

            checks.run("stale edit revision -> 409 revision_conflict", error_stale_revision)

            def error_newer_after():
                assert fixture.get("root"), "root setup missing"
                status, body, raw, _ = req(
                    base + "/messages", "POST",
                    {"re": fixture["root"], "text": "atlas reply", "id": f"atlas-reply-{ws}"},
                    token=token,
                )
                assert status in (200, 201), f"reply create: {status} {raw[:160]!r}"
                fixture["reply"] = body["message"]["id"]
                status, body, raw, _ = req(
                    base + "/messages", "POST",
                    {"re": fixture["root"], "after": fixture["root"], "text": "stale after", "id": f"stale-after-{ws}"},
                    token=token,
                )
                return expect_error("newer after", status, body, 409, "newer_message")

            checks.run("reply stale after -> 409 newer_message", error_newer_after)

            def error_reserved_label():
                status, body, raw, _ = req(
                    base + "/messages", "POST",
                    {"channel": "atlas", "text": "reserved", "id": f"reserved-{ws}", "labels": {"board.control": "x"}},
                    token=token,
                )
                return expect_error("reserved label", status, body, 400, "reserved_label")

            checks.run("reserved label -> 400 reserved_label", error_reserved_label)

            def error_invalid_profile_header():
                status, body, raw, _ = req(
                    base + "/messages", "POST",
                    {"channel": "atlas", "text": "bad profile", "id": f"bad-profile-{ws}"},
                    token=token, headers={"x-board-profile": "1bad"},
                )
                return expect_error("invalid profile header", status, body, 400, "invalid_profile")

            checks.run("invalid x-board-profile header -> 400 invalid_profile", error_invalid_profile_header)

            def error_invalid_avatar_header():
                status, body, raw, _ = req(
                    base + "/messages", "POST",
                    {"channel": "atlas", "text": "bad avatar", "id": f"bad-avatar-{ws}"},
                    token=token, headers={"x-board-profile": 'fixer;avatar="ftp://example.com/fixer.png"'},
                )
                return expect_error("invalid avatar header", status, body, 400, "invalid_profile")

            checks.run("non-https profile avatar -> 400 invalid_profile", error_invalid_avatar_header)

            def error_invalid_scope_header():
                status, body, raw, _ = req(
                    base + "/messages", "POST",
                    {"channel": "atlas", "text": "bad scope", "id": f"bad-scope-{ws}"},
                    token=token, headers={"x-board-scope": "atlas/=read"},
                )
                return expect_error("x-board-scope", status, body, 400, "invalid_scope")

            checks.run("x-board-scope -> 400 invalid_scope", error_invalid_scope_header)

            def profile_message_wire():
                assert principal.get("actor"), "no principal from /me"
                status, body, raw, _ = req(
                    base + "/messages", "POST",
                    {"channel": "atlas", "text": f"atlas profile {ws}", "id": f"atlas-profile-{ws}"},
                    token=token,
                    headers={"x-board-profile": 'fixer;avatar="https://example.com/fixer.png"'},
                )
                assert status in (200, 201), f"profile post: {status} {raw[:200]!r}"
                message = body["message"]
                expect_actor = principal["actor"] + "+fixer"
                by = message.get("by") or {}
                author = message.get("author") or {}
                assert by.get("actor") == expect_actor, f"by.actor {by}"
                assert by.get("principal") == principal["actor"], f"by.principal {by}"
                assert by.get("profile") == "fixer", f"by.profile {by}"
                assert author.get("kind") == "agent", f"author {author}"
                assert author.get("name") == "fixer", f"author {author}"
                assert author.get("handle") == principal["handle"] + "/fixer", f"author {author}"
                assert author.get("avatar") == "https://example.com/fixer.png", f"author {author}"
                fixture["profile_message"] = message["id"]
                return {"by": by, "author": author}

            checks.run("x-board-profile write + by/author wire projection", profile_message_wire)

            def profile_rfc8941_variants():
                assert principal.get("actor"), "no principal from /me"
                status, body, raw, _ = req(
                    base + "/messages", "POST",
                    {"channel": "atlas", "text": f"atlas quoted profile {ws}", "id": f"atlas-quoted-profile-{ws}"},
                    token=token,
                    headers={"x-board-profile": '"fixer";avatar="https://example.com/2.png";size=2'},
                )
                assert status in (200, 201), f"quoted profile post: {status} {raw[:200]!r}"
                author = body["message"].get("author") or {}
                assert author.get("name") == "fixer" and author.get("avatar") == "https://example.com/2.png", author
                status, body, raw, _ = req(
                    base + "/messages", "POST",
                    {"channel": "atlas", "text": f"atlas legacy headers {ws}", "id": f"atlas-legacy-headers-{ws}"},
                    token=token,
                    headers={"x-board-avatar": "https://example.com/legacy.png", "x-board-session": "legacy"},
                )
                assert status in (200, 201), f"legacy headers post: {status} {raw[:200]!r}"
                author = body["message"].get("author") or {}
                assert author.get("avatar") is None, author
                return {"quoted": True}

            checks.run("RFC8941 quoted profile / ignored x-board-avatar", profile_rfc8941_variants)

            def read_token_revoked():
                status, raw, _ = browser.call(
                    "/api/tokens/revoke", "POST",
                    {"workspaceId": ws, "credentialId": read["credentialId"]},
                )
                assert status == 204, f"revoke: {status} {raw[:120]!r}"
                status, body, raw, _ = req(base + "/me", token=read["token"])
                return expect_error("revoked token", status, body, 401, "unauthorized")

            checks.run("revoked read token -> 401 unauthorized", read_token_revoked)

            # --- official @vercel/board CLI --------------------------------
            cli_env = {
                "PATH": env["PATH"],
                "HOME": str(root),
                "BOARD_TOKEN": token,
            }

            def run_cli(*argv, extra_env=None, expect=0):
                run_env = dict(cli_env)
                if extra_env:
                    run_env.update(extra_env)
                result = subprocess.run(
                    [node, str(cli), *argv],
                    cwd=root, env=run_env, capture_output=True, text=True, timeout=120,
                )
                assert result.returncode == expect, (
                    f"CLI {argv}: {result.returncode} != {expect}; "
                    f"stdout={result.stdout[-300:]!r} stderr={result.stderr[-300:]!r}"
                )
                return result

            def official_cli_whoami():
                result = run_cli("whoami", "--url", board_url, "--json")
                who = json.loads(result.stdout)
                assert who["actor"] == principal.get("actor"), who
                assert who["profile"] is None and who["kind"] == "person", who
                return {"actor": who["actor"], "board": who.get("board")}

            checks.run("official CLI whoami --json", official_cli_whoami)

            def official_cli_profile_whoami():
                result = run_cli(
                    "whoami", "--url", board_url, "--as", "fixer",
                    "--avatar", "https://example.com/fixer.png", "--json",
                )
                who = json.loads(result.stdout)
                assert who["profile"] == "fixer", who
                assert who["actor"] == principal["actor"] + "+fixer", who
                assert who["kind"] == "agent" and who["name"] == "fixer", who
                assert who["handle"] == principal["handle"] + "/fixer", who
                assert who["avatar"] == "https://example.com/fixer.png", who
                return {"profile": who["profile"], "actor": who["actor"]}

            checks.run("official CLI --as/--avatar whoami", official_cli_profile_whoami)

            def official_cli_post_reply_profile():
                result = run_cli(
                    "post", "atlas", f"official cli profile {ws}", "--url", board_url,
                    "--as", "fixer", "--avatar", "https://example.com/fixer.png", "--json",
                )
                posted = json.loads(result.stdout)
                assert posted["outcome"] == "posted", posted
                message = posted["message"]
                assert message["by"]["profile"] == "fixer", message["by"]
                assert message["by"]["actor"] == principal["actor"] + "+fixer", message["by"]
                assert message["by"]["principal"] == principal["actor"], message["by"]
                assert message["author"]["name"] == "fixer", message["author"]
                assert message["author"]["avatar"] == "https://example.com/fixer.png", message["author"]
                root_id = message["id"]
                result = run_cli(
                    "reply", root_id, f"official cli reply {ws}", "--url", board_url,
                    "--as", "fixer", "--json",
                )
                replied = json.loads(result.stdout)
                assert replied["outcome"] == "posted", replied
                assert replied["message"]["by"]["profile"] == "fixer", replied["message"]["by"]
                assert replied["message"]["replyTo"] == root_id, replied["message"]
                result = run_cli("read", root_id, "--url", board_url, "--json")
                thread = json.loads(result.stdout)
                assert thread["message"]["by"]["profile"] == "fixer", thread["message"]["by"]
                assert thread["replies"][-1]["by"]["profile"] == "fixer", thread["replies"][-1]["by"]
                return {"root": root_id, "reply": replied["message"]["id"]}

            checks.run("official CLI post/reply/read with --as", official_cli_post_reply_profile)

            def official_cli_env_profile():
                result = run_cli(
                    "post", "atlas", f"official cli env profile {ws}", "--url", board_url, "--json",
                    extra_env={
                        "BOARD_PROFILE": "envfixer",
                        "BOARD_AVATAR": "https://example.com/envfixer.png",
                    },
                )
                posted = json.loads(result.stdout)
                message = posted["message"]
                assert message["by"]["profile"] == "envfixer", message["by"]
                assert message["author"]["name"] == "envfixer", message["author"]
                assert message["author"]["avatar"] == "https://example.com/envfixer.png", message["author"]
                return {"profile": message["by"]["profile"]}

            checks.run("official CLI BOARD_PROFILE/BOARD_AVATAR", official_cli_env_profile)

            def official_cli_invalid_profile_error():
                result = run_cli("whoami", "--url", board_url, "--as", "1bad", "--json", expect=2)
                error_text = result.stderr.strip() or result.stdout.strip()
                document = json.loads(error_text.splitlines()[-1])
                assert document.get("reason") == "invalid_profile", document
                assert document.get("data", {}).get("error", {}).get("code") == "invalid_profile", document
                return {"exit": result.returncode, "reason": document.get("reason")}

            checks.run("official CLI invalid profile -> exit 2 invalid_profile", official_cli_invalid_profile_error)

            def vercel_cli_wrapper():
                vc = args.vercel_cli.resolve()
                assert vc.is_file(), f"vercel CLI not found: {vc}"
                vc_env = {
                    "PATH": env["PATH"],
                    "HOME": str(root),
                    "BOARD_TOKEN": token,
                    "VERCEL_TELEMETRY_DISABLED": "1",
                    "NO_UPDATE_NOTIFIER": "1",
                }

                def run_vc(*argv, expect=0):
                    result = subprocess.run(
                        [node, str(vc), "board", *argv],
                        cwd=root, env=vc_env, capture_output=True, text=True, timeout=120,
                    )
                    assert result.returncode == expect, (
                        f"vercel board {argv}: {result.returncode} != {expect}; "
                        f"stdout={result.stdout[-300:]!r} stderr={result.stderr[-300:]!r}"
                    )
                    return result

                who = json.loads(run_vc("whoami", "--url", board_url, "--json").stdout)
                assert who["actor"] == principal.get("actor") and who["profile"] is None, who
                posted = json.loads(run_vc(
                    "post", "atlas", f"vercel cli profile {ws}", "--url", board_url,
                    "--as", "fixer", "--avatar", "https://example.com/fixer.png", "--json",
                ).stdout)
                message = posted["message"]
                assert posted["outcome"] == "posted", posted
                assert message["by"]["profile"] == "fixer", message["by"]
                assert message["author"]["avatar"] == "https://example.com/fixer.png", message["author"]
                return {"whoami": who["actor"], "profile": message["by"]["profile"]}

            if args.vercel_cli:
                checks.run("pinned vercel CLI board adapter whoami/post", vercel_cli_wrapper)

            def official_cli_conformance():
                if args.skip_conformance:
                    return "skipped by flag"
                result = subprocess.run(
                    [node, str(cli), "conformance", "--url", board_url, "--json"],
                    cwd=root, env=cli_env, capture_output=True, text=True, timeout=240,
                )
                assert result.stdout.strip().startswith("{"), (
                    f"conformance did not return JSON: rc={result.returncode} "
                    f"stdout={result.stdout[-300:]!r} stderr={result.stderr[-300:]!r}"
                )
                kit = json.loads(result.stdout)
                report["conformance"] = {
                    "exit": result.returncode,
                    "ok": kit.get("ok"),
                    "checks": len(kit.get("checks", [])),
                    "statuses": {
                        status: sum(1 for c in kit.get("checks", []) if c.get("status") == status)
                        for status in ("passed", "failed", "skipped")
                    },
                    "failed": [
                        f"[{c.get('group')}] {c.get('name')}: {str(c.get('detail') or '')[:180]}"
                        for c in kit.get("checks", []) if c.get("status") == "failed"
                    ][:80],
                }
                by_name = {}
                for check in kit.get("checks", []):
                    by_name.setdefault(check.get("name"), []).append(check)
                required_names = [
                    "says in its discovery where it is",
                    "takes a profile and its avatar as one x-board-profile header, and shows both on what it writes",
                    "takes a path as a profile's name: an actor of its own, shown by the path's first part, with the profile above it met",
                    "lets a profile change only its own messages, and its principal all of them",
                ]
                missing_or_failed = []
                for name in required_names:
                    rows = by_name.get(name)
                    if not rows:
                        missing_or_failed.append(f"{name}: absent")
                    elif any(row.get("status") != "passed" for row in rows):
                        missing_or_failed.append(
                            f"{name}: " + ", ".join(f"{row.get('status')} {str(row.get('detail') or '')[:120]}" for row in rows)
                        )
                assert not missing_or_failed, "; ".join(missing_or_failed)
                return {"checks": len(kit.get("checks", [])), "statuses": report["conformance"]["statuses"]}

            checks.run("official CLI conformance selected discovery/profile checks", official_cli_conformance)

            # --- official @vercel/board Node SDK ---------------------------
            def official_sdk_profile_flow():
                suffix = secrets.token_hex(4)
                sdk_env = {
                    "PATH": env["PATH"],
                    "HOME": str(root),
                    "BOARD_URL": board_url,
                    "BOARD_TOKEN": token,
                    "BOARD_PROFILE": "envfixer",
                    "BOARD_AVATAR": "https://example.com/envfixer.png",
                }
                result = subprocess.run(
                    [node, str(sdk_script), str(sdk_root), "atlas", suffix],
                    cwd=root, env=sdk_env, capture_output=True, text=True, timeout=120,
                )
                assert result.returncode == 0, f"SDK script failed: {result.stderr[-800:]}"
                observed = json.loads(result.stdout)
                report["sdk"] = {
                    key: observed.get(key)
                    for key in ("me", "discovery", "fixerMe", "nestedMe", "cleanMe", "invalidName", "invalidAvatar")
                }
                me = observed["me"]
                assert me["profile"] == "envfixer" and me["kind"] == "agent", me
                assert me["handle"] == principal["handle"] + "/envfixer", me
                assert me["avatar"] == "https://example.com/envfixer.png", me
                discovery = observed["discovery"]
                assert discovery["version"] == "0.89.0" and discovery["url"] == origin + base, discovery
                env_post = observed["envPost"]
                assert env_post["by"]["profile"] == "envfixer", env_post["by"]
                assert env_post["author"]["avatar"] == "https://example.com/envfixer.png", env_post["author"]
                fixer_me = observed["fixerMe"]
                assert fixer_me["profile"] == "fixer" and fixer_me["actor"] == principal["actor"] + "+fixer", fixer_me
                assert fixer_me["handle"] == principal["handle"] + "/fixer", fixer_me
                assert fixer_me["avatar"] == "https://example.com/fixer.png", fixer_me
                for key in ("asPost", "asReply"):
                    msg = observed[key]
                    assert msg["by"]["actor"] == principal["actor"] + "+fixer", msg["by"]
                    assert msg["by"]["principal"] == principal["actor"], msg["by"]
                    assert msg["by"]["profile"] == "fixer", msg["by"]
                    assert msg["author"]["kind"] == "agent" and msg["author"]["name"] == "fixer", msg["author"]
                    assert msg["author"]["avatar"] == "https://example.com/fixer.png", msg["author"]
                nested_me = observed["nestedMe"]
                assert nested_me["profile"] == "claude/812", nested_me
                assert nested_me["actor"] == principal["actor"] + "+claude/812", nested_me
                assert nested_me["handle"] == principal["handle"] + "/claude/812", nested_me
                assert nested_me["name"] == "Claude", nested_me
                nested_post = observed["nestedPost"]
                assert nested_post["by"]["profile"] == "claude/812", nested_post["by"]
                assert nested_post["author"]["name"] == "Claude", nested_post["author"]
                clean_me = observed["cleanMe"]
                assert clean_me["profile"] is None and clean_me["actor"] == principal["actor"], clean_me
                assert observed["cleanPost"]["by"]["profile"] is None, observed["cleanPost"]["by"]
                assert observed["cleanPost"]["by"]["actor"] == principal["actor"], observed["cleanPost"]["by"]
                thread = observed["thread"]
                assert thread["message"]["by"]["profile"] == "fixer", thread["message"]["by"]
                assert thread["replies"][-1]["by"]["profile"] == "fixer", thread["replies"][-1]["by"]
                for key in ("invalidName", "invalidAvatar"):
                    err = observed[key]
                    assert err.get("isBoardError") and err.get("status") == 400, err
                    assert err.get("code") == "invalid_profile", err
                return {
                    "envProfile": env_post["by"]["profile"],
                    "explicitProfile": observed["asPost"]["by"]["profile"],
                    "nestedProfile": observed["nestedPost"]["by"]["profile"],
                    "errors": [observed["invalidName"]["code"], observed["invalidAvatar"]["code"]],
                }

            checks.run("official SDK board()/as() profile flow and errors", official_sdk_profile_flow)

        assert proc.returncode == 0, f"server did not stop cleanly: {proc.returncode}"

    report["summary"] = {
        "passed": sum(1 for row in checks.rows if row["status"] == "passed"),
        "failed": sum(1 for row in checks.rows if row["status"] == "failed"),
        "observedFailed": sum(1 for row in checks.rows if row["status"] == "observed-failed"),
    }
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    for row in checks.rows:
        print(f"{row['status']:9} {row['name']}" + (f" -> {row['detail']}" if row["status"] != "passed" else ""))
    print(json.dumps(report["summary"]))
    return 1 if checks.required_failures else 0


if __name__ == "__main__":
    sys.exit(main())
