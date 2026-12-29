#!/usr/bin/env python3
"""Replay stored exact B4/D2 PostgreSQL projections, not native recapture."""
import hashlib
import pathlib
import json
import subprocess
import sys
new, legacy = map(pathlib.Path,sys.argv[1:3])
evidence = pathlib.Path(sys.argv[3])
manifest=json.loads((evidence/"manifest.json").read_text())
for source,sha in manifest["modelFiles"].items():
    assert hashlib.sha256(pathlib.Path(source).read_bytes()).hexdigest()==sha,source
rows=json.loads((evidence/"oracle-results.json").read_text())
for row in rows:
    raw=evidence/(row["scenario"]+".jsonl")
    assert len(raw.read_text().splitlines())==row["records"]
    if row["knownModelSteps"]==0:
        assert row["scenario"]=="real-race-and-loss"
        print("F13 actual PG concurrent/race/lost response: raw evidence only; no F11 replay")
        continue
    w=json.loads((evidence/(row["scenario"]+".witness.json")).read_text())
    assert len(w["steps"])==row["knownModelSteps"]==3
    def verdict(exe,w):
        return json.loads(subprocess.check_output([exe.resolve()],input=json.dumps(w)+"\n",text=True,timeout=30))["verdict"]
    assert verdict(new,w)=="accepted"
    assert verdict(legacy,w)=="unsupported_version"
    retag=dict(w,version=1,contractC2Sha256="ada7b96d08109bcd4d306e1733839dfb3822fb81d59e6a4831b8c9371802951e")
    assert verdict(legacy,retag)=="rejected"
    print(f"F13 {row['scenario']}: exact stored PG v2 accepted; unchanged legacy and retag rejected")
assert len(rows)==3 and sum(r["records"] for r in rows)==80
