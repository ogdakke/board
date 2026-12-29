#!/usr/bin/env python3
"""Actual B4 PostgreSQL subprocess evidence. Test clock inputs only; no auth bypass.
Run with exact native fixture binary built from pinned source, never real data.
"""
import argparse, importlib.util, hashlib, json, os, pathlib, subprocess, sys, tempfile, select, signal, secrets
import psycopg
P=pathlib.Path
PRODUCT="e556e7663284e07bf9598735b622b7b4d881d35d"
VERIFICATION="5ede90ca57ab8f488dd1631cf827be91f7dce2df"
CONTRACTS={"C2":"src/contracts/domain/v1.md","C3":"src/contracts/auth/v1.md","C4":"src/contracts/db/CONTRACT.md","C6":"src/contracts/mcp/v1.md","C8":"src/contracts/events/v1.md"}
def sha(b):return hashlib.sha256(b).hexdigest()
def src(repo,path):return subprocess.check_output(["git","-C",str(repo),"show",PRODUCT+":"+path])
def dump(v):return json.dumps(v,sort_keys=True,separators=(",",":"))
def main():
    p=argparse.ArgumentParser()
    for k in ("repo","binary","helper","python","out","oracle","legacy","model-repo","pg-native"):p.add_argument("--"+k,type=P,required=True)
    a=p.parse_args()
    for k,v in vars(a).items():setattr(a,k,v.absolute())
    assert subprocess.check_output(["git","-C",str(a.repo),"rev-parse","HEAD"],text=True).strip()==PRODUCT
    sys.argv=[sys.argv[0],str(a.binary),str(a.helper),str(a.python)]
    spec=importlib.util.spec_from_file_location("native_b4",a.repo/"tests/b4/test_native.py")
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    sys.path.insert(0,str(a.repo/"tests/d2"))
    from fixture import cluster
    a.out.mkdir(parents=True,exist_ok=True)
    contracts=[[k,sha(src(a.repo,v))] for k,v in CONTRACTS.items()]
    header={"version":1,"layer":"nativeService","backend":"postgres","productSha":PRODUCT,"binarySha256":sha(a.binary.read_bytes()),"verificationSha":VERIFICATION,"contractSha256":contracts,"toolchain":"Blood 0.0.26; PostgreSQL 18.7 TLS/SCRAM channel binding; isolated workspace/CAS clock sampler with real-clock fallback; native A2/A3/B4/D2/E1, synthetic signed OIDC fixture"}
    reports=[]
    class Run(m.NativeTasks):
        def setUp(self):
            mgr=cluster(a.pg_native)
            self.pg,self.datadir=mgr.__enter__()
            self.addCleanup(mgr.__exit__,None,None,None)
            self.assert_ok(self.call("init"))
        def connect(self,autocommit=False):
            c=self.pg
            db=psycopg.connect(host=c["host"],hostaddr=c["hostaddr"],port=c["port"],dbname=c["database"],user=c["user"],password=c["password"],sslmode="verify-full",sslrootcert=c["ca"],channel_binding="require",connect_timeout=3,autocommit=autocommit)
            assert P(db.execute("SHOW data_directory").fetchone()[0]).resolve()==self.datadir.resolve()
            if not autocommit:db.rollback()
            return db
        def sql(self,statement,params=()):
            with self.connect(True) as db:
                r=db.execute(statement.replace("?","%s"),params)
                return r.fetchall() if r.description else []
        def payload(self,action,**kw):
            return json.dumps({"action":action,"config":m.fixture.CONFIG,"pg":self.pg,**kw})
        def proc_args(self):return [a.binary,"unused-pg",a.python,a.helper]
        def call(self,action,**kw):
            p=subprocess.run(self.proc_args(),input=self.payload(action,**kw),text=True,capture_output=True,timeout=70)
            assert p.returncode==0,("native PG process failed",p.returncode)
            for x in (self.pg["password"],m.fixture.CONFIG["clientSecret"],m.fixture.CONFIG["sessionKey"]):assert x not in p.stdout+p.stderr
            return json.loads(p.stdout)
        def setup_capture(self,name):
            self.setUp();self.records=[];self.done=[];self.header={**header,"runId":name};self.counter=0;self.tokens={};self.receipt_symbols={};self.secrets=[]
            self.owner,self.member,self.ws,*_=self.setup_board()
            self.task=self.create(self.owner,self.ws,key="fixture-create")
            self.ident=self.task["id"]
            self.names={self.owner["actor"]:11,self.member["actor"]:12,"system:expiry":"system:expiry"}
            self.users={self.owner["user"]:1,self.member["user"]:2}
            for h in (self.owner,self.member):self.secrets.extend([h["token"],h["csrf"]])
            self.base=self.snapshot("start")["lastWall"]+10000
            self.clock(self.base) if name!="real-race-and-loss" else None
        def record(self,kind,oid,operation,caller=None,args=None,obs=None,knowledge=None,decision=None,after=None):
            self.records.append({"header":self.header,"sequence":len(self.records)+1,"kind":kind,"opId":oid,"operation":operation,"caller":caller,"args":args or {},"observation":obs or {},"knowledge":knowledge,"decisionTime":decision,"happensAfter":list(self.done if after is None else after)})
        def caller(self,h,epoch):
            return {"principal":self.users[h["user"]],"actor":self.names[h["actor"]],"authEpoch":epoch}
        def taskview(self,t):
            if t is None:return None
            return {"state":t["state"],"epoch":t["epoch"],"claim":None if t["claim"] is None else {"actor":self.names[t["claim"]["actor"]],"until":t["claim"]["until_ms"]},"version":t["version"],"revision":t["revision"],"assigned":self.names.get(t["assigned"]),"result":t["result"],"blocked":t["blocked"],"reason":t["reason"]}
        def snapshot(self,label):
            with self.connect() as db:
                db.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
                q=lambda st,params=():db.execute(st.replace("?","%s"),params).fetchall()
                h=q("SELECT last_seq,retention_floor,last_wall_ms,auth_epoch FROM stream_heads WHERE workspace_id=?",(self.ws,))[0]
                t=q("SELECT state,epoch,claim_actor_id,claim_until_ms,claim_token_digest,result,assigned_actor_id FROM tasks WHERE workspace_id=? AND root_message_id=?",(self.ws,self.ident))[0]
                ev=q("SELECT seq,kind,actor_id,occurred_ms,subject_id,data_json FROM events WHERE workspace_id=? ORDER BY seq",(self.ws,))
                assert [x[0] for x in ev]==list(range(h[1]+1,h[0]+1))
                auth=q("SELECT a.actor_id,a.user_id,a.active,u.active,m.role,m.active FROM actors a JOIN users u ON a.user_id=u.user_id JOIN memberships m ON m.user_id=u.user_id WHERE m.workspace_id=? ORDER BY m.role",(self.ws,))
                msg=q("SELECT revision,version,text,deleted FROM messages WHERE workspace_id=? AND message_id=?",(self.ws,self.ident))
                inbox=q("SELECT actor_id,reasons_json,unread_count,unread_task,version FROM inbox WHERE workspace_id=? AND item_id=? ORDER BY actor_id",(self.ws,self.ident))
                labels=q("SELECT key,value FROM labels WHERE workspace_id=? AND message_id=? ORDER BY key",(self.ws,self.ident))
                receipts=q("SELECT actor_id,operation,idempotency_key,request_digest,result_ref FROM idempotency WHERE workspace_id=? ORDER BY actor_id,operation,idempotency_key",(self.ws,))
                search=q("SELECT terms,updated_ms FROM search_documents WHERE workspace_id=? AND message_id=?",(self.ws,self.ident))
                vals={"scope":"privileged independent PostgreSQL REPEATABLE READ snapshot; not a caller/event-stream observation","head":h[0],"floor":h[1],"lastWall":h[2],"authEpoch":h[3],
                  "task":{"status":t[0],"epoch":t[1],"actor":self.names.get(t[2]),"until":t[3],"symbolicToken":self.tokens.get(t[4]),"result":t[5],"assigned":self.names.get(t[6])},
                  "taskEvents":[[seq,k,self.names.get(actor,"other"),ms,json.loads(payload)] for seq,k,actor,ms,subject,payload in ev if subject==self.ident and k.startswith("task.")],
                  "eventIndex":[[seq,k,ms] for seq,k,actor,ms,subject,payload in ev],
                  "message":msg,"inbox":[[self.names.get(actor),json.loads(reasons),count,task,version] for actor,reasons,count,task,version in inbox],"labels":labels,"search":search,
                  "receipts":[[self.names.get(actor),op,key,self.receipt_symbols.setdefault(digest,1+len(self.receipt_symbols)),"target-task" if ref==self.ident else "other-reference"] for actor,op,key,digest,ref in receipts],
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
            know="success" if r["error"] is None else "unknownCommit" if r["error"]=="COMMIT_UNKNOWN" else "inconclusive" if r["error"] in ("AUTH_UNAVAILABLE","BUSY") else "denial"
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
        def save_raw(self,name):
            contents="".join(dump(x)+"\n" for x in self.records)
            for x in self.secrets:assert x not in contents and sha(x.encode()) not in contents
            for x in self.receipt_symbols:assert x not in contents
            for x in [self.pg["password"],m.fixture.CONFIG["clientSecret"],m.fixture.CONFIG["sessionKey"]]:assert x not in contents
            (a.out/(name+".jsonl")).write_text(contents)
        def save(self,name,steps,initial):
            self.save_raw(name)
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
                r.sql("CREATE FUNCTION reject_expiry() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.kind='task.expired' THEN RAISE EXCEPTION 'fixture failure'; END IF; RETURN NEW; END $$")
                r.sql("CREATE TRIGGER reject_expiry BEFORE INSERT ON events FOR EACH ROW EXECUTE FUNCTION reject_expiry()")
                response,pre,post=r.call_capture("complete",r.member,until,proof=proof)
                assert response["error"]=="AUTH_UNAVAILABLE" and pre==post
                r.sql("DROP TRIGGER reject_expiry ON events")
                r.record("barrier","statement-fault-remove","fixtureDDL",obs={"scope":"privileged harness","fault":"removed"})
                r.record("barrier","commit-fault-install","fixtureDDL",obs={"scope":"privileged harness","fault":"deferred FK violation at COMMIT"})
                r.sql("CREATE TABLE fixture_parent(id INTEGER PRIMARY KEY)")
                r.sql("CREATE TABLE fixture_fail(parent_id INTEGER REFERENCES fixture_parent(id) DEFERRABLE INITIALLY DEFERRED)")
                r.sql("CREATE FUNCTION fail_expiry_commit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.kind='task.expired' THEN INSERT INTO fixture_fail VALUES(1); END IF; RETURN NEW; END $$")
                r.sql("CREATE TRIGGER fail_expiry_commit AFTER INSERT ON events FOR EACH ROW EXECUTE FUNCTION fail_expiry_commit()")
                response,pre,post=r.call_capture("renew",r.member,until,proof=proof,lease=30000)
                assert response["error"]=="COMMIT_UNKNOWN" and pre==post
                r.sql("DROP TRIGGER fail_expiry_commit ON events")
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
    r=Run()
    try:
        name="real-race-and-loss";r.setup_capture(name)
        initial=r.snapshot("before-concurrent-race")
        pending=[]
        for i in range(4):
            h=r.owner if i%2==0 else r.member
            r.counter+=1;oid="op"+str(r.counter);caller=r.caller(h,initial["authEpoch"])
            r.record("invocation",oid,"claim",caller,args={"lease":30000,"clock":"real PG wall sample"})
            proc=subprocess.Popen(r.proc_args(),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            proc.stdin.write(r.payload("claim",session=h["token"],csrf=h["csrf"],origin=m.fixture.ORIGIN,workspace=r.ws,id=r.ident,lease_ms=30000))
            proc.stdin.close();proc.stdin=None
            pending.append((oid,h,caller,proc))
        winner=None
        for oid,h,caller,proc in pending:
            out,err=proc.communicate(timeout=70);assert proc.returncode==0
            x=json.loads(out)
            if x["error"] is None:
                assert winner is None
                proof=x["claim"];tok=proof["token"]
                r.secrets.append(tok);r.tokens[sha(tok.encode())]=501
                winner=(h,proof)
                decision=proof["task"]["claim"]["until_ms"]-30000
                obs={"error":None,"claim":{"symbolicToken":501,"epoch":proof["epoch"],"task":r.taskview(proof["task"])}}
                interval={"lower":decision,"upper":decision}
            else:
                assert x["error"]=="TASK_CLAIMED"
                obs={"error":x["error"],"claim":None};interval=None
            r.record("response",oid,"claim",caller,obs=obs,knowledge="success" if x["error"] is None else "denial",decision=interval,after=[])
            r.done.append(oid)
        assert winner is not None
        h,proof=winner
        claimed=r.snapshot("one-winner");assert claimed["task"]["epoch"]==1 and claimed["task"]["status"]=="claimed"
        assert len([e for e in claimed["taskEvents"] if e[1]=="task.claimed"])==1
        assert claimed["lastWall"]==claimed["task"]["until"]-30000
        # Apply explicit serialization-failure trigger for a live work request.
        # This is PostgreSQL's actual SQLSTATE 40001, injected deliberately (not
        # evidence of spontaneous serializable isolation conflicts).
        sample=claimed["lastWall"]+10000
        r.record("barrier","serialization-fault-install","fixtureDDL",obs={"scope":"privileged harness","fault":"RAISE SQLSTATE 40001 on task.released INSERT"})
        r.sql("CREATE FUNCTION fail_serialization() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.kind='task.released' THEN RAISE EXCEPTION 'fixture retry' USING ERRCODE='40001'; END IF; RETURN NEW; END $$")
        r.sql("CREATE TRIGGER fail_serialization BEFORE INSERT ON events FOR EACH ROW EXECUTE FUNCTION fail_serialization()")
        x,pre,post=r.call_capture("release",h,sample,proof=proof)
        assert x["error"]=="BUSY" and pre==post
        r.sql("DROP TRIGGER fail_serialization ON events")
        r.record("barrier","serialization-fault-remove","fixtureDDL",obs={"scope":"privileged harness","fault":"removed; caller explicitly retries"})
        x,pre,post=r.call_capture("release",h,sample,proof=proof)
        assert x["error"] is None and post["task"]["status"]=="ready"
        # Deliberately lose response after the real commit, using caller-supplied
        # symbolic claim token known to the harness, not a credential in evidence.
        token=secrets.token_urlsafe(32);r.secrets.append(token);r.tokens[sha(token.encode())]=502
        r.counter+=1;oid="op"+str(r.counter);caller=r.caller(h,post["authEpoch"])
        r.record("invocation",oid,"claim",caller,args={"lease":30000,"symbolicToken":502,"workspaceSample":sample,"casSample":sample})
        proc=subprocess.Popen(r.proc_args(),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            proc.stdin.write(r.payload("claim",session=h["token"],csrf=h["csrf"],origin=m.fixture.ORIGIN,workspace=r.ws,id=r.ident,lease_ms=30000,claim_token=token,hold_after_commit=True))
            proc.stdin.close();proc.stdin=None
            assert select.select([proc.stderr],[],[],20)[0]
            assert proc.stderr.readline().strip()=="COMMITTED_BEFORE_RESPONSE"
            r.record("barrier",oid,"committedBeforeResponse",obs={"scope":"fixture marker after successful native B4 commit; no caller response"},after=[])
            proc.kill()
            output,_=proc.communicate(timeout=15)
            assert proc.returncode==-signal.SIGKILL and output==""
        finally:
            if proc.poll() is None:proc.kill();proc.communicate(timeout=10)
        r.record("response",oid,"claim",caller,obs={"delivered":False,"exit":-signal.SIGKILL,"scope":"transport loss; caller cannot know commit"},knowledge="unknownCommit",after=[])
        r.done.append(oid)
        actual=r.snapshot("reconnect-after-loss");assert actual["task"]["status"]=="claimed" and actual["task"]["epoch"]==2 and actual["task"]["symbolicToken"]==502
        assert len([e for e in actual["taskEvents"] if e[1]=="task.claimed"])==2
        # Reconnect through a new authenticated native process with the same
        # known caller token; live exact actor+token recovery is a no-op.
        r.counter+=1;oid="op"+str(r.counter)
        r.record("invocation",oid,"claim",caller,args={"symbolicToken":502,"lease":30000,"workspaceSample":sample,"casSample":sample})
        recovery=r.req("claim",h,r.ws,id=r.ident,claim_token=token,lease_ms=30000)
        assert recovery["error"] is None and recovery["claim"]["epoch"]==2 and recovery["claim"]["token"]==token
        r.record("response",oid,"claim",caller,obs={"scope":"reconnected authorized native process","claim":{"symbolicToken":502,"epoch":2,"task":r.taskview(recovery["claim"]["task"])}},knowledge="success",decision={"lower":sample,"upper":sample},after=[])
        r.done.append(oid)
        assert r.snapshot("after-recovery")==actual
        r.save_raw(name)
        reports.append({"scenario":name,"records":len(r.records),"knownModelSteps":0,"scope":"actual concurrent PG/serialization failure explicit retry/committed response loss and recovery; no synthetic sequential witness"})
    finally:r.doCleanups()
    (a.out/"oracle-results.json").write_text(json.dumps(reports,indent=2)+"\n")
    (a.out/"manifest.json").write_text(json.dumps({"product":PRODUCT,"verification":VERIFICATION,"sealedReplaySourceBase":"d9c62937df7aaf9a6d37502515794d2c8743d1c2","strictJsonRebuild":True,"postgresServerSha256":sha((a.pg_native/"bin/postgres").read_bytes()),"libpqSha256":sha((a.binary.parent/"build/vendor/lib/libpq.so").read_bytes()),"contracts":contracts,"binary":header["binarySha256"],"fixtureSources":{path:sha(src(a.repo,path)) for path in ["tests/b4/main.blood","tests/b4/inject_clock_fixture.py","tests/b4/package.lock","tests/a2/helper_fixture.py","tests/d2-runtime/package.lock","tests/d2/fixture.py"]},"modelFiles":{path:sha((a.model_repo/path).read_bytes()) for path in ["Spec/Trace.lean","Spec/Leases.lean","Spec/LeaseReplay.lean","Spec/Leases/SealedExpiry.lean","Spec/SealedLeaseReplay.lean","Spec/StrictJson.lean"]},"oracleBinary":sha(a.oracle.read_bytes()),"legacyBinary":sha(a.legacy.read_bytes())},indent=2)+"\n")
if __name__=="__main__":main()
