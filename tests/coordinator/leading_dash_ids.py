#!/usr/bin/env python3
"""Leading-dash ID and option-value regression matrix for both native CLIs.

Runs the native MCP client against a loopback fake MCP server that records the
actual tools/call arguments, and checks the Board-style parser accepts the same
old IDs before failing closed at bearer-route availability. No server state.
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "2026-07-28"
BEARER = "test_" + "a" * 38
BASE = "A" * 43
FORMS = {
    "dash": "-" + "A" * 42,
    "dashdash": "--" + "A" * 41,
    "dashopt": "-state" + "A" * (43 - len("-state")),
}
FIELD_INT = {"Page", "Lease", "Epoch", "Offset", "Size", "TypingLease", "SchemaVersion"}
FIELD_BOOL = {"Flag"}
FIELD_OBJ = {"SchemaDefinition", "Labels", "Expect"}
FIELD_ARR = {"Ids", "OwnerIds", "Files", "Keys", "LabelFilters", "Needs", "Tasks"}


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def descriptors(repo):
    source = (repo / "src/mcp/tools/tools.blood").read_text()
    out = []
    for line in source.splitlines():
        m = re.match(r'\s*Spec\{name:"([^"]+)".*read:(true|false),fields:\[(.*?)\],output:\[(.*?)\]\},?\s*$', line)
        if not m:
            continue
        name, read = m.group(1), m.group(2) == "true"
        fields = re.findall(r'f\("([^"]+)",\.([A-Za-z]+),(true|false)\)', m.group(3))
        props, required = {}, []
        for fname, kind, req in fields:
            if kind in FIELD_BOOL:
                typ = "boolean"
            elif kind in FIELD_INT:
                typ = "integer"
            elif kind in FIELD_OBJ:
                typ = "object"
            elif kind in FIELD_ARR:
                typ = "array"
            elif kind == "TaskLabels":
                typ = "array"
            else:
                typ = "string"
            props[fname] = {"type": typ}
            if req == "true":
                required.append(fname)
        props["as"] = {"type": "string"}
        props["asUser"] = {"type": "boolean"}
        outputs = re.findall(r'"([^"]+)"', m.group(4))
        out_props = {}
        for key in outputs:
            if key in ("targets", "schemas", "typing", "actors", "events", "items", "tasks", "channels", "messages", "replies", "follows"):
                typ = "array"
            elif key == "claim":
                typ = ["object", "null"]
            elif key == "nextCursor":
                typ = ["string", "null"]
            elif key == "nextOffset":
                typ = ["integer", "null"]
            elif key in ("epoch", "revision", "version", "offset"):
                typ = "integer"
            elif key in ("cursor", "token", "message_id", "attachment_id", "data", "sha256", "guide", "actor", "principal", "handle", "name"):
                typ = "string"
            elif key in ("profile", "avatar"):
                typ = ["string", "null"]
            elif key in ("created", "replayed", "changed"):
                typ = "boolean"
            else:
                typ = "object"
            out_props[key] = {"type": typ}
        out.append({
            "name": name,
            "annotations": {"readOnlyHint": read},
            "inputSchema": {"type": "object", "additionalProperties": False, "properties": props, "required": required},
            "outputSchema": {"type": "object", "additionalProperties": False, "properties": out_props, "required": outputs},
        })
    assert len(out) == 51, f"expected 51 tool descriptors, got {len(out)}"
    return out


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send_json(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        method = msg["method"]
        result = {"resultType": "complete"}
        if method == "server/discover":
            result.update(cacheScope="private", ttlMs=0, supportedVersions=[VERSION], capabilities={"tools": {}})
        elif method == "tools/list":
            result.update(cacheScope="private", ttlMs=0, tools=self.server.tools)
        elif method == "tools/call":
            name = msg["params"]["name"]
            args = msg["params"]["arguments"]
            self.server.calls.append((name, args))
            if name == "board_workspace_get":
                structured = {"workspace": {"id": "ws", "slug": "team", "name": "Team", "created_ms": 1}}
                result.update(isError=False, content=[{"type": "text", "text": "ok"}], structuredContent=structured)
            elif name == "board_thread_get":
                root_id = str(args.get("id", ""))
                message = {
                    "id": root_id, "channel": "public", "thread_id": "thread", "root_id": None,
                    "reply_to_id": None, "actor_id": "actor", "on_behalf_of": None,
                    "text": "root", "deleted": False, "created_ms": 1, "revision": 1,
                    "version": 1, "reactions": [], "reactions_more": False, "attachments": [], "labels": [],
                }
                structured = {"root": message, "replies": [], "nextCursor": None}
                result.update(isError=False, content=[{"type": "text", "text": "ok"}], structuredContent=structured)
            else:
                result.update(isError=True, content=[{"type": "text", "text": "invalid_request"}])
        else:
            raise AssertionError(method)
        self.send_json({"jsonrpc": "2.0", "id": msg["id"], "result": result})


def run_client(binary, origin, credential, *args):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(credential.parent.parent), "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", "")}
    argv = [str(binary), "client", *args, "--credential-file", str(credential), "--server", origin, "--local-development", "--json"]
    op = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=20)
    try:
        payload = json.loads(op.stdout)
    except Exception:
        payload = {}
    return op.returncode, payload, op.stderr


def client_matrix(binary, repo, scratch, server):
    rows = []
    origin = server.origin
    cred = scratch / "credential"
    cred.write_text(f"plasma-access-v1\n{origin}\n{BEARER}\n")
    cred.chmod(0o600)
    proof_paths = 0

    def check(label, args, expected_tool, subset):
        server.calls.clear()
        rc, payload, err = run_client(binary, origin, cred, *args)
        calls = [c for c in server.calls]
        found = any(name == expected_tool and all(args_.get(k) == v for k, v in subset.items()) for name, args_ in calls)
        if not found:
            rows.append({"label": label, "ok": False, "rc": rc, "calls": calls[:4], "error": payload.get("error"), "stderr": err[-200:]})
            return
        rows.append({"label": label, "ok": True, "tool": expected_tool})

    # Option names and --name=value never have the exact 43-char base64url id shape.
    common = (repo / "src/cli/common.blood").read_text()
    allowed = re.search(r"let allowed:Vec<str>=\[([^\]]*)\]", common).group(1)
    globals_ = re.search(r"priv fn globals\(\)->Vec<str> \{(\[[^\]]*\])\}", common).group(1)
    client_options = set(re.findall(r'"([^"]+)"', allowed + globals_))
    meta_src = (repo / "src/cli/boardmeta.blood").read_text()
    raw = re.search(r'priv fn board_meta_json_str\(\)->str \{\s*"((?:[^"\\]|\\.)*)"', meta_src, re.S).group(1)
    meta = json.loads(json.loads('"' + raw + '"'))
    board_options = set(meta["options"].keys())
    for group, names in (("client", client_options), ("board", board_options)):
        for name in names:
            for candidate in (name, "--" + name, "=" + name):
                assert not re.fullmatch(r"[A-Za-z0-9_-]{43}", candidate), (group, name)
            assert not re.fullmatch(r"[A-Za-z0-9_-]{43}", "--" + name + "=value")
    rows.append({"label": "option names and --name=value never match id shape", "ok": True})

    for form, oid in FORMS.items():
        target = oid
        entries = [
            ("thread show", ["thread", "show", target], "board_thread_get", {"id": target}),
            ("edit", ["edit", target, "--revision", "1", "--text", "x"], "board_message_edit", {"id": target}),
            ("delete", ["delete", target, "--revision", "1"], "board_message_delete", {"id": target}),
            ("react", ["react", target, "--emoji", "eyes"], "board_react", {"id": target}),
            ("unreact", ["unreact", target, "--emoji", "eyes"], "board_unreact", {"id": target}),
            ("label", ["label", target, "--set", '{"k":"v"}'], "board_label", {"id": target}),
            ("task show", ["task", "show", target], "board_task_get", {"id": target}),
            ("task assign", ["task", "assign", target, "--assigned", target], "board_task_assign", {"id": target, "assigned": target}),
            ("task unassign", ["task", "unassign", target], "board_task_assign", {"id": target}),
            ("task needs", ["task", "needs", target, "--needs", json.dumps([target])], "board_task_needs", {"id": target, "needs": [target]}),
            ("task cancel", ["task", "cancel", target, "--reason", "x"], "board_task_cancel", {"id": target}),
            ("task unblock", ["task", "unblock", target], "board_task_unblock", {"id": target}),
            ("task reopen", ["task", "reopen", target], "board_task_reopen", {"id": target}),
            ("inbox read", ["inbox", "read", target, "--version", "1"], "board_inbox_read", {"id": target}),
            ("inbox mark", ["inbox", "mark", target, "--state", "read"], "board_inbox_mark", {"id": target}),
            ("inbox add", ["inbox", "add", target], "board_inbox_add", {"id": target}),
            ("inbox remove", ["inbox", "remove", target], "board_inbox_remove", {"id": target}),
            ("inbox snooze", ["inbox", "snooze", target, "--until", "2099-01-01T00:00:00Z"], "board_inbox_snooze", {"id": target}),
            ("inbox unsnooze", ["inbox", "unsnooze", target], "board_inbox_unsnooze", {"id": target}),
            ("wait", ["wait", target, "--after", target, "--timeout", "1"], "board_thread_get", {"id": target}),
        ]
        for label, args, tool, subset in entries:
            check(f"{form}:{label}", args, tool, subset)
        proof_paths += 1
        check(f"{form}:task claim", ["task", "claim", target, "--proof-file", str(scratch / f"claim-{proof_paths}")], "board_task_claim", {"id": target})
        for op, extra in (("renew", []), ("release", []), ("complete", []), ("fail", ["--reason", "x"]), ("block", ["--reason", "x"])):
            proof = scratch / f"proof-{form}-{op}"
            body = {
                "version": 1, "origin": origin, "credential_digest": digest("plasma-cli-lease\0" + BEARER),
                "workspace": "ws", "id": target, "token": "B" * 43, "epoch": 1, "state": "confirmed",
            }
            proof.write_text(json.dumps(body))
            proof.chmod(0o600)
            check(f"{form}:task {op}", ["task", op, target, "--proof-file", str(proof), *extra], f"board_task_{op}", {"id": target, "epoch": 1})
        output = scratch / f"download-{form}"
        check(f"{form}:file get", ["file", "get", target, "--output", str(output)], "board_attachment_download_url", {"id": target})

    # Option values with leading dash or double dash, space and inline '='.
    for form in ("dash", "dashdash"):
        val = FORMS[form]
        for sep in ("space", "equals"):
            def arg(name, v=val):
                return (name, v) if sep == "space" else (name + "=" + v,)
            entries = [
                ("re", ["search", *arg("--re")], "board_search", {"re": val}),
                ("after", ["search", "--query", "x", *arg("--after")], "board_search", {"after": val}),
                ("parent", ["reply", "--root", val, "--parent", val, "--text", "x", "--id", "reply-key"], "board_reply", {"parent": val}),
                ("root", ["reply", "--root", val, "--parent", val, "--text", "x", "--id", "reply-key"], "board_reply", {"parent": val}),
                ("needs", ["task", "list", *arg("--needs")], "board_tasks_list", {"needs": val}),
                ("id", ["post", "--channel", "public", "--text", "hi", *arg("--id")], "board_post", {"idempotencyKey": val}),
                ("for", ["task", "list", *arg("--for")], "board_tasks_list", {"for": val}),
            ]
            for opt, args, tool, subset in entries:
                check(f"{form}:{sep}:--{opt}", args, tool, subset)
            # toast root with --root/--parent/--after all exercised above; add reply --after too.
            check(f"{form}:{sep}:reply-after", ["reply", "--root", val, "--parent", val, "--text", "x", "--id", "reply-key", *arg("--after")], "board_reply", {"parent": val, "after": val})
    return rows


def board_matrix(binary, scratch):
    rows = []
    env = {
        "PATH": "/usr/bin:/bin", "HOME": str(scratch.parent),
        "BOARD_URL": "http://127.0.0.1:9/workspaces/test", "BOARD_TOKEN": "pbt_" + "x" * 40,
    }
    def accepted(label, args):
        argv = [str(binary), *args, "--url", "http://127.0.0.1:9/workspaces/test", "--json"]
        op = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=15)
        ok = op.returncode == 1 and ("bearer_routes_unavailable" in op.stderr or "Board bearer commands are not available" in op.stderr)
        rows.append({"label": "board:" + label, "ok": ok, "rc": op.returncode, "stderr": op.stderr[-200:]})

    for form, oid in FORMS.items():
        commands = [
            ["read", oid], ["reply", oid, "hi"], ["edit", oid, "hi"], ["delete", oid],
            ["react", oid, "eyes"], ["label", oid, "k=v"], ["inbox", "add", oid],
            ["inbox", "remove", oid], ["inbox", "mark", oid], ["inbox", "snooze", oid],
            ["inbox", "unsnooze", oid], ["inbox", "follow", oid], ["inbox", "unfollow", oid],
            ["tasks", "create", oid], ["tasks", "claim", oid], ["tasks", "renew", oid],
            ["tasks", "release", oid], ["tasks", "complete", oid], ["tasks", "fail", oid, "x"],
            ["tasks", "block", oid, "x"], ["tasks", "unblock", oid], ["tasks", "reopen", oid],
            ["tasks", "assign", oid, "x"], ["tasks", "needs", oid, "x"], ["tasks", "cancel", oid, "x"],
            ["tasks", "run", oid, "--", "true"], ["wait", oid],
        ]
        for command in commands:
            accepted(f"{form}:{' '.join(command[:2])}", command)
    # Exact option values for Board CLI. Short clusters -pVALUE/-eVALUE/-uVALUE
    # that are 43 base64url characters stay options outside ID slots (covered by
    # src/cli/board_tests.blood); in an ID slot an old ID wins over the cluster.
    for form in ("dash", "dashdash"):
        val = FORMS[form]
        for sep in ("space", "equals"):
            a = lambda name: ([name, val] if sep == "space" else [name + "=" + val])
            cases = [
                ("--re", ["read", "dev", *a("--re")]),
                ("--after", ["read", "dev", *a("--after")]),
                ("--needs", ["tasks", "create", "dev", "text", *a("--needs")]),
                ("--for", ["tasks", *a("--for")]),
            ]
            # tasks list may not exist on Board; only check commands accepted by parser; bparse validates options before dispatch.
            for name, args in cases:
                argv = [str(binary), *args, "--url", "http://127.0.0.1:9/workspaces/test", "--json"]
                op = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=15)
                # Parser accepted if the failure is not an option/usage parse error.
                ok = op.returncode != 2 and "Unknown option" not in op.stderr
                rows.append({"label": f"board:{form}:{sep}:{name}", "ok": ok, "rc": op.returncode, "stderr": op.stderr[-200:]})
    # Generated next commands use a shape-accepted positional; copying parses without usage failure.
    for form, oid in FORMS.items():
        for args in (["read", oid], ["wait", oid, "--after", oid]):
            argv = [str(binary), *args, "--url", "http://127.0.0.1:9/workspaces/test", "--json"]
            op = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=15)
            ok = op.returncode == 1 and "Unknown option" not in op.stderr
            rows.append({"label": f"board:copied-next:{form}:{' '.join(args[:1])}", "ok": ok, "rc": op.returncode})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=pathlib.Path, required=True)
    ap.add_argument("--repo", type=pathlib.Path, required=True)
    ap.add_argument("--scratch", type=pathlib.Path, required=True)
    ap.add_argument("--out", type=pathlib.Path)
    a = ap.parse_args()
    a.scratch.mkdir(parents=True, exist_ok=True)
    (a.scratch / "protected").mkdir(mode=0o700, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    server.origin = f"http://127.0.0.1:{server.server_port}"
    server.tools = descriptors(a.repo)
    server.calls = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        rows = client_matrix(a.binary, a.repo, a.scratch / "protected", server)
    finally:
        server.shutdown()
    rows += board_matrix(a.binary, a.scratch)
    failed = [r for r in rows if not r["ok"]]
    result = {"total": len(rows), "passed": len(rows) - len(failed), "failed": len(failed), "failures": failed[:30], "rows": rows}
    if a.out:
        a.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("total", "passed", "failed")}, sort_keys=True))
    if failed:
        print(json.dumps(failed[:10], indent=2), file=os.sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
