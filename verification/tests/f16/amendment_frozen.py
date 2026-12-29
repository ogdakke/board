#!/usr/bin/env python3
"""Check independently authored known-commit corpus against frozen F10 v2.
Version field alone is changed to match v2 schema. Preserve original corpus.
"""
from run import *
p=pathlib.Path(sys.argv[1]).resolve(); legacy=pathlib.Path(sys.argv[2]).resolve(); out=pathlib.Path(sys.argv[3])
cs=[json.loads(line) for line in (out/"expiry-amendment-corpus.jsonl").read_text().splitlines()]
v2=[dict(name=c["name"],expected=c["newOracleExpected"],witness=dict(c["witness"],version=2)) for c in cs]
good=v2[0]["witness"]
v2 += [dict(name="wrong-version",expected="unsupported_version",witness=dict(good,version=1)),
       dict(name="wrong-renew-rule",expected="contract_mismatch",witness=dict(good,rule="reset")),
       dict(name="legacy-contract-pin",expected="contract_mismatch",witness=dict(good,contractC2Sha256=BASE)),
       dict(name="prior-amendment-pin",expected="contract_mismatch",witness=dict(good,contractC2Sha256=AMEND))]
# preserve old oracle incompatibility for every v2 schema case too
def run(exe,cases):
    q=subprocess.run([exe],input="".join(json.dumps(c["witness"])+"\n" for c in cases),text=True,capture_output=True,check=True)
    results=[dict(name=c["name"],expected=c["expected"],observed=json.loads(line)) for c,line in zip(cases,q.stdout.splitlines())]
    assert len(results)==len(cases)
    return results
results=run(p,v2)
old=run(legacy,[dict(name=c["name"],expected="contract_mismatch",witness=c["witness"]) for c in cs])
assert all(r["expected"]==r["observed"]["verdict"] for r in results+old)
(out/"amended-v2-results.json").write_text(json.dumps(dict(frozenModelCommit="77484e36b27c2ef8cf6ec342ad736cad0046972c",modelSha256="fe9df811748d8f3d2dcdc0cefeed4fcfc53a28864c77dbdb58318e26167cce4b",sealedReplayBinarySha256=hashlib.sha256(p.read_bytes()).hexdigest(),legacyBinarySha256=hashlib.sha256(legacy.read_bytes()).hexdigest(),newExactCount=9,newMetadataCount=4,legacyMismatchCount=len(old),results=results,legacyResults=old),indent=2)+"\n")
print(f"{len(results)}/{len(v2)} v2; {len(old)}/{len(cs)} legacy mismatch")
