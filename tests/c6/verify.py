"""Structural fixtures only. No Board server or vendor-client conformance claim."""
from __future__ import annotations
import argparse
import base64
import hashlib
import json
import re
from pathlib import Path
import urllib.request
from jsonschema import Draft202012Validator, FormatChecker, ValidationError

ROOT = Path(__file__).parent
PINS = json.loads((ROOT / "pins.json").read_text())
parser = argparse.ArgumentParser()
parser.add_argument("--schema-dir", type=Path, help="directory with core.json/events.json/skills.json and upstream example files")
parser.add_argument("--save-schema-dir", type=Path)
opts = parser.parse_args()
if opts.save_schema_dir:
    opts.save_schema_dir.mkdir(parents=True, exist_ok=True)

def pinned_bytes(kind, path, filename):
    if opts.schema_dir:
        return (opts.schema_dir / filename).read_bytes()
    pin = PINS[kind]
    url = f'https://raw.githubusercontent.com/{pin["repository"]}/{pin["revision"]}/{path}'
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = resp.read(16 * 1024 * 1024 + 1)
    assert len(data) <= 16 * 1024 * 1024
    if opts.save_schema_dir:
        (opts.save_schema_dir / filename).write_bytes(data)
    return data

SCHEMAS = {}
for kind, pin in PINS.items():
    data = pinned_bytes(kind, pin["path"], kind + ".json")
    assert hashlib.sha256(data).hexdigest() == pin["sha256"], kind
    SCHEMAS[kind] = json.loads(data)
    print(f"pinned {kind}: {pin['revision']}")

count = 0

def check(kind, definition, value, *, invalid=False):
    global count
    schema = {"$schema":"https://json-schema.org/draft/2020-12/schema",
              "$defs":SCHEMAS[kind]["$defs"], "$ref":"#/$defs/" + definition}
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    if invalid:
        try:
            validator.validate(value)
        except ValidationError:
            pass
        else:
            raise AssertionError(f"invalid {kind}/{definition} unexpectedly validated")
    else:
        validator.validate(value)
    count += 1

# Actual checked examples from the pinned core reference, not Board responses.
for definition, file in [
    ("DiscoverRequest", "server-discover-request.json"),
    ("DiscoverResultResponse", "discover-result-response.json"),
    ("HeaderMismatchError", "header-mismatch.json"),
    ("UnsupportedProtocolVersionError", "unsupported-version.json"),
    ("ListToolsRequest", "list-tools-request.json"),
    ("ReadResourceResultResponse", "read-resource-result-response-with-ttl.json")
]:
    path = f"schema/2026-07-28/examples/{definition}/{file}"
    data = pinned_bytes("core",path, f"upstream-{file}")
    check("core",definition,json.loads(data))

# Normative extension wire examples, extracted from pinned prose (not guesses).
events_doc = pinned_bytes("events", "specification/beta/events/events.mdx", "upstream-events.mdx").decode()
seen = set()
defs = {
    "notifications/events/active":"EventsActiveNotification",
    "notifications/events/event":"EventNotification",
    "notifications/events/error":"EventsErrorNotification",
    "notifications/events/terminated":"EventsTerminatedNotification",
    "notifications/events/heartbeat":"EventsHeartbeatNotification",
}
for line in events_doc.splitlines() + re.findall(r"\x60(\{[^\n]*?\})\x60", events_doc):
    if not line.startswith('{'):
        continue
    try:
        msg = json.loads(line)
    except json.JSONDecodeError:
        continue
    method = msg.get("method")
    if method in defs and method not in seen:
        check("events", defs[method], msg)
        seen.add(method)
assert seen == set(defs), "upstream event example set changed"

skills_doc = pinned_bytes("skills", "specification/beta/skills.mdx", "upstream-skills.mdx").decode()
seen = set()
for block in re.findall(r"^\`\`\`json\s*\n(.*?)^\`\`\`$", skills_doc, re.MULTILINE | re.DOTALL):
    try:
        msg = json.loads(block)
    except json.JSONDecodeError:
        continue
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        continue
    definition = {"skills/list":"ListSkillsRequest", "skills/get":"GetSkillRequest"}.get(msg.get("method"))
    if not definition and isinstance(msg.get("result"),dict):
        result = msg["result"]
        if "skills" in result: definition = "ListSkillsResultResponse"
        elif "skill" in result: definition = "GetSkillResultResponse"
    if definition and definition not in seen:
        check("skills", definition, msg)
        seen.add(definition)
assert seen == {"ListSkillsRequest","GetSkillRequest","ListSkillsResultResponse","GetSkillResultResponse"}, seen

fixtures = json.loads((ROOT / "wire.json").read_text())
for item in fixtures:
    check(item["schema"], item["definition"], item["message"], invalid=item.get("invalid",False))

# Ensure sample HTTP headers mirror body (JSON Schema can't test transport).
for item in fixtures:
    if "headers" not in item:
        continue
    h, m = item["headers"], item["message"]
    assert h["Mcp-Method"] == m["method"]
    assert h["MCP-Protocol-Version"] == m["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"]
    assert h["Accept"] == "application/json, text/event-stream"
    if m["method"] in ("tools/call","resources/read","prompts/get","events/poll","events/stream"):
        assert h["Mcp-Name"] == (m["params"].get("name") or m["params"]["uri"])
    compact = json.dumps(m, separators=(",", ":"), ensure_ascii=False)
    assert "\n" not in compact and json.loads(compact) == m

# Digest verification over actual packaged raw fixture bytes and text/blob roundtrip.
manifest = next(x["message"]["result"]["skill"] for x in fixtures if x["definition"] == "GetSkillResultResponse")
resources = {r["uri"]:r for r in manifest["resources"]}
for item in fixtures:
    if item["definition"] != "ReadResourceResultResponse" or item["schema"] != "skills":
        continue
    for result in item["message"]["result"]["contents"]:
        name = result["uri"].split("/")[-1]
        on_disk = (ROOT / "skill-fixture" / name).read_bytes()
        wire = result["text"].encode() if "text" in result else base64.b64decode(result["blob"], validate=True)
        assert on_disk == wire
        r = resources[result["uri"]]
        assert r["size"] == len(wire)
        assert r["digest"] == "sha256:"+hashlib.sha256(wire).hexdigest()
        assert r["digest"] != "sha256:"+hashlib.sha256(wire + b"x").hexdigest()
print(f"PASS: {count} schema assertions, request header/framing and skill byte integrity checks")
