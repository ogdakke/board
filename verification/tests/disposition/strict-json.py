#!/usr/bin/env python3
"""Wire parser regression check across all versioned witness executables."""
import json
import pathlib
import subprocess
import sys
legacy, known, disposition = (pathlib.Path(p) for p in sys.argv[1:4])
inputs = [
    (legacy,json.loads(pathlib.Path("tests/f10/witnesses.jsonl").read_text().splitlines()[0])),
    (known,dict(json.loads(pathlib.Path("evidence/f16/expiry-amendment-corpus.jsonl").read_text().splitlines()[0])["witness"],version=2)),
    (disposition,json.loads(pathlib.Path("tests/disposition/witnesses.jsonl").read_text().splitlines()[0])["witness"])
]
# Legacy fixture file may wrap expected witness; keep exact schema.
for binary,w in inputs:
    if "witness" in w:
        w=w["witness"]
    valid=json.dumps(w,separators=(",",":"))
    payloads=[
        ('baseline',valid,'accepted'),
        ('same-value duplicate root','{"version":'+str(w["version"])+','+valid[1:],'invalid_json'),
        ('conflicting duplicate root','{"version":999,'+valid[1:],'invalid_json'),
        ('escaped duplicate root','{"\\u0076ersion":999,'+valid[1:],'invalid_json'),
        ('nested duplicate status',valid.replace('"status":','"status":"deleted","status":',1),'invalid_json'),
        ('huge exponent',valid.replace('"version":'+str(w["version"]),'"version":1e999999999',1),'invalid_json'),
        ('depth bound','['*130+'null'+']'*130,'invalid_json'),
        ('legitimate escaped field',valid.replace('"version":','"\\u0076ersion":',1),'accepted'),
        ('outside schema fraction',valid.replace('"version":'+str(w["version"]),'"version":'+str(w["version"])+'.0',1),'invalid_json'),
    ]
    got=subprocess.check_output([binary.resolve()],input="".join(p+"\n" for _,p,_ in payloads),text=True,timeout=30)
    actual=[json.loads(line)["verdict"] for line in got.splitlines()]
    assert len(actual)==len(payloads)
    for (name,_,expected),a in zip(payloads,actual):
        print(f"{binary.name}: {name} {a}")
        assert a==expected,(binary.name,name,expected,a)
print("Strict witness decoder: 27/27 cross-version controls passed")
