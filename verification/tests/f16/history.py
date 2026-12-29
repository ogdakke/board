#!/usr/bin/env python3
"""Independent F11 histories. For each accepted explanation, re-run exact F10."""
from run import *
import os
F11=pathlib.Path(sys.argv[1]).resolve(); F10=pathlib.Path(sys.argv[2]).resolve(); out=pathlib.Path(sys.argv[3])
out.mkdir(parents=True,exist_ok=True)
revision=sys.argv[4]
def entry(i,start,end,step,barriers=(),record=None,interval=None):
    v=step["observed"]
    return dict(id=i,invocation=start,response=end,barrierAfter=list(barriers),decision=interval or dict(lower=step["sample"],upper=step["sample"]),operation=step["operation"],recorded=record if record is not None else dict(exact=dict(observation=v["observation"],events=v["events"])))
def hist(name,entries,final,events,initial=s):
    return dict(header=dict(version=1,runId=name,layer="syntheticModel",backend="none",productSha=None,binarySha256=None,verificationSha=revision,contractSha256=[["C2",BASE]],toolchain="Lean 4.19.0"),rule="reset",scope="F16 independent single-task synthetic exact snapshots",initial=initial,entries=entries,final=dict(exact=dict(state=final)),finalEvents=events)
def choice(i,d="performed"):return dict(index=i,disposition=d)
cases=[]
def case(name,h,verdict,choices=None):cases.append(dict(name=name,expected=verdict,input=dict(history=cp(h),choices=cp(choices))))
u=entry("unknown-acquire",1,None,acq,record="unknown")
h=hist("commit-lost-response",[u],claimed,["taskClaimed"])
case("lost-ack-committed",h,"accepted")
case("force-absent-invalid",h,"invalid_witness",[choice(0,"absent")])
h=hist("rollback-lost-response",[u],s,[])
case("lost-ack-absent",h,"accepted")
case("force-performed-invalid",h,"invalid_witness",[choice(0)])
h=hist("unknown-response-recovered",[u,entry("same-proof-retry",2,3,recover)],recovered,["taskClaimed"])
case("unknown-commit-recovery",h,"accepted")
case("wrong-order-recovery",h,"invalid_witness",[choice(1),choice(0)])
h=hist("straddled-boundary",[entry("claim",1,2,acq),entry("complete",3,4,at_boundary,interval=dict(lower=42999,upper=43000))],claimed,["taskClaimed"])
case("straddled-time-inconclusive",h,"inconclusive")
# Competing claims: archive ordered opposite to successful winner; overlapping intervals allow it.
bclaim=claim(52,1,888,43000); bstate=changed(s,status="claimed",epoch=1,claim=bclaim,lastWall=1000)
bwin=okay(acquire(B,888),1000,bstate,dict(acquired=dict(claim=bclaim)),["taskClaimed"])
alose=no(acquire(A,809),1000,bstate,"taskClaimed")
e0=entry("a",1,4,alose);e1=entry("b",2,3,bwin)
h=hist("overlap-order-requires-b-first",[e0,e1],bstate,["taskClaimed"])
case("overlap-legal-reorder",h,"accepted")
case("wrong-overlap-witness",h,"invalid_witness",[choice(0),choice(1)])
h=hist("nonoverlap-a-must-first",[entry("a",1,2,alose),entry("b",3,4,bwin)],bstate,["taskClaimed"])
case("real-time-order-impossible",h,"rejected_exhaustive")
h=hist("explicit-barrier-a-before-b",[e0,dict(e1,barrierAfter=[0])],bstate,["taskClaimed"])
case("barrier-order-impossible",h,"rejected_exhaustive")
h=hist("two-successful-competing-claims",[entry("a",1,4,acq),e1],bstate,["taskClaimed","taskClaimed"])
case("two-winners-no-linearization",h,"rejected_exhaustive")
h=hist("missing-expiry-mark",[entry("claim",1,2,acq),entry("reclaim",3,4,reclaim)],rc,["taskClaimed","taskClaimed"])
case("missing-event-no-linearization",h,"rejected_exhaustive")
h=hist("only-success-result-with-full-readback",[entry("claim",1,2,acq,record="successOnly")],claimed,["taskClaimed"])
case("partial-response-full-readback",h,"accepted")
h=hist("unobserved-final-events",[u],claimed,None)
case("scope-no-event-observation",h,"accepted")
h=hist("unsupported-unknown-with-response",[dict(u,response=9)],claimed,["taskClaimed"])
case("unknown-response-not-invented",h,"inconclusive")
# Scope controls: denied work at expiry rolled back, so later backwards sample can revive.
h=hist("legacy-clock-rollback",[entry("acq",1,2,acq),entry("expired-denial",3,4,at_boundary),entry("backwards-complete",5,6,before)],complete,["taskClaimed","taskCompleted"])
case("legacy-revival-accepted",h,"accepted")
(out/"history-corpus.jsonl").write_text("".join(json.dumps(c,sort_keys=True)+"\n" for c in cases))
results=[]
for cse in cases:
    p=subprocess.run(["lake","env","lean","--run","History/Main.lean"],cwd=F11,input=json.dumps(cse["input"])+"\n",text=True,capture_output=True)
    try: result=json.loads(p.stdout.strip())
    except Exception: result=dict(verdict="process_error",stderr=p.stderr,stdout=p.stdout)
    exact=None
    if result.get("verdict")=="accepted":
        proc=subprocess.run([F10],input=json.dumps(result["replay"])+"\n",text=True,capture_output=True,check=True)
        exact=json.loads(proc.stdout)
    passed=result.get("verdict")==cse["expected"] and (exact is None or exact.get("verdict")=="accepted")
    results.append(dict(name=cse["name"],expected=cse["expected"],observed=result,exactReplay=exact,passed=passed))
    print(cse["name"],result.get("verdict"),"PASS" if passed else "FAIL",flush=True)
(out/"history-results.json").write_text(json.dumps(dict(total=len(results),passed=sum(x["passed"] for x in results),exactReplayCount=sum(x["exactReplay"] is not None for x in results),results=results),indent=2)+"\n")
sys.exit(not all(x["passed"] for x in results))
