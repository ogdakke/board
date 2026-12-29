#!/usr/bin/env python3
"""Derive separate legal candidate from immutable raw failure and known-v2 evidence."""
import hashlib, json, pathlib, subprocess, sys
P=pathlib.Path
ev=P(sys.argv[1]); oracle=P(sys.argv[2])
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
raw=ev/"sealed-expiry.jsonl"; known=ev/"sealed-expiry.witness.json"
trace=[json.loads(line) for line in raw.read_text().splitlines()]
w=json.loads(known.read_text())
assert len(w["steps"])==3
claim,seal,retry=w["steps"]
def lookup(op,kind):return next(r for r in trace if r["opId"]==op and r["kind"]==kind)
def snap(op,side):return lookup("snapshot-"+op+"-"+side,"durableReadback")["observation"]
def committed(step):
    o=step["observed"]
    return {"request":{"operation":step["operation"],"syntaxValid":True},"sample":step["sample"],"choice":"committed","publicObservation":{"definite":{"observation":o["observation"]}},"durableReadback":o["after"],"observedEvents":o["events"]}
def failure(op,code,choice,obs):
    x=lookup(op,"invocation");y=lookup(op,"response");before=snap(op,"before");after=snap(op,"after")
    assert before==after==snap("op1","after")
    assert y["observation"]["error"]==code
    args=x["args"];assert x["caller"]["actor"]==before["task"]["actor"]
    assert args["epoch"]==before["task"]["epoch"] and args["symbolicToken"]==before["task"]["symbolicToken"]
    assert args["workspaceSample"]==args["casSample"]==before["task"]["until"]
    action={"renew":{"lease":args["lease"]}} if x["operation"]=="renew" else x["operation"]
    return {"request":{"operation":{"work":{"caller":x["caller"],"proof":{"epoch":args["epoch"],"token":args["symbolicToken"]},"action":action}},"syntaxValid":True},"sample":args["workspaceSample"],"choice":choice,"publicObservation":obs,"durableReadback":claim["observed"]["after"],"observedEvents":[]}
records=[committed(claim),failure("op4","AUTH_UNAVAILABLE","rolledBack","unavailable"),failure("op5","COMMIT_UNKNOWN","unknownRolledBack","commitUnknown"),committed(seal),committed(retry)]
candidate={"version":2,"rule":"nonShortening","contractC2Sha256":w["contractC2Sha256"],"kind":"sealed-expiry-disposition","initial":w["initial"],"records":records,"finalReadback":w["final"]}
f=ev/"sealed-expiry.disposition.witness.json";f.write_text(json.dumps(candidate,indent=2,sort_keys=True)+"\n")
r=subprocess.run([oracle],input=json.dumps(candidate,separators=(",",":"))+"\n",text=True,capture_output=True,timeout=20)
assert r.returncode==0 and json.loads(r.stdout)["verdict"]=="accepted",(r.stdout,r.stderr)
(ev/"disposition-results.json").write_text(json.dumps({"rawTraceSha256":sha(raw),"knownWitnessSha256":sha(known),"candidateSha256":sha(f),"oracleBinarySha256":sha(oracle),"verdict":json.loads(r.stdout)["verdict"],"records":len(records),"scope":"known observation + independent absence of durable effects; branch choice is an explanatory candidate not inferred from response alone","fixtureSample":"Both controlled DB sample inputs identical; no committed floor for failed attempt, sample from fixture input under native lock; no response decision interval fabricated.","mapping":{"op4":"rolledBack candidate, actual AUTH_UNAVAILABLE and exact before/after durable equality","op5":"unknownRolledBack candidate, actual COMMIT_UNKNOWN and exact before/after durable equality","op1,op6,op7":"known-v2 witnessed state/response"}},indent=2)+"\n")
