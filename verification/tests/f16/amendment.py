#!/usr/bin/env python3
"""Future contract challenges authored against B4 amendment 9d70158.
Not run as passing model tests until new independently reviewed oracle exists.
The legacy exact oracle must reject the new C2 pin; never relabel old semantics.
"""
from run import *
NEW="fd27cd38d604e4a3d22774c2a5e38cda45868d58b404db93765f206245fe3232"
sealed=changed(claimed,status="ready",claim=None,lastWall=43000)
seal=dict(operation=work(A,1,809),sample=43000,observed=dict(after=sealed,observation=dict(denied=dict(reason="claimLost")),events=["taskExpired"]))
backward=no(work(A,1,809),42999,sealed)
newc=claim(52,2,900,85000); nextstate=changed(sealed,status="claimed",claim=newc,epoch=2)
newclaim=okay(acquire(B,900),42998,nextstate,dict(acquired=dict(claim=newc)),["taskClaimed"])
cases2=[]
def expected(name,steps,outcome):
    w=witness(s,steps,"nonShortening");w["contractC2Sha256"]=NEW
    cases2.append(dict(name=name,newOracleExpected=outcome,witness=w))
expected("known-expiry-seal-at-equality",[acq,seal],"accepted")
expected("backward-sample-after-known-seal-denial",[acq,seal,backward],"accepted")
expected("expiry-event-once-then-reclaim",[acq,seal,newclaim,no(expire(1),45000,nextstate)],"accepted")
expected("stale-token-at-equality-no-effect",[acq,no(work(A,1,810),43000,claimed)],"accepted")
expected("unauthorized-proof-at-equality-no-effect",[acq,no(work(B,1,809),43000,claimed)],"accepted")
expected("definite-denial-without-seal",[acq,at_boundary],"rejected")
expected("revival-after-known-seal",[acq,seal,before],"rejected")
expected("stale-proof-seals-others-lease",[acq,dict(seal,operation=work(B,1,809))],"rejected")
expected("duplicate-expiry",[acq,seal,okay(expire(1),45000,changed(sealed,lastWall=45000),"expired",["taskExpired"])],"rejected")
if __name__=="__main__":
    exe=pathlib.Path(sys.argv[1]).resolve(); out=pathlib.Path(sys.argv[2]);out.mkdir(parents=True,exist_ok=True)
    (out/"expiry-amendment-corpus.jsonl").write_text("".join(json.dumps(c,sort_keys=True)+"\n" for c in cases2))
    p=subprocess.run([exe],input="".join(json.dumps(c["witness"])+"\n" for c in cases2),text=True,capture_output=True,check=True)
    results=[dict(name=c["name"],newOracleExpected=c["newOracleExpected"],legacyOracle=json.loads(line)) for c,line in zip(cases2,p.stdout.splitlines())]
    assert len(results)==len(cases2) and all(r["legacyOracle"]["verdict"]=="contract_mismatch" for r in results)
    (out/"expiry-amendment-results.json").write_text(json.dumps(dict(status="new oracle not run; legacy pin rejection only",results=results),indent=2)+"\n")
    print(f"{len(results)}/{len(cases2)} legacy mismatch, new oracle NOT_RUN")
