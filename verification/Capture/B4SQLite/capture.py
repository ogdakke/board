#!/usr/bin/env python3
"""Actual B4 subprocess evidence. Test clock inputs only; no auth bypass.
Run with exact native fixture binary built from pinned source, never real data.
"""
import argparse, importlib.util, hashlib, json, os, pathlib, sqlite3, subprocess, sys, tempfile
P=pathlib.Path
PRODUCT="ac639dc41926e93a6ca7295c808ec12e7a449365"
VERIFICATION="5ede90ca57ab8f488dd1631cf827be91f7dce2df"
CONTRACTS={"C2":"src/contracts/domain/v1.md","C3":"src/contracts/auth/v1.md","C4":"src/contracts/db/CONTRACT.md","C6":"src/contracts/mcp/v1.md","C8":"src/contracts/events/v1.md"}
def sha(b):return hashlib.sha256(b).hexdigest()
def src(repo,path):return subprocess.check_output(["git","-C",str(repo),"show",PRODUCT+":"+path])
def dump(v):return json.dumps(v,sort_keys=True,separators=(",",":"))
def main():
    p=argparse.ArgumentParser()
    for k in ("repo","binary","helper","python","out","oracle","legacy","model-repo"):p.add_argument("--"+k,type=P,required=True)
    a=p.parse_args()
    for k,v in vars(a).items():setattr(a,k,v.absolute())
    assert subprocess.check_output(["git","-C",str(a.repo),"rev-parse","HEAD"],text=True).strip()==PRODUCT
    sys.argv=[sys.argv[0],str(a.binary),str(a.helper),str(a.python)]
    spec=importlib.util.spec_from_file_location("native_b4",a.repo/"tests/b4/test_native.py")
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    os.environ["B4_TEST_CLOCK"]="1";a.out.mkdir(parents=True,exist_ok=True)
    contracts=[[k,sha(src(a.repo,v))] for k,v in CONTRACTS.items()]
    header={"version":1,"layer":"nativeService","backend":"sqlite","productSha":PRODUCT,"binarySha256":sha(a.binary.read_bytes()),"verificationSha":VERIFICATION,"contractSha256":contracts,"toolchain":"Blood 0.0.26; B4 isolated workspace/CAS clock sampler; real native A2/A3/B4/D1/E1, synthetic signed OIDC fixture"}
    reports=[]
    class Run(m.NativeTasks):
        def setup_capture(self,name):
            self.setUp();self.records=[];self.done=[];self.header={**header,"runId":name};self.counter=0;self.tokens={};self.secrets=[]
            self.owner,self.member,self.ws,*_=self.setup_board()
            self.task=self.create(self.owner,self.ws,key="fixture-create")
            self.ident=self.task["id"]
            self.names={self.owner["actor"]:11,self.member["actor"]:12,"system:expiry":"system:expiry"}
            self.users={self.owner["user"]:1,self.member["user"]:2}
            for h in (self.owner,self.member):self.secrets.extend([h["token"],h["csrf"]])
            self.base=self.snapshot("start")["lastWall"]+10000
            self.clock(self.base)
        def record(self,kind,oid,operation,caller=None,args=None,obs=None,knowledge=None,decision=None,after=None):
            self.records.append({"header":self.header,"sequence":len(self.records)+1,"kind":kind,"opId":oid,"operation":operation,"caller":caller,"args":args or {},"observation":obs or {},"knowledge":knowledge,"decisionTime":decision,"happensAfter":list(self.done if after is None else after)})
        def caller(self,h,epoch):
            return {"principal":self.users[h["user"]],"actor":self.names[h["actor"]],"authEpoch":epoch}
        def taskview(self,t):
            if t is None:return None
            return {"state":t["state"],"epoch":t["epoch"],"claim":None if t["claim"] is None else {"actor":self.names[t["claim"]["actor"]],"until":t["claim"]["until_ms"]},"version":t["version"],"revision":t["revision"],"assigned":self.names.get(t["assigned"]),"result":t["result"],"blocked":t["blocked"],"reason":t["reason"]}
        def snapshot(self,label):
            with sqlite3.connect(f"file:{self.db}?mode=ro",uri=True) as db:
                db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
                q=lambda st,params=():db.execute(st,params).fetchall()
                h=q("SELECT last_seq,retention_floor,last_wall_ms,auth_epoch FROM stream_heads WHERE workspace_id=?",(self.ws,))[0]
                t=q("SELECT state,epoch,claim_actor_id,claim_until_ms,claim_token_digest,result,assigned_actor_id FROM tasks WHERE workspace_id=? AND root_message_id=?",(self.ws,self.ident))[0]
                ev=q("SELECT seq,kind,actor_id,occurred_ms,subject_id,data_json FROM events WHERE workspace_id=? ORDER BY seq",(self.ws,))
                assert [x[0] for x in ev]==list(range(h[1]+1,h[0]+1))
                auth=q("SELECT a.actor_id,a.user_id,a.active,u.active,m.role,m.active FROM actors a JOIN users u ON a.user_id=u.user_id JOIN memberships m ON m.user_id=u.user_id WHERE m.workspace_id=? ORDER BY m.role",(self.ws,))
                msg=q("SELECT revision,version,text,deleted FROM messages WHERE workspace_id=? AND message_id=?",(self.ws,self.ident))
                inbox=q("SELECT actor_id,reasons_json,unread_count,unread_task,version FROM inbox WHERE workspace_id=? AND item_id=? ORDER BY actor_id",(self.ws,self.ident))
                labels=q("SELECT key,value FROM labels WHERE workspace_id=? AND message_id=? ORDER BY key",(self.ws,self.ident))
                receipts=q("SELECT actor_id,operation,idempotency_key,result_ref FROM idempotency WHERE workspace_id=? ORDER BY actor_id,operation,idempotency_key",(self.ws,))
                search=q("SELECT terms,updated_ms FROM search_documents WHERE workspace_id=? AND message_id=?",(self.ws,self.ident))
                vals={"scope":"privileged independent SQLite snapshot; not a caller/event-stream observation","head":h[0],"floor":h[1],"lastWall":h[2],"authEpoch":h[3],
                  "task":{"status":t[0],"epoch":t[1],"actor":self.names.get(t[2]),"until":t[3],"symbolicToken":self.tokens.get(t[4]),"result":t[5],"assigned":self.names.get(t[6])},
                  "taskEvents":[[seq,k,self.names.get(actor,"other"),ms,json.loads(payload)] for seq,k,actor,ms,subject,payload in ev if subject==self.ident and k.startswith("task.")],
                  "eventIndex":[[seq,k,ms] for seq,k,actor,ms,subject,payload in ev],
                  "message":msg,"inbox":[[self.names.get(actor),json.loads(reasons),count,task,version] for actor,reasons,count,task,version in inbox],"labels":labels,"search":search,
                  "receipts":[[self.names.get(actor),op,key,"target-task" if ref==self.ident else "other-reference"] for actor,op,key,ref in receipts],
                  "memberships":[[self.names[actor],self.users[user],aa,ua,role,active] for actor,user,aa,ua,role,active in auth]}
                if t[4]:assert vals["task"]["symbolicToken"] is not None
            self.record("durableReadback","snapshot-"+label,"readback",obs=vals)
            return vals
        def call_capture(self,action,h,sample,cas=None,proof=None,bad=False,lease=None):
            self.clock(sample,cas)
            self.counter+=1;oid="op"+str(self.counter)
            prior=self.snapshot(oid+"-before")
            kw={"id":self.ident}
            if proof:
                kw.update(epoch=proof["epoch"],claim_token=proof["token"])
            if bad:
                kw["claim_token"]="A"*43 # valid-shaped, unrelated fixture token
            if lease is not None:kw["lease_ms"]=lease
            caller=self.caller(h,prior["authEpoch"])
            rawargs={"workspaceSample":sample,"casSample":sample if cas is None else cas,"lease":lease,"epoch":kw.get("epoch"),"symbolicToken":999 if bad else self.tokens.get(sha(proof["token"].encode())) if proof else None}
            self.record("invocation",oid,action,caller,args=rawargs)
            r=self.req(action,h,self.ws,**kw) # one independent OS process
            if r.get("claim"):
                token=r["claim"]["token"];self.secrets.append(token)
                digest=sha(token.encode());self.tokens.setdefault(digest,500+len(self.tokens)+1)
            else:assert r.get("token") is None
            # Explicit allowlist, not raw stdout. No generated identities or secrets.
            returned=r.get("claim")
            obs={"scope":"authorized native adapter reply, not HTTP transport","error":r["error"],"task":self.taskview(r.get("task")),"claim":None if returned is None else {"epoch":returned["epoch"],"symbolicToken":self.tokens[sha(returned["token"].encode())],"task":self.taskview(returned["task"])}}
            # For seal at CAS, exact second sampler under write lock and durable floor checked below.
            # For rejected input/proof, decision clock is not assumed to be CAS.
            know="success" if r["error"] is None else "unknownCommit" if r["error"]=="COMMIT_UNKNOWN" else "inconclusive" if r["error"]=="AUTH_UNAVAILABLE" else "denial"
            effective=max(prior["lastWall"],sample, sample if cas is None else cas)
            exact=None
            if know=="success" or (r["error"]=="CLAIM_LOST" and proof and not bad and h==self.member and prior["task"]["status"]=="claimed" and prior["task"]["actor"]==12 and prior["task"]["epoch"]==proof["epoch"] and prior["task"]["until"]<=effective):
                exact={"lower":effective,"upper":effective}
            self.record("response",oid,action,caller,obs=obs,knowledge=know,decision=exact,after=[])
            self.done.append(oid)
            post=self.snapshot(oid+"-after")
            if exact:assert post["lastWall"]==effective,(action,effective,post["lastWall"],prior["lastWall"],post["task"])
            return r,prior,post
        def state(self,s):
            t=s["task"]; c=None if t["actor"] is None else {"actor":t["actor"],"epoch":t["epoch"],"token":t["symbolicToken"],"until":t["until"]}
            auth=[{"actor":actor,"principal":user,"authEpoch":s["authEpoch"]} for actor,user,aa,ua,role,active in s["memberships"] if aa and ua and active and role in ("owner","admin","member")]
            managers=[c for c in auth if c["actor"]==11]
            return {"workspace":1,"task":1,"status":t["status"],"epoch":t["epoch"],"claim":c,"assigned":t["assigned"],"workers":auth,"managers":managers,"deleters":managers,"lastWall":s["lastWall"]}
        def step(self,action,h,sample,pre,post,r,proof=None,lease=None):
            caller=self.caller(h,pre["authEpoch"])
            if action=="claim":
                assert r["error"] is None and r["claim"]
                claim=self.state(post)["claim"]
                assert self.taskview(r["claim"]["task"])["claim"]=={"actor":claim["actor"],"until":claim["until"]}
                op={"claim":{"caller":caller,"lease":lease,"token":claim["token"]}}
                obs={"accepted":{"value":{"acquired":{"claim":claim}}}}
            else:
                op={"work":{"caller":caller,"proof":{"epoch":proof["epoch"],"token":self.tokens[sha(proof["token"].encode())]},"action":{"renew":{"lease":lease}} if action=="renew" else action}}
                assert r["error"]=="CLAIM_LOST"
                obs={"denied":{"reason":"claimLost"}}
            eventmap={"task.claimed":"taskClaimed","task.expired":"taskExpired"}
            events=[eventmap[e[1]] for e in post["taskEvents"] if e[0]>pre["head"]]
            return {"sample":sample,"operation":op,"observed":{"after":self.state(post),"observation":obs,"events":events}}
        def save(self,name,steps,initial):
            contents="".join(dump(x)+"\n" for x in self.records)
            for x in self.secrets:assert x not in contents and sha(x.encode()) not in contents
            (a.out/(name+".jsonl")).write_text(contents)
            witness={"version":2,"rule":"nonShortening","contractC2Sha256":dict(contracts)["C2"],"initial":self.state(initial),"steps":steps,"final":steps[-1]["observed"]["after"]}
            wp=a.out/(name+".witness.json");wp.write_text(json.dumps(witness,indent=2,sort_keys=True)+"\n")
            result=subprocess.run([a.oracle],input=dump(witness)+"\n",capture_output=True,text=True,timeout=20)
            assert result.returncode==0 and json.loads(result.stdout)["verdict"]=="accepted",(result.stdout,result.stderr)
            # Historical legacy lease oracle only supports version 1 + pinned historical C2.
            # Feed exact v2 witness unchanged; also a clearly hypothetical re-tag using old pin.
            old=subprocess.run([a.legacy],input=dump(witness)+"\n",capture_output=True,text=True,timeout=20)
            assert old.returncode==0 and json.loads(old.stdout)["verdict"]=="unsupported_version"
            oldw={**witness,"version":1,"contractC2Sha256":"ada7b96d08109bcd4d306e1733839dfb3822fb81d59e6a4831b8c9371802951e"}
            with tempfile.TemporaryDirectory() as d:
                f=P(d)/"historical-counterfactual.json";f.write_text(dump(oldw))
                semantic=subprocess.run([a.legacy],input=dump(oldw)+"\n",capture_output=True,text=True,timeout=20)
            assert semantic.returncode==0 and json.loads(semantic.stdout)["verdict"]=="rejected"
            reports.append({"legacyCounterfactualRetag":{"exit":semantic.returncode,"stdout":semantic.stdout.strip(),"stderr":semantic.stderr.strip()},"scenario":name,"records":len(self.records),"knownModelSteps":len(steps),"v2Oracle":{"exit":result.returncode,"stdout":result.stdout.strip(),"stderr":result.stderr.strip()},"legacyUnchangedV2":{"exit":old.returncode,"stdout":old.stdout.strip(),"stderr":old.stderr.strip()}})
    for name in ("sealed-expiry","cas-crossing"):
        r=Run()
        try:
            r.setup_capture(name);steps=[]
            cr,initial,claimed=r.call_capture("claim",r.member,r.base,lease=30000)
            proof=cr["claim"];until=claimed["task"]["until"];before=claimed["lastWall"]
            assert until==r.base+30000
            steps.append(r.step("claim",r.member,r.base,initial,claimed,cr,lease=30000))
            if name=="sealed-expiry":
                for h,bad in ((r.member,True),(r.owner,False)):
                    response,pre,post=r.call_capture("complete",h,until,proof=proof,bad=bad)
                    assert response["error"]=="CLAIM_LOST" and pre==post
                r.record("barrier","statement-fault-install","fixtureDDL",obs={"scope":"privileged harness","fault":"BEFORE INSERT task.expired abort"})
                r.sql("CREATE TRIGGER reject_expiry BEFORE INSERT ON events WHEN NEW.kind='task.expired' BEGIN SELECT RAISE(ABORT,'fixture'); END")
                response,pre,post=r.call_capture("complete",r.member,until,proof=proof)
                assert response["error"]=="AUTH_UNAVAILABLE" and pre==post
                r.sql("DROP TRIGGER reject_expiry")
                r.record("barrier","statement-fault-remove","fixtureDDL",obs={"scope":"privileged harness","fault":"removed"})
                r.record("barrier","commit-fault-install","fixtureDDL",obs={"scope":"privileged harness","fault":"deferred FK violation at COMMIT"})
                r.sql("CREATE TABLE fixture_parent(id INTEGER PRIMARY KEY)")
                r.sql("CREATE TABLE fixture_fail(parent_id INTEGER REFERENCES fixture_parent(id) DEFERRABLE INITIALLY DEFERRED)")
                r.sql("CREATE TRIGGER fail_expiry_commit AFTER INSERT ON events WHEN NEW.kind='task.expired' BEGIN INSERT INTO fixture_fail VALUES(1); END")
                response,pre,post=r.call_capture("renew",r.member,until,proof=proof,lease=30000)
                assert response["error"]=="COMMIT_UNKNOWN" and pre==post
                r.sql("DROP TRIGGER fail_expiry_commit")
                r.record("barrier","commit-fault-remove","fixtureDDL",obs={"scope":"privileged harness","fault":"removed"})
                response,pre,post=r.call_capture("complete",r.member,until,proof=proof)
                assert pre==claimed
                steps.append(r.step("complete",r.member,until,pre,post,response,proof=proof))
            else:
                response,pre,post=r.call_capture("renew",r.member,before,cas=until,proof=proof,lease=30000)
                assert pre==claimed
                steps.append(r.step("renew",r.member,until,pre,post,response,proof=proof,lease=30000))
            assert response["error"]=="CLAIM_LOST" and post["task"]["status"]=="ready" and post["lastWall"]==until
            assert len([e for e in post["taskEvents"] if e[1]=="task.expired"])==1
            resp,prev,post=r.call_capture("complete",r.member,before,proof=proof)
            assert resp["error"]=="CLAIM_LOST" and prev==post
            steps.append(r.step("complete",r.member,before,prev,post,resp,proof=proof))
            r.counter+=1;readid="op"+str(r.counter);caller=r.caller(r.member,post["authEpoch"])
            r.record("invocation",readid,"task_read",caller,args={"symbolicTask":1})
            read=r.req("task_read",r.member,r.ws,id=r.ident)
            assert read["error"] is None and read["task"]["state"]=="ready" and read["task"]["claim"] is None
            r.record("response",readid,"task_read",caller,obs={"scope":"authorized native task read in independent process","task":r.taskview(read["task"])},knowledge="success",after=[])
            r.done.append(readid)
            assert r.snapshot("after-authorized-read")==post
            r.save(name,steps,initial)
        finally:r.doCleanups()
    (a.out/"oracle-results.json").write_text(json.dumps(reports,indent=2)+"\n")
    (a.out/"manifest.json").write_text(json.dumps({"product":PRODUCT,"verification":VERIFICATION,"sealedReplayRevision":"d9c62937df7aaf9a6d37502515794d2c8743d1c2","contracts":contracts,"binary":header["binarySha256"],"fixtureSources":{path:sha(src(a.repo,path)) for path in ["tests/b4/main.blood","tests/b4/inject_clock_fixture.py","tests/b4/package.lock","tests/a2/helper_fixture.py"]},"modelFiles":{path:sha((a.model_repo/path).read_bytes()) for path in ["Spec/Trace.lean","Spec/Leases.lean","Spec/LeaseReplay.lean","Spec/Leases/SealedExpiry.lean","Spec/SealedLeaseReplay.lean"]},"oracleBinary":sha(a.oracle.read_bytes()),"legacyBinary":sha(a.legacy.read_bytes())},indent=2)+"\n")
if __name__=="__main__":main()
