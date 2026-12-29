#!/usr/bin/env python3
"""Additional raw parser checks against patched JSON boundary only."""
import hashlib
import json
import pathlib
import subprocess
import sys

binary=pathlib.Path(sys.argv[1]).resolve()
w=dict(version=2,rule='nonShortening',contractC2Sha256='fd27cd38d604e4a3d22774c2a5e38cda45868d58b404db93765f206245fe3232',kind='sealed-expiry-disposition',records=[])
s=dict(workspace=1,task=1,status='ready',epoch=0,claim=None,assigned=None,workers=[],managers=[],deleters=[],lastWall=1)
w.update(initial=s,finalReadback=s)
raw=json.dumps(w)
def keynum(n): return raw.replace('"workspace": 1','"workspace": '+str(n))
cases=[
 ('empty-valid-records','accepted',raw),
 ('128digit-natural','accepted',keynum(10**127)),
 ('129digit-natural','invalid_json',keynum(10**128)),
 ('enormous-exponent','invalid_json',raw.replace('"version": 2','"version": 2e999999999999999999999999999999999',1)),
 ('small-exponent','invalid_json',raw.replace('"version": 2','"version": 2e0',1)),
 ('fraction','invalid_json',raw.replace('"version": 2','"version": 2.0',1)),
 ('negative-zero','invalid_json',raw.replace('"epoch": 0','"epoch": -0',1)),
 ('leading-zero','invalid_json',raw.replace('"version": 2','"version": 02',1)),
 ('nesting-127','unsupported_or_invalid_schema','['*127+'0'+']'*127),
 ('nesting-129','invalid_json','['*129+'0'+']'*129),
 ('escaped-spellings-same-object','invalid_json',raw.replace('"version": 2','"\\u0076\\u0065rsion": 999, "version": 2',1)),
 ('separate-objects-identical-key','accepted',raw),
]
p=subprocess.run([str(binary)],input=''.join(x[2]+'\n' for x in cases),text=True,capture_output=True,timeout=30)
assert p.returncode==0,(p.returncode,p.stderr)
out=[json.loads(line)['verdict'] for line in p.stdout.splitlines()]
assert len(out)==len(cases)
rs=[dict(name=n,expected=e,observed=a,pass_=e==a) for (n,e,_),a in zip(cases,out)]
print(json.dumps(dict(binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),passed=sum(r['pass_'] for r in rs),total=len(rs),cases=rs),indent=2))
if not all(r['pass_'] for r in rs): sys.exit(1)
