#!/usr/bin/env python3
"""Check integration of shared parser in each deployed checker entry point.
Uses existing accepted captures only as a base for raw duplicate mutations."""
import hashlib
import json
import pathlib
import subprocess
import sys
base=pathlib.Path(sys.argv[1]).resolve()
cases=[('lease-replay','evidence/f12/actual-single-claim.witness.json'),
       ('sealed-lease-replay','evidence/f12-sealed/sealed-expiry.witness.json'),
       ('disposition-replay','evidence/f12-sealed/sealed-expiry.disposition.witness.json')]
results=[]
for tool,witness in cases:
 b=base/'.lake/build/bin'/tool
 path=base/witness
 raw=json.dumps(json.loads(path.read_text()))
 v=json.loads(raw)['version']
 marker=f'"version": {v}'
 altered=raw.replace(marker,f'"version": 999, {marker}',1)
 escaped=raw.replace(marker,f'"\\u0076ersion": 999, {marker}',1)
 nested=raw.replace('"workspace": 1','"workspace": 999, "workspace": 1',1)
 assert altered!=raw and escaped!=raw and nested!=raw
 xs=[raw,altered,escaped,nested]
 p=subprocess.run([str(b)],input=''.join(x+'\n' for x in xs),text=True,capture_output=True,timeout=30)
 assert p.returncode==0
 actual=[json.loads(line)['verdict'] for line in p.stdout.splitlines()]
 ok=len(actual)==4 and actual[0]=='accepted' and all(v!='accepted' for v in actual[1:])
 results.append(dict(executable=tool,binary_sha256=hashlib.sha256(b.read_bytes()).hexdigest(),
                     witness=witness,witness_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                     observed=actual,pass_=ok))
print(json.dumps(results,indent=2))
if not all(r['pass_'] for r in results): sys.exit(1)
