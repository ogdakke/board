"""Feed exact C6 fixtures through the native M1 dispatcher, not a Python model."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument("driver", type=Path)
parser.add_argument("wire", type=Path)
parser.add_argument("--schema-dir", type=Path, help="directory containing exact pinned core.json, events.json, skills.json (C6 verify.py --save-schema-dir)")
opts = parser.parse_args()
fixtures = json.loads(opts.wire.read_text())
schemas = {}
if opts.schema_dir:
    from jsonschema import Draft202012Validator, FormatChecker
    expected = {
        "core": "5f1f428cc8902fd3c3ecacf35dba3c1befe968a37767cc5e25d035764981f039",
        "events": "9ddab07ffa16820170ba750fb535de99404aba9798959c7ae70bb43a4f017a68",
        "skills": "75895cdbf0044e8286212326122b0daf731b99904b99972e449836777b7dbc57",
    }
    for k, digest in expected.items():
        data = (opts.schema_dir / f"{k}.json").read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, k
        schemas[k] = json.loads(data)["$defs"]

def compact(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)

def invoke(mode, visibility, request, *args):
    out = subprocess.run(
        [str(opts.driver), mode, visibility, compact(request), *args],
        check=True, text=True, capture_output=True, timeout=5,
    )
    assert not out.stderr, out.stderr
    return out.stdout.splitlines()

def validate_entry(entry, actual):
    expected = entry["message"]
    assert actual == expected, (entry["definition"], actual, expected)
    if schemas:
        kind, name = entry["schema"], entry["definition"]
        schema = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$defs": schemas[kind],
            "$ref": f"#/$defs/{name}",
        }
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(actual)

valid = [entry for entry in fixtures if not entry.get("invalid", False)]
requests = {x["message"]["id"]: x for x in valid if "method" in x["message"] and "id" in x["message"]}
responses = {x["message"]["id"]: x for x in valid if "result" in x["message"]}
count = 0
checked_results = 0
for rid, request in requests.items():
    msg = request["message"]
    first, body = invoke("route", "full", msg)
    if msg["method"] == "server/discover":
        assert first == "200"
        validate_entry(responses[rid], json.loads(body))
        checked_results += 1
        empty = json.loads(invoke("route", "empty", msg)[1])
        assert empty["result"]["capabilities"] == {}
        partial = json.loads(invoke("route", "partial", msg)[1])
        assert partial["result"]["capabilities"] == {"tools": {}}
    else:
        assert first == "invoke" and json.loads(body) == msg["method"]
        assert rid in responses
        response = responses[rid]
        status, body = invoke("complete", "full", msg, compact(response["message"]["result"]))
        assert status == "200"
        validate_entry(response, json.loads(body))
        checked_results += 1
    count += 1

stream = next(x["message"] for x in requests.values() if x["message"]["method"] == "events/stream")
notification_count = 0
for entry in valid:
    msg = entry["message"]
    if msg.get("method", "").startswith("notifications/events/"):
        frame, = invoke("notify", "full", stream, msg["method"], compact(msg["params"]))
        validate_entry(entry, json.loads(frame))
        notification_count += 1

for entry in fixtures:
    if entry.get("invalid") and "method" in entry["message"] and "id" in entry["message"]:
        status, body = invoke("route", "full", entry["message"])
        assert status == "400"
        assert json.loads(body)["error"]["code"] in (-32600, -32602)
        count += 1

assert count > 9 and checked_results >= 8 and notification_count >= 4
print(f"PASS: {count} C6 requests, {checked_results} exact result envelopes, {notification_count} exact stream frames; schema check={'pinned' if schemas else 'not requested'}")
