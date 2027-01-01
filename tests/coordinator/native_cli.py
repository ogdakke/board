#!/usr/bin/env python3
"""Exercise the shipped Plasma command over a disposable loopback HTTP socket."""
import argparse
import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest

VERSION = "2026-07-28"
BEARER = "test_" + "a" * 38
TICKET = "t" * 64
PAYLOAD = b"\x00\xa0Plasma attachment\xff" * 150_000
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()
ATTACHMENT = {"id": "test-attachment", "name": "sample.bin", "type": "application/octet-stream", "size": len(PAYLOAD)}


FIELD_TYPES = {
    "channel": "string", "label": "string", "limit": "integer", "cursor": "string",
    "id": "string", "prefix": "string", "name": "string", "version": "integer",
    "description": "string", "schema": "object", "text": "string",
    "idempotencyKey": "string", "attachments": "array", "labels": "object",
    "parent": "string", "after": "string", "mediaType": "string", "size": "integer",
    "sha256": "string",
}
OUTPUT_TYPES = {
    "workspace": "object", "channels": "array", "nextCursor": ["string", "null"],
    "messages": "array", "root": "object", "replies": "array", "actors": "array",
    "follows": "array", "task": "object", "schemas": "array", "schema": "object",
    "created": "boolean", "message_id": "string", "replayed": "boolean",
    "attachment_id": "string", "transfer": "object", "attachment": "object",
    "sha256": "string",
}


def tool(name, fields, required, output, read_only, selector=False):
    def schema(keys, needed, types):
        return {
            "type": "object",
            "additionalProperties": False,
            "properties": {key: {"type": types[key]} for key in keys},
            "required": needed,
        }

    input_fields = list(fields) + (["as", "asUser"] if selector else [])
    input_types = {**FIELD_TYPES, "as": "string", "asUser": "boolean"}
    return {
        "name": name,
        "annotations": {"readOnlyHint": read_only},
        "inputSchema": schema(input_fields, required, input_types),
        "outputSchema": schema(output, output, OUTPUT_TYPES),
    }


def make_tools(selector=False):
    return [
        tool("board_workspace_get", [], [], ["workspace"], True, selector),
        tool("board_channels_list", ["limit", "cursor"], [], ["channels", "nextCursor"], True, selector),
        tool("board_channel_messages", ["channel", "label", "limit", "cursor"], ["channel"], ["messages", "nextCursor"], True, selector),
        tool("board_thread_get", ["id", "limit", "cursor", "after"], ["id"], ["root", "replies", "nextCursor"], True, selector),
        tool("board_actors_list", ["channel", "prefix", "limit", "cursor"], ["channel"], ["actors", "nextCursor"], True, selector),
        tool("board_follows_list", ["limit", "cursor"], [], ["follows", "nextCursor"], True, selector),
        tool("board_task_get", ["id"], ["id"], ["task"], True, selector),
        tool("board_schemas_list", [], [], ["schemas"], True, selector),
        tool("board_schema_get", ["id"], ["id"], ["schema"], True, selector),
        tool("board_schema_create", ["name", "version", "description", "schema"], ["name", "version", "schema"], ["schema", "created"], False, selector),
        tool("board_post", ["channel", "text", "idempotencyKey", "attachments", "labels"], ["channel", "text"], ["message_id", "replayed"], False, selector),
        tool("board_reply", ["parent", "text", "after", "idempotencyKey", "attachments", "labels"], ["parent", "text"], ["message_id", "replayed"], False, selector),
        tool("board_attachment_upload_url", ["channel", "name", "mediaType", "size", "sha256"], ["channel", "name", "size", "sha256"], ["attachment_id", "transfer"], False, selector),
        tool("board_attachment_download_url", ["id"], ["id"], ["attachment", "sha256", "transfer"], True, selector),
    ]


TOOLS = make_tools(False)
TOOLS_SELECTOR = make_tools(True)


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, code, body=b"", media="application/json", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def json(self, data):
        self.send(200, json.dumps(data).encode())

    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        method = message["method"]
        self.server.requests.append((method, message["params"]))
        assert self.path == "/mcp"
        assert self.headers["Authorization"] == f"Bearer {BEARER}"
        assert self.headers["Mcp-Protocol-Version"] == VERSION
        assert self.headers["Mcp-Method"] == method
        assert message["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"] == VERSION
        if self.server.status is not None:
            self.send(self.server.status, b"private diagnostic", headers={"Location": self.server.origin + "/redirect", "Retry-After": "60"})
            return
        result = {"resultType": "complete"}
        if method == "server/discover":
            result.update(cacheScope="private", ttlMs=0, supportedVersions=[VERSION], capabilities={"tools": {}})
        elif method == "tools/list":
            result.update(cacheScope="private", ttlMs=0, tools=self.server.tools)
        else:
            assert method == "tools/call"
            name = message["params"]["name"]
            assert self.headers["Mcp-Name"] == name
            verb = "PUT" if name.endswith("upload_url") else "GET"
            transfer = {
                "method": verb, "url": self.server.origin + self.server.transfer_path,
                "headers": {"X-Board-Transfer": TICKET}, "expires_ms": 1,
            }
            schema = {
                "id": "test-block@1", "name": "test-block", "version": 1,
                "description": None, "schema": {"type": "object"},
                "builtIn": False, "by": "actor", "at": "2027-01-01T12:00:00.000Z",
            }
            task = {
                "id": "test-task", "channel": "public", "channel_id": "channel",
                "owner": "owner", "by": "actor", "assigned": "agent",
                "assigned_by": "assigner", "needs_by": None, "needs": [],
                "state": "ready", "epoch": 0, "claim": None, "blocked": None,
                "result": None, "reason": None, "version": 1, "revision": 1,
                "created_ms": 1, "text": "Test task",
            }
            attachment = dict(ATTACHMENT, id=message["params"]["arguments"].get("id", ATTACHMENT["id"]))
            structured = {
                "board_task_get": {"task": task},
                "board_actors_list": {
                    "actors": [{"id": "agent", "kind": "agent", "handle": "agent", "name": "Agent"}],
                    "nextCursor": None,
                },
                "board_follows_list": {
                    "follows": [{"kind": "channel", "channel": "public", "thread": None, "followed_ms": 1, "by": "agent"}],
                    "nextCursor": None,
                },
                "board_schemas_list": {"schemas": [schema]},
                "board_schema_get": {"schema": schema},
                "board_schema_create": {"schema": schema, "created": True},
                "board_workspace_get": {"workspace": {"id": "ws", "slug": "team", "name": "Team", "created_ms": 1}},
                "board_post": {"message_id": "m", "replayed": False},
                "board_attachment_upload_url": {"attachment_id": ATTACHMENT["id"], "transfer": transfer},
                "board_attachment_download_url": {"attachment": attachment, "sha256": DIGEST, "transfer": transfer},
            }[name]
            result.update(isError=False, content=[{"type": "text", "text": "redacted"}], structuredContent=structured)
        self.json({"jsonrpc": "2.0", "id": message["id"], "result": result})

    def receive_transfer(self):
        assert self.path == "/mcp/files"
        assert self.headers.get("Authorization") is None
        assert self.headers["X-Board-Transfer"] == TICKET
        self.server.transfers += 1

    def do_PUT(self):
        self.receive_transfer()
        assert self.rfile.read(int(self.headers["Content-Length"])) == PAYLOAD
        self.json(ATTACHMENT)

    def do_GET(self):
        self.receive_transfer()
        self.send(200, self.server.download, "application/octet-stream")


class CliTest(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.server = self.stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Fixture))
        self.server.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.server.requests = []
        self.server.tools = TOOLS
        self.server.transfers = 0
        self.server.transfer_path = "/mcp/files"
        self.server.download = PAYLOAD
        self.server.status = None
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.stack.callback(thread.join)
        self.stack.callback(self.server.shutdown)
        # A protected file cannot be rooted below a writable ancestor such as /tmp.
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir=self.scratch)))
        self.credential = self.root / "credential"
        self.credential.write_text(f"plasma-access-v1\n{self.server.origin}\n{BEARER}\n")
        self.credential.chmod(0o600)
        # Newer CLI builds advertise optional as/asUser on every board tool.
        # Probe once so this fixture works against both schema generations.
        probe = self._raw_cli("status")
        if probe.returncode == 75:
            self.server.tools = TOOLS_SELECTOR
            probe = self._raw_cli("status")
        if probe.returncode != 0:
            raise AssertionError(f"CLI fixture probe failed: {probe.stdout[:200]} {probe.stderr[:200]}")
        self.server.requests.clear()
        self.server.transfers = 0

    def _raw_cli(self, *args, credential=None):
        return subprocess.run(
            [self.binary, "client", *args, "--credential-file", credential or self.credential,
             "--server", self.server.origin, "--local-development", "--json"],
            env={"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", "")},
            capture_output=True, timeout=15, text=True,
        )

    def cli(self, *args, code=0, error=None, credential=None):
        result = subprocess.run(
            [self.binary, "client", *args, "--credential-file", credential or self.credential,
             "--server", self.server.origin, "--local-development", "--json"],
            env={"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", "")},
            capture_output=True, timeout=15, text=True,
        )
        self.assertNotIn(BEARER, result.stdout + result.stderr)
        self.assertNotIn(TICKET, result.stdout + result.stderr)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        if error is not None:
            self.assertEqual(payload["error"]["code"], error)
        return payload

    def test_status_and_keyed_post(self):
        self.assertEqual(self.cli("status")["workspace"]["id"], "ws")
        self.assertEqual(self.cli("post", "--channel", "public", "--text", "--server", "--id", "retry"), {
            "message_id": "m", "replayed": False,
        })
        self.assertEqual(self.server.requests[-1][1]["arguments"], {
            "channel": "public", "text": "--server", "idempotencyKey": "retry",
        })

    def test_leading_dash_ids_follow_board_flag_rules(self):
        self.cli("task", "show", "-x", code=64, error="usage")
        self.cli("task", "show", "--unknown", code=64, error="usage")
        old_id = "-" + "a" * 42
        self.cli("task", "show", old_id)
        self.assertEqual(self.server.requests[-1][1]["arguments"], {"id": old_id})
        self.cli("task", "show", "--" + "a" * 41)
        self.assertEqual(self.server.requests[-1][1]["arguments"], {"id": "--" + "a" * 41})
        # `--` ends options, so global options must precede it.
        dash = subprocess.run(
            [self.binary, "client", "--credential-file", str(self.credential),
             "--server", self.server.origin, "--local-development", "--json",
             "task", "show", "--", "-test-task"],
            env={"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", "")},
            capture_output=True, timeout=15, text=True,
        )
        self.assertEqual(dash.returncode, 0, dash.stdout + dash.stderr)
        self.assertEqual(self.server.requests[-1][1]["arguments"], {"id": "-test-task"})
        output = self.root / "dash-download"
        self.cli("file", "get", old_id, "--output", output)
        self.assertEqual(output.read_bytes(), PAYLOAD)

    def test_task_read_with_assignment_attribution(self):
        task = self.cli("task", "show", "test-task")["task"]
        self.assertEqual(task["assigned_by"], "assigner")
        self.assertIsNone(task["needs_by"])
        self.assertNotIn("token", task)

    def test_actor_and_follow_projections(self):
        actors = self.cli("actor", "list", "--channel", "public")["actors"]
        self.assertEqual(actors[0]["handle"], "agent")
        self.assertEqual(self.cli("follows")["follows"][0]["by"], actors[0]["id"])

    def test_schema_commands(self):
        definition = self.root / "schema.json"
        definition.write_text('{"type":"object"}')
        result = self.cli("schemas", "create", "test-block@1", "--schema", f"@{definition}")
        self.assertTrue(result["created"])
        self.assertEqual(self.server.requests[-1][1]["arguments"], {
            "name": "test-block", "version": 1, "schema": {"type": "object"},
        })
        self.assertEqual(self.cli("schemas")["schemas"], [result["schema"]])
        self.assertEqual(self.cli("schemas", "inspect", "test-block@1")["schema"], result["schema"])
        self.cli("schemas", "inspect", "test-block@0", code=64, error="usage")

    def test_unsafe_credential_and_redirect(self):
        symlink = self.root / "symlink"
        symlink.symlink_to(self.credential)
        self.cli("status", code=78, error="invalid_config", credential=symlink)
        self.assertEqual(self.server.requests, [])
        self.server.status = 302
        self.assertNotIn("private diagnostic", str(self.cli("status", code=75, error="redirect_refused")))
        self.assertEqual(len(self.server.requests), 1)
        self.server.status = 429
        self.assertIn("60 seconds", self.cli("status", code=75, error="rate_limited")["error"]["message"])

    def test_ticket_only_transfer_and_verified_download(self):
        source = self.root / "sample.bin"
        source.write_bytes(PAYLOAD)
        self.assertEqual(self.cli("file", "upload", source, "--channel", "public")["attachment"], ATTACHMENT)
        self.assertEqual(self.server.requests[-1][1]["arguments"]["sha256"], DIGEST)
        output = self.root / "download"
        self.server.transfer_path = "/other"
        self.cli("file", "get", ATTACHMENT["id"], "--output", output, code=75, error="protocol")
        self.assertEqual(self.server.transfers, 1)
        self.server.transfer_path = "/mcp/files"
        self.server.download = PAYLOAD[:-1] + b"\x01"
        self.cli("file", "get", ATTACHMENT["id"], "--output", output, code=75, error="protocol")
        self.assertFalse(output.exists())
        self.server.download = PAYLOAD
        self.cli("file", "get", ATTACHMENT["id"], "--output", output)
        self.assertEqual(output.read_bytes(), PAYLOAD)
        self.cli("file", "get", ATTACHMENT["id"], "--output", output, code=64, error="output_exists")
        self.assertEqual(self.server.transfers, 3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=lambda p: Path(p).resolve(), required=True)
    parser.add_argument("--scratch", type=lambda p: Path(p).resolve(), required=True)
    opts, rest = parser.parse_known_args()
    CliTest.binary, CliTest.scratch = opts.binary, opts.scratch
    unittest.main(argv=[__file__, *rest])
