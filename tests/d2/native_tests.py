"""Actual native D2 producer operations; psycopg used only as independent observer/fault injector."""
import concurrent.futures
import json
import os
from pathlib import Path
import select
import subprocess
import time

import psycopg

D_A="a"*64
D_B="b"*64

def suite(binary,cfg,data,invoke):
    params=dict(host=cfg["host"],hostaddr=cfg["hostaddr"],port=cfg["port"],dbname=cfg["database"],
                user=cfg["user"],password=cfg["password"],sslmode="verify-full",sslrootcert=cfg["ca"],channel_binding="require",
                connect_timeout=3)
    def observer():
        db=psycopg.connect(**params,autocommit=True)
        assert Path(db.execute("SHOW data_directory").fetchone()[0]).resolve()==data.resolve(),"refuse non-fixture database"
        return db
    def sql(stmt,args=()):
        with observer() as db:
            c=db.execute(stmt,args)
            return c.fetchall() if c.description else None
    def check(action,expected="OK",**extra):
        r=invoke(action,**extra)
        assert r==expected,f"{action}: {r!r} != {expected!r}"
    def inspect(ws):
        state=json.loads(invoke("inspect",workspace=ws))
        events=sql("SELECT seq,event_id FROM events WHERE workspace_id=%s ORDER BY seq",(ws,))
        assert [x[0] for x in events]==list(range(1,state["head"]+1))
        assert [x[1] for x in events]==state["events"]
        return state
    def start(action,marker=None,**extra):
        p=subprocess.Popen([binary],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        p.stdin.write(json.dumps(dict(cfg,action=action,**extra)));p.stdin.close();p.stdin=None
        if marker:
            try:
                assert select.select([p.stderr],[],[],8)[0],"native operation did not reach transaction barrier"
                assert p.stderr.readline().strip()==marker,"wrong native barrier"
            except BaseException:
                p.kill();p.wait();raise
        return p
    def finish(p,want="OK"):
        out,err=p.communicate(timeout=20)
        assert p.returncode==0 and out.strip()==want,f"native operation returned {out.strip()!r}"
        assert cfg["password"] not in out+err,"credential disclosure"
    assert Path(invoke("identity")).resolve()==data.resolve()
    check("smoke")
    check("smoke","CONNECTION",host="wrong.test")
    check("smoke","CONNECTION",password="wrong-password")
    check("schema")
    # schema/index/constraints obtained from actual native static migration
    assert sql("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")[0][0]>=25
    assert sql("SELECT indexdef FROM pg_indexes WHERE schemaname='public' AND indexname='search_fts_gin'")
    check("seed",workspace="alpha")
    check("seed",workspace="beta")
    check("seed","UNIQUE",workspace="alpha")
    check("upgrade-search")
    assert not sql("SELECT indexdef FROM pg_indexes WHERE schemaname='public' AND indexname='search_fts_gin'")
    assert sql("SELECT text_lower FROM search_documents WHERE workspace_id='alpha' AND message_id='private-doc'")==[("prefixfoosuffix crème @[old-profile/child] @unknowntyped",)]
    assert sql("SELECT term,exact FROM search_mentions WHERE workspace_id='alpha' AND message_id='private-doc' ORDER BY term")==[("old-profile/child",True),("unknowntyped",False)]
    assert inspect("alpha")["head"]==1 and inspect("beta")["head"]==1
    print("verified native TLS, migration, typed values, constraint errors")

    # Independent native processes race one task claim under the workspace mutex.
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        a=pool.submit(invoke,"claim",workspace="alpha",actor="a",digest=D_A)
        b=pool.submit(invoke,"claim",workspace="alpha",actor="b",digest=D_B)
        assert sorted([a.result(),b.result()])==["LOST","WON"]
    old=inspect("alpha")
    assert old["task"]=="claimed" and old["epoch"]==1 and old["head"]==2
    holder=old["owner"].split("-")[-1]
    other="b" if holder=="a" else "a"
    old_digest=D_A if holder=="a" else D_B
    other_digest=D_B if holder=="a" else D_A
    # Deliberate fixture-only lease expiry; the subsequent actual native clock
    # and CAS—not injected SQL mutation—fence and reclaim it.
    sql("UPDATE tasks SET claim_until_ms=floor(extract(epoch from clock_timestamp())*1000)::bigint-1 WHERE workspace_id='alpha' AND root_message_id='task'")
    check("finish","LOST",workspace="alpha",actor=holder,digest=old_digest,epoch=old["epoch"],until=old["until"])
    check("claim","WON",workspace="alpha",actor=other,digest=other_digest)
    current=inspect("alpha")
    assert current["epoch"]==2 and current["head"]==3
    check("finish","LOST",workspace="alpha",actor=holder,digest=old_digest,epoch=old["epoch"],until=old["until"])
    check("finish","WON",workspace="alpha",actor=other,digest=other_digest,epoch=current["epoch"],until=current["until"])
    assert inspect("alpha")["task"]=="completed" and inspect("alpha")["head"]==4
    print("native independent-client task contention and stale lease fencing")

    # Callback error and SIGKILL process with mutation/event both uncommitted.
    check("update","OK",workspace="beta",text="first")
    before=inspect("beta")
    check("fail","INVALID",workspace="beta",text="rollback")
    assert inspect("beta")==before
    held=start("hold","HELD",workspace="beta",text="uncommitted",ms=5000)
    try:
        # External observer sees committed original while write is held.
        assert sql("SELECT text FROM messages WHERE workspace_id='beta' AND message_id='task'")==[(before["text"],)]
        queued=start("update",workspace="beta",text="after-kill")
        time.sleep(.15)
        assert queued.poll() is None,"same-workspace writer bypassed mutex"
        held.kill();held.wait(timeout=3)
        finish(queued)
    finally:
        if held.poll() is None:held.kill();held.wait()
    after=inspect("beta")
    assert after["head"]==before["head"]+1 and after["text"]=="after-kill"
    assert not any("uncommitted" in e for e in after["events"])
    print("native callback rollback, killed in-flight writer, no event sequence gap")

    # Distinct-workspace writers run concurrently; same workspace held order.
    held=start("hold","HELD",workspace="beta",text="held",ms=2500)
    try:
        check("update",workspace="alpha",text="independent")
        assert held.poll() is None,"distinct workspace write serialized globally"
        queued=start("update",workspace="beta",text="after-held")
        time.sleep(.15)
        assert queued.poll() is None
        finish(held)
        finish(queued)
    finally:
        if held.poll() is None:held.kill();held.wait()
    assert inspect("beta")["events"][-2:]==["beta-held","beta-after-held"]
    assert inspect("alpha")["text"]=="independent"
    snap=start("snapshot","SNAPSHOT",workspace="beta",ms=1800)
    try:
        check("update",workspace="beta",text="during-snapshot")
        finish(snap,"STABLE")
    finally:
        if snap.poll() is None:snap.kill();snap.wait()
    assert inspect("beta")["text"]=="during-snapshot"
    print("native per-workspace serialization and repeatable-read replay")

    # Credential global share lock blocks an independent revoker until writer
    # finishes; this is a database-level lock test, not a production revoker.
    held=start("hold","HELD",workspace="beta",actor="a",text="auth-held",ms=1500)
    try:
        with observer() as db:
            db.execute("SET lock_timeout='300ms'")
            try:
                db.execute("UPDATE credentials SET revoked_ms=1 WHERE credential_id='beta-ca'")
            except psycopg.errors.LockNotAvailable:pass
            else:raise AssertionError("credential share lock did not block revoker")
        finish(held)
    finally:
        if held.poll() is None:held.kill();held.wait()
    assert sql("SELECT revoked_ms FROM credentials WHERE credential_id='beta-ca'")==[(None,)]
    print("native global-before-workspace credential row lock")

    # Actual commit acknowledgement lost. Deferred fixture trigger terminates
    # backend *during COMMIT*; native callback reports CommitUnknown, never
    # retries and never fabricates a committed outcome. Verify observer state.
    sql("""CREATE FUNCTION abort_d2_commit() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN PERFORM pg_terminate_backend(pg_backend_pid()); RETURN NEW; END $$""")
    sql("""CREATE CONSTRAINT TRIGGER d2_commit_loss AFTER UPDATE ON messages
      DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.text='unknown')
      EXECUTE FUNCTION abort_d2_commit()""")
    before=inspect("beta")
    check("unknown","COMMIT_UNKNOWN",workspace="beta",text="unknown")
    assert inspect("beta")==before
    sql("DROP TRIGGER d2_commit_loss ON messages")
    sql("DROP FUNCTION abort_d2_commit()")
    print("native lost COMMIT response conservatively surfaced, no retry")

    # Real native literal search, current actor/membership and visibility filtered
    # before paging; 505 extra visible channels, match in later stable ID.
    check("fill_search",workspace="beta",transaction_ms=30000)
    hits=json.loads(invoke("search",workspace="beta",actor="a"))
    assert set(hits)=={"dependent","last-visible"} and "private-doc" not in hits
    assert sql("SELECT count(*) FROM channels WHERE workspace_id='beta'")[0][0]==507
    assert sql("SELECT text_lower FROM search_documents WHERE workspace_id='beta' AND message_id='last-visible'")==[("prefixfoosuffix",)]
    assert not sql("SELECT column_name FROM information_schema.columns WHERE table_name='search_documents' AND column_name IN ('terms','search_vector')")
    assert "private-doc" not in json.loads(invoke("search",workspace="alpha",actor="a"))
    print("native literal 507-channel search excludes private rows")

    shared=start("shared_lock","LOCKED",ms=1200)
    try:
        check("exclusive_lock","BUSY")
        check("shared_lock")
        finish(shared)
    finally:
        if shared.poll() is None:shared.kill();shared.wait()
    check("exclusive_lock")
    t=time.monotonic()
    check("timeout","TIMEOUT",statement_ms=500,lock_ms=100,transaction_ms=2000)
    assert time.monotonic()-t<2.0
    print("native advisory lock and bounded statement/client timeout")
    print("D2 real native PostgreSQL integration suite PASS")
