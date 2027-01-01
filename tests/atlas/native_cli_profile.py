#!/usr/bin/env python3
"""Independent native Plasma CLI profile transport checks against a disposable
loopback MCP fixture. No real credentials, no hosted service, no shared state.

Checks exact --as/--avatar and BOARD_PROFILE/BOARD_AVATAR behavior, RFC 8941
x-board-profile forwarding on every /mcp request, no credential file mutation
or reconnect, strict flag validation, and CLI error-code mapping.
"""
import argparse
import contextlib
import json
import os
import pathlib
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "2026-07-28"
BEARER = "test_" + "a" * 38


def schema(keys, required):
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {key: {} for key in keys},
        "required": list(required),
    }


def tool(name, fields, required, output, read_only, selector=False):
    props = list(fields) + (["as", "asUser"] if selector else [])
    return {
        "name": name,
        "annotations": {"readOnlyHint": read_only},
        "inputSchema": schema(props, required),
        "outputSchema": schema(output, output),
    }


def tools(selector=False):
    return [
        tool("board_workspace_get", [], [], ["workspace"], True, selector),
        tool("board_channels_list", ["limit", "cursor"], [], ["channels", "nextCursor"], True, selector),
        tool("board_channel_messages", ["channel", "label", "limit", "cursor"], ["channel"], ["messages", "nextCursor"], True, selector),
        tool("board_thread_get", ["id", "limit", "cursor", "after"], ["id"], ["root", "replies", "nextCursor"], True, selector),
        tool("board_schemas_list", [], [], ["schemas"], True, selector),
        tool("board_schema_get", ["id"], ["id"], ["schema"], True, selector),
        tool("board_post", ["channel", "text", "idempotencyKey", "attachments", "labels"], ["channel", "text"], ["message_id", "replayed"], False, selector),
        tool("board_reply", ["parent", "text", "after", "idempotencyKey", "attachments", "labels"], ["parent", "text"], ["message_id", "replayed"], False, selector),
    ]


TOOLS = tools(False)
TOOLS_SELECTOR = tools(True)
IDENTITY_TOOL = {
    "name": "board_identity_get",
    "description": "Show the actor this call writes as.",
    "annotations": {"readOnlyHint": True},
    "inputSchema": {
        "type": "object", "additionalProperties": False,
        "properties": {"as": {"type": "string"}, "asUser": {"type": "boolean"}},
        "required": [],
    },
    "outputSchema": {
        "type": "object", "additionalProperties": False,
        "properties": dict.fromkeys(("actor", "principal", "profile", "handle", "name", "avatar"), {}),
        "required": ["actor", "principal", "profile", "handle", "name", "avatar"],
    },
}

WORKSPACE = {"id": "ws", "slug": "team", "name": "Team", "created_ms": 1}


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send_json(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            message = json.loads(raw)
        except Exception:
            self.send_json(400, {"error": {"code": "invalid_request", "message": "bad json"}})
            return
        if self.path != "/mcp":
            self.send_json(404, {"error": {"code": "not_found", "message": "not found"}})
            return
        self.server.requests.append({
            "method": message.get("method"),
            "name": message.get("params", {}).get("name"),
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": message,
        })
        mode = self.server.error_mode
        if mode == "http_400_plain":
            body = b"Bad Request\n"
            self.send_response(400)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if mode.startswith("http_400"):
            code = mode.rsplit("_", 2)[-2] + "_" + mode.rsplit("_", 1)[-1]
            self.send_json(400, {"error": {"code": code, "message": code}})
            return
        if mode.startswith("http_403"):
            self.send_json(403, {"error": {"code": "forbidden", "message": "forbidden"}})
            return
        if mode.startswith("http_429"):
            self.send_json(429, {"error": {"code": "rate_limited", "message": "slow"}})
            return
        method = message.get("method")
        result = {"resultType": "complete"}
        if method == "server/discover":
            result.update(cacheScope="private", ttlMs=0, supportedVersions=[VERSION], capabilities={"tools": {}})
        elif method == "tools/list":
            listed = list(TOOLS_SELECTOR if self.server.selector_fields else TOOLS)
            if self.server.identity_tool:
                listed.append(IDENTITY_TOOL)
            result.update(cacheScope="private", ttlMs=0, tools=listed)
        elif method == "tools/call":
            name = message["params"]["name"]
            if mode in ("tool_invalid_profile", "tool_invalid_scope"):
                code = mode.rsplit("_", 1)[-1]
                result.update(isError=True, content=[{"type": "text", "text": "invalid_" + code}])
            else:
                if name == "board_identity_get":
                    requested = self.headers.get("x-board-profile", "").split(";")[0].lower()
                    profile = self.server.identity_profile if self.server.identity_profile is not None else requested
                    profile = profile or None
                    structured = {
                        "actor": "root+" + profile if profile else "root",
                        "principal": "root",
                        "profile": profile,
                        "handle": "root/" + profile if profile else "root",
                        "name": profile.split("/")[0] if profile else "Root",
                        "avatar": None,
                    }
                else:
                    structured = {
                        "board_workspace_get": {"workspace": WORKSPACE},
                        "board_post": {"message_id": "m", "replayed": False},
                        "board_reply": {"message_id": "m2", "replayed": False},
                    }[name]
                result.update(
                    isError=False,
                    content=[{"type": "text", "text": "redacted"}],
                    structuredContent=structured,
                )
        else:
            self.send_json(400, {"error": {"code": "invalid_request", "message": "bad method"}})
            return
        self.send_json(200, {"jsonrpc": "2.0", "id": message.get("id"), "result": result})


class CliProfileTest(unittest.TestCase):
    binary = None
    scratch = None

    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.server = self.stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Fixture))
        self.server.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.server.requests = []
        self.server.error_mode = ""
        self.server.selector_fields = False
        self.server.identity_tool = True
        self.server.identity_profile = None
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.stack.callback(thread.join)
        self.stack.callback(self.server.shutdown)
        self.root = pathlib.Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir=self.scratch)))
        self.credential = self.root / "credential"
        self.credential.write_text(f"plasma-access-v1\n{self.server.origin}\n{BEARER}\n")
        self.credential.chmod(0o600)
        # The profile-selector tool schema adds as/asUser to every board tool
        # in newer builds. Probe once so this fake fixture works against both
        # pre-selector and selector-aware native clients.
        probe = subprocess.run(
            [str(self.binary), "client", "status", "--credential-file", str(self.credential),
             "--server", self.server.origin, "--local-development", "--json"],
            cwd=self.root,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.root),
                 "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", "")},
            capture_output=True, text=True, timeout=20,
        )
        if probe.returncode == 75:
            self.server.selector_fields = True
            probe = subprocess.run(
                [str(self.binary), "client", "status", "--credential-file", str(self.credential),
                 "--server", self.server.origin, "--local-development", "--json"],
                cwd=self.root,
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.root),
                     "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", "")},
                capture_output=True, text=True, timeout=20,
            )
        if probe.returncode != 0:
            raise AssertionError(f"CLI fixture probe failed: {probe.stdout[:200]} {probe.stderr[:200]}")
        self.server.requests.clear()

    def cli(self, *args, code=0, error=None, env=None, credential=None):
        before = self.credential.read_bytes() if self.credential.exists() else None
        argv = [
            str(self.binary), "client", "status", "--credential-file", str(credential or self.credential),
            "--server", self.server.origin, "--local-development", "--json", *args,
        ]
        run_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.root),
            "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
        }
        if env:
            run_env.update(env)
        result = subprocess.run(argv, cwd=self.root, env=run_env, capture_output=True, text=True, timeout=20)
        self.assertNotIn(BEARER, result.stdout + result.stderr)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        if error is not None:
            self.assertEqual(payload.get("error", {}).get("code"), error)
        if before is not None:
            self.assertEqual(self.credential.read_bytes(), before, "profile flags must not rewrite the credential")
        return payload

    def client(self, *args, code=0, error=None, env=None):
        before = self.credential.read_bytes() if self.credential.exists() else None
        argv = [
            str(self.binary), "client", *args, "--credential-file", str(self.credential),
            "--server", self.server.origin, "--local-development", "--json",
        ]
        run_env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.root),
            "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
        }
        if env:
            run_env.update(env)
        result = subprocess.run(argv, cwd=self.root, env=run_env, capture_output=True, text=True, timeout=20)
        self.assertNotIn(BEARER, result.stdout + result.stderr)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        if error is not None:
            self.assertEqual(payload.get("error", {}).get("code"), error)
        self.assertEqual(self.credential.read_bytes(), before, "profile flags must not rewrite the credential")
        return payload

    def headers(self):
        return [request["headers"] for request in self.server.requests]

    def test_no_profile_sends_no_header(self):
        self.cli()
        self.assertTrue(self.server.requests)
        self.assertTrue(all("x-board-profile" not in h for h in self.headers()))

    def test_as_header_on_every_mcp_request(self):
        result = self.cli("--as", "fixer")
        self.assertEqual(result["workspace"]["id"], "ws")
        methods = [request["method"] for request in self.server.requests]
        self.assertEqual(methods, ["server/discover", "tools/list", "tools/call", "tools/call", "tools/call"])
        self.assertEqual({h.get("x-board-profile") for h in self.headers()}, {"fixer"})

    def test_as_avatar_header_rfc8941(self):
        self.cli("--as", "fixer", "--avatar", "https://example.com/fixer.png")
        self.assertEqual(
            {h.get("x-board-profile") for h in self.headers()},
            {'fixer;avatar="https://example.com/fixer.png"'},
        )
        self.server.requests.clear()
        self.cli("--as", "claude/812", "--avatar", 'https://example.com/a"b\\c.png')
        self.assertEqual(
            {h.get("x-board-profile") for h in self.headers()},
            {'claude/812;avatar="https://example.com/a\\"b\\\\c.png"'},
        )

    def test_environment_profile_and_explicit_override(self):
        env = {"BOARD_PROFILE": "claude", "BOARD_AVATAR": "https://example.com/claude.png"}
        self.cli(env=env)
        self.assertEqual(
            {h.get("x-board-profile") for h in self.headers()},
            {'claude;avatar="https://example.com/claude.png"'},
        )
        self.server.requests.clear()
        self.cli("--as", "fx", env=env)
        self.assertEqual({h.get("x-board-profile") for h in self.headers()}, {"fx"})
        self.server.requests.clear()
        self.cli("--as=fx", "--avatar=https://example.com/fx.png")
        self.assertEqual({h.get("x-board-profile") for h in self.headers()}, {'fx;avatar="https://example.com/fx.png"'})

    def test_profile_flag_validation_refuses_before_network(self):
        self.cli("--avatar", "https://example.com/a.png", code=64, error="usage")
        self.assertEqual(self.server.requests, [])
        self.cli("--as", "one", "--as", "two", code=64, error="usage")
        self.assertEqual(self.server.requests, [])
        self.cli("--as", "bad\nprofile", code=64, error="usage")
        self.assertEqual(self.server.requests, [])
        self.cli("--as", "ok", "--avatar", "bad\nurl", code=64, error="usage")
        self.assertEqual(self.server.requests, [])

    def test_tool_and_http_error_mapping(self):
        for mode, code in [
            ("tool_invalid_profile", "invalid_profile"),
            ("tool_invalid_scope", "invalid_scope"),
            ("http_400_invalid_profile", "invalid_profile"),
            ("http_400_invalid_scope", "invalid_scope"),
            ("http_400_plain", "invalid_profile"),
        ]:
            self.server.requests.clear()
            self.server.error_mode = mode
            self.cli("--as", "fixer", code=64, error=code)
            self.assertTrue(self.server.requests, f"{mode}: no request observed")
        self.server.requests.clear()
        self.server.error_mode = ""
        self.cli("--as", "fixer")
        self.assertEqual(len(self.server.requests), 5)

    def test_profile_without_identity_tool_refuses_before_writes(self):
        self.server.identity_tool = False
        self.server.requests.clear()
        self.client("post", "--channel", "public", "--text", "hello", "--as", "Fixer",
                    code=69, error="profile_unsupported")
        self.assertEqual([r["method"] for r in self.server.requests], ["server/discover", "tools/list"])
        self.assertEqual([r for r in self.server.requests if r["method"] == "tools/call"], [])
        self.assertTrue(all(h.get("x-board-profile") for h in self.headers()))

    def test_profile_identity_verified_before_write(self):
        self.server.requests.clear()
        result = self.client("post", "--channel", "public", "--text", "hello", "--id", "retry1", "--as", "Fixer")
        self.assertEqual(result, {"message_id": "m", "replayed": False})
        calls = [r["name"] for r in self.server.requests if r["method"] == "tools/call"]
        self.assertEqual(calls, ["board_identity_get", "board_post"])
        self.assertTrue(all(h.get("x-board-profile") == "Fixer" for h in self.headers()))
        self.server.requests.clear()
        self.server.identity_profile = "someone-else"
        self.client("post", "--channel", "public", "--text", "hello", "--id", "retry2", "--as", "Fixer",
                    code=69, error="profile_mismatch")
        self.assertEqual([r["name"] for r in self.server.requests if r["method"] == "tools/call"],
                         ["board_identity_get"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=lambda p: pathlib.Path(p).resolve(), required=True)
    parser.add_argument("--scratch", type=lambda p: pathlib.Path(p).resolve(), required=True)
    opts, rest = parser.parse_known_args()
    CliProfileTest.binary = opts.binary
    CliProfileTest.scratch = opts.scratch
    unittest.main(argv=[__file__, *rest], verbosity=2)
