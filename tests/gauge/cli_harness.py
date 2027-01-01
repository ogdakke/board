#!/usr/bin/env python3
"""Shared fixture runners for Gauge independent CLI differential checks.

Runs the pinned upstream Board CLI against an actual disposable upstream
``board serve`` board and the native Plasma executable against an actual
disposable native Plasma listener. Both are driven with the same argv
(excluding the executable prefix) and equivalent fresh workspaces. Only
authentication/endpoint environment differs.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import os
import pathlib
import re
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import harness  # noqa: E402
import bench  # noqa: E402

DEFAULT_UPSTREAM_CLI = pathlib.Path("/tmp/opencode/upstream/parity-run/node_modules/@vercel/board/dist/cli.mjs")
UPSTREAM_REDIRECT = "http://127.0.0.1:38080/callback"


def wait_port(port, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"port {port} did not open")


class CommandResult:
    def __init__(self, args, returncode, stdout, stderr, duration_ms):
        self.args = list(args)
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.duration_ms = duration_ms

    def json_out(self):
        text = self.stdout.strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except Exception:
            return None

    def as_dict(self):
        return {
            "args": self.args, "exit": self.returncode,
            "stdout": self.stdout[:4000], "stderr": self.stderr[:4000],
        }


def _run(argv, cwd, env, stdin, timeout):
    start = time.monotonic()
    try:
        proc = subprocess.run(
            argv, cwd=cwd, env=env,
            input=stdin.encode() if isinstance(stdin, str) else stdin,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
        )
        code, out, err = proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as error:
        code = 124
        out = error.stdout or b""
        err = (error.stderr or b"") + b"\nTIMEOUT\n"
    return CommandResult(
        argv, code, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"),
        (time.monotonic() - start) * 1000,
    )


@contextlib.contextmanager
def upstream_board(scratch, upstream_cli=DEFAULT_UPSTREAM_CLI, timeout=30):
    scratch = pathlib.Path(scratch).resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, prefix="gauge-upstream-") as raw:
        root = pathlib.Path(raw)
        home = root / "home"
        home.mkdir()
        data = root / "board"
        port = bench.free_port()
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home),
            "BOARD_URL": f"http://127.0.0.1:{port}/api/board",
        }
        log = (root / "server.log").open("wb")
        proc = subprocess.Popen(
            ["node", str(upstream_cli), "serve", "--port", str(port), "--dir", str(data),
             "--no-inspect", "--no-open"],
            cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            start_new_session=True,
        )
        try:
            wait_port(port)
            def run(args, stdin=None, env_extra=None, timeout=timeout):
                merged = dict(env)
                if env_extra:
                    merged.update(env_extra)
                return _run(["node", str(upstream_cli), *args], root, merged, stdin, timeout)
            yield {"run": run, "base": env["BOARD_URL"], "origin": f"http://127.0.0.1:{port}",
                   "root": root, "home": home, "env": env, "port": port, "name": "upstream"}
        finally:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=5)
            log.close()


@contextlib.contextmanager
def plasma_board(binary, venv, revision, scratch, *, timeout=30, with_web=False, mcp=False):
    binary = pathlib.Path(binary).resolve()
    with harness.service(binary, venv, revision, scratch, mcp=mcp) as svc:
        issued = svc.browser.json_call("/api/tokens/issue", "POST", {
            "workspaceId": svc.workspace_id, "name": f"gauge-cli-{secrets.token_hex(4)}",
            "access": "full", "days": 1,
        })
        token = issued["token"]
        home = svc.root / "cli-home"
        home.mkdir(mode=0o700, exist_ok=True)
        base = svc.origin + svc.base
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(home),
            "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
            "BOARD_URL": base, "BOARD_TOKEN": token,
        }

        def run(args, stdin=None, env_extra=None, timeout=timeout):
            merged = dict(env)
            if env_extra:
                merged.update(env_extra)
            return _run([str(binary), *args], svc.root, merged, stdin, timeout)

        try:
            yield {"run": run, "base": base, "origin": svc.origin, "root": svc.root,
                   "home": home, "env": env, "port": svc.port, "name": "plasma",
                   "service": svc, "home_display": str(home)}
        finally:
            pass


class Normalizer:
    """Replace only dynamic IDs/times/origins and authentication identity."""
    DYNAMIC_KEYS = {
        "id", "message_id", "attachment_id", "attachmentId", "thread", "thread_id",
        "re", "replyTo", "root", "root_id", "parent", "parentId", "cursor", "nextCursor",
        "older", "next", "after", "before", "token", "proof", "schedule", "schedule_id",
        "sync", "grant", "grant_id", "credentialId", "credential_id", "owner", "by",
        "actor", "principal", "assignedBy", "needsBy", "claim", "claim_id", "source_id",
    }
    TIME_KEYS = {"createdAt", "editedAt", "updatedAt", "at", "until", "expiresAt", "occurredAt", "followed_ms", "created_ms", "deadline"}
    POSITIONAL_ID_KEYS = {"re", "replyTo", "root", "parent", "parentId", "thread"}

    def __init__(self, board):
        self.board = board
        self.id_map = {}
        self.self_actor = None
        self.self_principal = None
        self.self_handle = None
        self.self_name = None
        self.self_profile = None
        self.origin = board["origin"]
        self.base = board["base"]

    def learn_self(self, whoami):
        if not isinstance(whoami, dict):
            return
        self.self_actor = whoami.get("actor")
        self.self_principal = whoami.get("principal")
        self.self_handle = whoami.get("handle")
        self.self_name = whoami.get("name")
        self.self_profile = whoami.get("profile")

    def _id(self, value):
        key = str(value)
        if key not in self.id_map:
            self.id_map[key] = f"<ID:{len(self.id_map) + 1}>"
        return self.id_map[key]

    def _replace_self(self, value, key=None):
        if not isinstance(value, str):
            return value
        out = value
        for raw, placeholder in (
            (self.self_actor, "<SELF_ACTOR>"), (self.self_principal, "<SELF_PRINCIPAL>"),
        ):
            if raw and raw in out:
                out = out.replace(raw, placeholder)
        if key in ("actor", "principal", "owner") and out in ("<SELF_ACTOR>", "<SELF_PRINCIPAL>"):
            return "<SELF_ACTOR>"
        if key == "handle":
            if self.self_handle:
                if out == self.self_handle:
                    out = "<SELF_HANDLE>"
                elif out.startswith(self.self_handle + "/"):
                    out = "<SELF_HANDLE>" + out[len(self.self_handle):]
        if key == "name" and self.self_name and out == self.self_name:
            out = "<SELF_NAME>"
        out = out.replace(self.base, "<BOARD>").replace(self.origin, "<ORIGIN>")
        return out

    def json(self, value, key=None):
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                if k in self.TIME_KEYS:
                    out[k] = None if v is None else "<TIME>"
                    continue
                if k == "source" and isinstance(v, str):
                    out[k] = "<AUTH_SOURCE>"
                    continue
                if k == "board" and isinstance(v, str) and (v.startswith("http://") or v.startswith("https://")):
                    out[k] = "<BOARD>"
                    continue
                if k in self.DYNAMIC_KEYS and isinstance(v, str) and v:
                    if k in ("actor", "principal", "owner", "by") and (
                        v == self.self_actor or v == self.self_principal or
                        (isinstance(v, str) and (v.startswith((self.self_actor or "\0") + "+") or v.startswith((self.self_principal or "\0") + "+")))
                    ):
                        out[k] = self._replace_self(v, k)
                    elif k in ("actor", "principal", "owner", "by"):
                        out[k] = self._replace_self(v, k)
                    else:
                        out[k] = self._id(v)
                    continue
                out[k] = self.json(v, k)
            return out
        if isinstance(value, list):
            return [self.json(v, key) for v in value]
        if isinstance(value, str):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z", value):
                return "<TIME>"
            return self._replace_self(value, key)
        return value

    def text(self, text):
        if not text:
            return ""
        out = text
        out = out.replace(self.base, "<BOARD>").replace(self.origin, "<ORIGIN>")
        for raw, placeholder in (
            (self.self_actor, "<SELF_ACTOR>"), (self.self_principal, "<SELF_PRINCIPAL>"),
        ):
            if raw:
                out = out.replace(raw, placeholder)
        if self.self_handle:
            out = out.replace(self.self_handle + "/", "<SELF_HANDLE>/")
            out = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(self.self_handle) + r"(?![A-Za-z0-9_/])", "<SELF_HANDLE>", out)
        if self.self_name and len(self.self_name) >= 3:
            out = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(self.self_name) + r"(?![A-Za-z0-9_])", "<SELF_NAME>", out)
        out = re.sub(r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", "<TIME>", out)
        out = re.sub(r"\b\d+(?:\.\d+)?(?:ms|s|m|h)\b", "<DURATION>", out)
        # Message references printed as #<id>; IDs may be numeric or opaque here.
        def ref(match):
            token = match.group(1)
            if token in self.id_map:
                return "#" + self.id_map[token]
            if token.isdigit() or "-" in token or "_" in token:
                return "#<REF>"
            return match.group(0)
        out = re.sub(r"#([A-Za-z0-9_-]{1,80})", ref, out)
        return out


def substitute(args, captures):
    out = []
    for arg in args:
        value = arg
        for key, raw in captures.items():
            value = value.replace("{" + key + "}", str(raw))
        out.append(value)
    return out


def extract_revision(payload, target_id=None):
    if isinstance(payload, dict):
        for key in ("message", "task", "root"):
            value = payload.get(key)
            if isinstance(value, dict) and isinstance(value.get("revision"), int):
                if target_id is None or str(value.get("id")) == str(target_id):
                    return value["revision"]
        replies = payload.get("replies")
        if isinstance(replies, list):
            for reply in replies:
                if isinstance(reply, dict) and str(reply.get("id")) == str(target_id):
                    if isinstance(reply.get("revision"), int):
                        return reply["revision"]
        if isinstance(payload.get("revision"), int):
            return payload["revision"]
    return None


def extract_message_id(payload):
    if isinstance(payload, dict):
        if isinstance(payload.get("message_id"), str):
            return payload["message_id"]
        message = payload.get("message")
        if isinstance(message, dict) and isinstance(message.get("id"), str):
            return message["id"]
        if isinstance(message, str):
            return message
        for key in ("task", "root", "claim", "attachment"):
            value = payload.get(key)
            if isinstance(value, dict) and isinstance(value.get("id"), str):
                return value["id"]
            if isinstance(value, dict) and isinstance(value.get("message_id"), str):
                return value["message_id"]
        if isinstance(payload.get("id"), str):
            return payload["id"]
    return None
