#!/usr/bin/env python3
"""F12 actual native D1/D3 repository capture, deterministic fixture clock.
No real database or credentials accepted; only a newly-created disposable file.
Raw adapter outcomes are deliberately not mislabeled as H1/C3/B4.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import sqlite3
import subprocess
import tempfile
import time

PRODUCT="5f94f840567eaa707cb8a77bafe9c2dd691086bb"
VERIFICATION="d30973cacf739a988a46752901c72ffba738fb76"
BASE=1700000000000
CLOCK={"start":BASE,"preexpiry":BASE+29000,"expiry":BASE+30000,"postexpiry":BASE+31000}
ACTOR={"a":{"principal":1,"actor":11,"authEpoch":0},"b":{"principal":2,"actor":12,"authEpoch":0}}
DIGEST={"a"*64:501,"b"*64:502}
CONTRACTS={"C2":"src/contracts/domain/v1.md","C3":"src/contracts/auth/v1.md","C4":"src/contracts/db/CONTRACT.md","C6":"src/contracts/mcp/v1.md","C8":"src/contracts/events/v1.md"}
def sha(b):return hashlib.sha256(b).hexdigest()
def git(repo,rev,path):return subprocess.check_output(["git","-C",str(repo),"show",rev+":"+path])
def header(args,run,binary):
    return {"version":1,"runId":run,"layer":"nativeRepository","backend":"sqlite","productSha":PRODUCT,
            "binarySha256":sha(binary.read_bytes()),"verificationSha":VERIFICATION,
            "contractSha256":[[k,sha(git(args.repo,PRODUCT,p))] for k,p in CONTRACTS.items()],
            "toolchain":"Blood 0.0.26 #9278c48e; std.sys.Clock.Test; pinned bsqlite"}
class Run:
    def __init__(self,args,binary,run,root):
        self.binary=binary;self.db=root/"board.sqlite3";self.records=[];self.pending={};self.done=[]
        self.header=header(args,run,binary);self.n=0
    def record(self,kind,opid,operation,args=None,obs=None,caller=None,knowledge=None,decision=None,after=None):
        self.records.append({"header":self.header,"sequence":len(self.records)+1,"kind":kind,
            "opId":opid,"caller":caller,"operation":operation,"args":args or {},"observation":obs or {},
            "knowledge":knowledge,"decisionTime":decision,"happensAfter":list(self.done if after is None else after)})
    def start(self,op,clock="start",actor="a",args=None):
        self.n+=1;oid=f"op{self.n}"; rawargs={"clock":clock,**(args or {})}
        self.record("invocation",oid,op,rawargs,caller=ACTOR[actor])
        p=subprocess.Popen([self.binary,op,self.db,clock],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0)
        self.pending[oid]=(p,op,clock,actor);return oid
    def marker(self,oid,target):
        p,*_=self.pending[oid];deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if not select.select([p.stderr],[],[],max(0,deadline-time.monotonic()))[0]:break
            line=p.stderr.readline()
            if line.strip()==target.encode():
                self.record("barrier",oid,target,obs={"scope":"privileged harness marker"},after=[])
                return
            if not line:break
        raise RuntimeError(f"marker not reached: {target}; exit={p.poll()}")
    def finish(self,oid,kill=False):
        p,op,clock,actor=self.pending.pop(oid)
        if kill:p.kill()
        out,err=p.communicate(timeout=20)
        expected=p.returncode==-signal.SIGKILL if kill else p.returncode==0
        if not expected:raise RuntimeError(f"native probe failed op={op}: {p.returncode}; {err.decode(errors='replace')[:400]}")
        lines=err.decode().splitlines();raw="WON" if "WON" in lines else "LOST" if "LOST" in lines else "OK"
        obs={"scope":"adapter caller","outcome":None if kill else raw,"exit":p.returncode,"delivered":not kill}
        # Only known non-secret test markers. No raw stdout/stderr stored.
        if not kill and op in ("migrate","migration-check","inspect"):
            obs["marker"]=next((l for l in lines if l.startswith(("MIGRATION ","STATE "))),None)
        # Exact deterministic clock input under test provider (SQL sample is later checked against durable last wall).
        decision=None
        if not kill and op.startswith(("claim-","reclaim-","finish-")):
            decision={"lower":CLOCK[clock],"upper":CLOCK[clock]}
        self.record("response",oid,op,obs=obs,caller=ACTOR[actor],knowledge="unknownCommit" if kill else "denial" if raw=="LOST" else "success",decision=decision,after=[])
        self.done.append(oid);return raw if not kill else None
    def run(self,op,clock="start",actor="a",args=None):return self.finish(self.start(op,clock,actor,args))
    def reader(self):
        db=sqlite3.connect(f"file:{self.db}?mode=ro",uri=True,isolation_level=None,timeout=5)
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN");return db
    def snapshot(self,label,db=None):
        if db is None:
            with self.reader() as d:return self.snapshot(label,d)
        h=db.execute("SELECT last_seq,retention_floor,last_wall_ms,auth_epoch FROM stream_heads WHERE workspace_id='alpha'").fetchone()
        t=db.execute("SELECT state,epoch,claim_actor_id,claim_until_ms,claim_token_digest,result,assigned_actor_id FROM tasks WHERE workspace_id='alpha' AND root_message_id='task'").fetchone()
        m=db.execute("SELECT revision,version,text,deleted FROM messages WHERE workspace_id='alpha' AND message_id='task'").fetchone()
        ev=db.execute("SELECT seq,event_id,kind,actor_id,occurred_ms,subject_id,data_json FROM events WHERE workspace_id='alpha' ORDER BY seq").fetchall()
        proj=db.execute("SELECT message_id,terms,updated_ms FROM search_documents WHERE workspace_id='alpha' ORDER BY message_id").fetchall()
        receipts=db.execute("SELECT actor_id,operation,idempotency_key,request_digest,result_ref FROM idempotency WHERE workspace_id='alpha' ORDER BY actor_id,operation,idempotency_key").fetchall()
        # Independently verify indexed results via actual FTS lookup, not just document metadata.
        fts={term:db.execute("SELECT d.message_id FROM search_fts JOIN search_documents d ON d.doc_no=search_fts.rowid WHERE search_fts MATCH ? AND d.workspace_id='alpha' ORDER BY d.message_id",(term,)).fetchall() for term in ("t6f726967696e616c","t756e636f6d6d6974746564","t636f6d6d6974746564")}
        migrations=db.execute("SELECT version,driver,checksum FROM schema_migrations ORDER BY version").fetchall()
        assert [e[0] for e in ev]==list(range(h[1]+1,h[0]+1))
        assert not any(d in json.dumps(ev) for d in DIGEST)
        result={"scope":"privileged SQL readback, not a caller/event-stream observation","head":h[0],"floor":h[1],"lastWall":h[2],"authEpoch":h[3],
            "task":{"status":t[0],"epoch":t[1],"actor":t[2],"until":t[3],"symbolicToken":DIGEST[t[4]] if t[4] else None,"result":t[5],"assigned":t[6]},
            "message":{"revision":m[0],"version":m[1],"text":m[2],"deleted":bool(m[3])},
            "events":ev,"projection":proj,"fts":fts,"receipts":[[a,b,c,"receipt-"+str(DIGEST[d]),e] for a,b,c,d,e in receipts],"migrations":migrations}
        self.record("durableReadback",f"snapshot-{label}","readback",obs=result)
        return result
    def setup(self):
        self.run("migrate");self.run("setup");return self.snapshot("initial")
    def save(self,path):
        assert not self.pending
        raw="".join(json.dumps(r,separators=(",",":"),sort_keys=True)+"\n" for r in self.records)
        assert not any(d in raw for d in DIGEST)
        path.write_text(raw)
    def close(self):
        for p,*_ in self.pending.values():
            if p.poll() is None:p.kill()
            p.communicate(timeout=5)

def state(snapshot):
    t=snapshot["task"];c=None if t["actor"] is None else {"actor":ACTOR[t["actor"]]["actor"],"epoch":t["epoch"],"token":t["symbolicToken"],"until":t["until"]}
    return {"workspace":1,"task":1,"status":t["status"],"epoch":t["epoch"],"claim":c,"assigned":None,"workers":list(ACTOR.values()),"managers":[ACTOR["a"]],"deleters":[ACTOR["a"]],"lastWall":snapshot["lastWall"]}

def claim_witness(start,after,header,mut=None):
    """Precisely one actual accepted claim, with explicitly assumed fixture
    authority and logical catalogue mapping. Mutant adds observed illegal effect."""
    operation={"claim":{"token":501,"lease":30000,"caller":ACTOR["a"]}}
    steps=[{"sample":BASE,"operation":operation,"observed":{"after":state(after),"observation":{"accepted":{"value":{"acquired":{"claim":state(after)["claim"]}}}},"events":["taskClaimed"]}}]
    if mut:
        steps.append({"sample":BASE+30000,"operation":{"work":{"proof":{"epoch":1,"token":501},"caller":ACTOR["a"],"action":"complete"}},"observed":{"after":state(mut),"observation":{"accepted":{"value":"completed"}},"events":["taskCompleted"]}})
    return {"version":1,"rule":"reset","contractC2Sha256":dict(header["contractSha256"])["C2"],"initial":state(start),"steps":steps,"final":steps[-1]["observed"]["after"]}

def capture(args,name,binary,scenario):
    with tempfile.TemporaryDirectory(prefix="f12-",dir=args.scratch) as root:
        r=Run(args,binary,name,Path(root))
        try:scenario(r);r.save(args.out/(name+".jsonl"))
        finally:r.close()

def main():
    p=argparse.ArgumentParser();p.add_argument("--repo",type=Path,required=True);p.add_argument("--actual",type=Path,required=True);p.add_argument("--mutant",type=Path,required=True);p.add_argument("--out",type=Path,required=True);p.add_argument("--scratch",type=Path,required=True);p.add_argument("--oracle",type=Path)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    def boundary(r):
        first=r.setup()
        assert r.run("claim-a",args={"symbolicToken":501,"lease":30000})=="WON"
        win=r.snapshot("claim")
        assert win["lastWall"]==BASE and win["task"]["until"]==BASE+30000
        assert r.run("claim-b","preexpiry","b",{"symbolicToken":502,"lease":30000})=="LOST"
        pre=r.snapshot("before-expiry")
        assert pre["lastWall"]==BASE+29000 and pre["head"]==2
        assert r.run("finish-a","expiry",args={"epoch":1,"symbolicToken":501})=="LOST"
        exact=r.snapshot("expiry")
        assert exact["lastWall"]==BASE+30000 and exact["head"]==2
        lost=r.start("reclaim-b-lost","expiry","b",{"symbolicToken":502,"lease":30000})
        r.marker(lost,"COMMITTED_BEFORE_RESPONSE");r.finish(lost,kill=True)
        recovered=r.snapshot("readback-after-loss")
        assert recovered["task"]["epoch"]==2 and recovered["task"]["actor"]=="b" and recovered["head"]==3
        r.run("inspect","expiry","b")
        assert r.run("finish-a","postexpiry",args={"epoch":1,"symbolicToken":501})=="LOST"
        assert r.run("finish-b","postexpiry","b",{"epoch":2,"symbolicToken":502})=="WON"
        final=r.snapshot("completed");assert final["task"]["status"]=="completed" and final["head"]==4
        r.run("migration-check","postexpiry");assert r.snapshot("reopened")==final
        (a.out/"actual-single-claim.witness.json").write_text(json.dumps(claim_witness(first,win,r.header),indent=2)+"\n")
    def reclaim(r):
        r.setup();assert r.run("claim-a",args={"symbolicToken":501})=="WON"
        competing=r.start("reclaim-a","expiry","a",{"symbolicToken":502,"lease":30000})
        stale=r.start("finish-a","expiry","a",{"epoch":1,"symbolicToken":501})
        assert r.finish(competing)=="WON";assert r.finish(stale)=="LOST"
        snap=r.snapshot("same-actor-reclaim")
        assert snap["task"]["epoch"]==2 and snap["task"]["actor"]=="a" and snap["task"]["symbolicToken"]==502 and snap["head"]==3
        assert r.run("finish-a","postexpiry",args={"epoch":1,"symbolicToken":501})=="LOST"
        assert r.run("finish-a-new","postexpiry",args={"epoch":2,"symbolicToken":502})=="WON"
        assert r.snapshot("final")["task"]["status"]=="completed"
    def race(r):
        r.setup();x=r.start("claim-a",args={"symbolicToken":501,"lease":30000});y=r.start("claim-b",actor="b",args={"symbolicToken":502,"lease":30000})
        assert sorted([r.finish(x),r.finish(y)])==["LOST","WON"];s=r.snapshot("race")
        assert s["head"]==2 and s["task"]["epoch"]==1
    def crash(r):
        before=r.setup();held=r.start("hold")
        r.marker(held,"HELD")
        assert r.snapshot("uncommitted-invisible")==before
        second=r.start("update",actor="b");r.marker(second,"START")
        try:r.pending[second][0].wait(timeout=.15);raise AssertionError("writer did not block")
        except subprocess.TimeoutExpired:r.record("barrier",second,"writer-waiting",obs={"intervalMs":150},after=[])
        r.finish(held,kill=True);assert r.finish(second)=="OK"
        after=r.snapshot("crash-reopen");assert after["head"]==2 and after["message"]["text"]=="committed"
        assert [x[1] for x in after["events"]]==["created","update"] and [x[2] for x in after["receipts"]]==["update"]
        assert after["fts"]["t756e636f6d6d6974746564"]==[] and after["fts"]["t636f6d6d6974746564"]==[("task",)]
        r.run("migration-check");assert r.snapshot("migration-recheck")==after
    def ordered(r):
        before=r.setup();held=r.start("hold");r.marker(held,"HELD")
        with r.reader() as rd:
            assert r.snapshot("old-reader",rd)==before
            other=r.start("update",actor="b");r.marker(other,"START")
            assert r.finish(held)=="OK";assert r.finish(other)=="OK"
            assert r.snapshot("old-reader-stable",rd)==before
        after=r.snapshot("new-reader");assert after["head"]==3 and [x[1] for x in after["events"]]==["created","pending","update"]
        assert [x[2] for x in after["receipts"]]==["pending","update"]
        assert after["fts"]["t636f6d6d6974746564"]==[("task",)]
    def mutant(r):
        first=r.setup();assert r.run("claim-a",args={"symbolicToken":501})=="WON";win=r.snapshot("claim")
        assert r.run("finish-a","expiry",args={"epoch":1,"symbolicToken":501})=="WON"
        bad=r.snapshot("accepted-expired")
        assert bad["task"]["status"]=="completed" and bad["lastWall"]==BASE+30000
        (a.out/"mutant-expiry.witness.json").write_text(json.dumps(claim_witness(first,win,r.header,bad),indent=2)+"\n")
    for name,scenario in (("expiry-loss",boundary),("same-actor-reclaim",reclaim),("claim-race",race),("crash-rollback",crash),("commit-order",ordered)):
        capture(a,name,a.actual,scenario);print("PASS",name)
    capture(a,"mutant-expiry-bad",a.mutant,mutant);print("DETECTED actual mutant accepts at exact expiry")
    if a.oracle:
        results={}
        for name,want in (("actual-single-claim",True),("mutant-expiry",False)):
            path=a.out/(name+".witness.json")
            q=subprocess.run([a.oracle],input=(json.dumps(json.loads(path.read_text()),separators=(",",":"))+"\n").encode(),capture_output=True,timeout=20)
            # Oracle emits JSON result. Reject must be semantic, not unsupported or malformed.
            results[name]={"exit":q.returncode,"stdout":q.stdout.decode(),"stderr":q.stderr.decode()}
            assert q.returncode==0 and json.loads(q.stdout)["verdict"]==("accepted" if want else "rejected"), results[name]
        (a.out/"oracle-results.json").write_text(json.dumps(results,indent=2)+"\n")
        print(results)
if __name__=="__main__":main()
