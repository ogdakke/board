"""Validate actual in-memory native responses against hashed C6 core schema."""
import hashlib,json,sys
from pathlib import Path
from jsonschema import Draft202012Validator
data=Path(sys.argv[1]).read_bytes()
assert hashlib.sha256(data).hexdigest()=="5f1f428cc8902fd3c3ecacf35dba3c1befe968a37767cc5e25d035764981f039"
defs=json.loads(data)["$defs"]
catalog={}
for definition,value,name in json.load(sys.stdin):
    Draft202012Validator({"$schema":"https://json-schema.org/draft/2020-12/schema","$defs":defs,"$ref":"#/$defs/"+definition}).validate(value)
    if definition=="ListToolsResultResponse":
        for t in value["result"]["tools"]:
            Draft202012Validator.check_schema(t["inputSchema"])
            Draft202012Validator.check_schema(t["outputSchema"])
            catalog[t["name"]]=t["outputSchema"]
    if definition=="CallToolResultResponse" and not value["result"].get("isError",False) and name in catalog:
        Draft202012Validator(catalog[name]).validate(value["result"]["structuredContent"])
