#!/usr/bin/env python3
"""Replay exact stored sealed-expiry observed witnesses; not native recapture."""
import hashlib
import json
import pathlib
import subprocess
import sys
new, legacy = map(pathlib.Path, sys.argv[1:3])
evidence = pathlib.Path(sys.argv[3])
manifest = json.loads((evidence/"manifest.json").read_text())
for source, sha in manifest["modelFiles"].items():
    assert hashlib.sha256(pathlib.Path(source).read_bytes()).hexdigest() == sha, source
rows = json.loads((evidence/"oracle-results.json").read_text())
for r in rows:
    raw = evidence/(r["scenario"]+".jsonl")
    assert len(raw.read_text().splitlines()) == r["records"]
    w = json.loads((evidence/(r["scenario"]+".witness.json")).read_text())
    assert len(w["steps"]) == r["knownModelSteps"]
    def verdict(exe, witness):
        result = subprocess.check_output([exe.resolve()],input=json.dumps(witness)+"\n",text=True,timeout=30)
        return json.loads(result)["verdict"]
    assert verdict(new,w) == "accepted"
    assert verdict(legacy,w) == "unsupported_version"
    old = dict(w,version=1,contractC2Sha256="ada7b96d08109bcd4d306e1733839dfb3822fb81d59e6a4831b8c9371802951e")
    assert verdict(legacy,old) == "rejected"
    print(f"F12 {r['scenario']}: exact stored v2 accepted; unchanged legacy and counterfactual retag rejected")
assert len(rows) == 2
