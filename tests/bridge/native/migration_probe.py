#!/usr/bin/env python3
"""Schema 10 -> 11 -> 12 upgrade and rollback evidence on SQLite and PostgreSQL."""
import argparse, json, os, secrets, subprocess, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
repo=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(repo/"tests/perf")); sys.path.insert(0,str(repo/"tests/b5"))
import bench
from live import database, execute

EXPECTED={
    False:{
        11:("4d4205ba9731afe843311efe84b3c9cb5e1012a3bbc19029f8f2c67f524bb70a",
            "9f6eb2e6dacf845d9103223819e0de074f3ad751c820ec2a7897abfb768c1099"),
        12:("968050df6ace88bd143c87fc16ba96e3be269f6108e5786502e4eb2a8d940b5e",
            "31bc02386d7ec01482469143f6ab87226773e7c1a5e021ac6db15bc5ee2663cb"),
    },
    True:{
        11:("cdbd0be3a3174407c03d2bba09a3d600ab18a218e6ccaa75cd37074441722c92",
            "5058b52a0b12934c765c7755ea037b0841d9f35d122d06219a05751d8c615532"),
        12:("c11fab7ca4c16d486a7cf32a07cc7f084eb3eb8b86160c5cb37bd6f8b459f661",
            "18b3dff6d636e95757073e463a07c33986b2a09a4a090ae2f0bb78a4152dcb98"),
    },
}
DRIVER={False:"sqlite",True:"postgres"}

def run_operator(binary,action,root,env):
    p=subprocess.run([str(binary),action],cwd=root,env=env,capture_output=True,timeout=60)
    return p.returncode,p.stdout.decode(errors="replace"),p.stderr.decode(errors="replace")

def version(root,pg):
    return execute(root,pg,"SELECT max(version) FROM schema_migrations")[0][0]

def history(root,pg):
    rows=execute(root,pg,"SELECT version, checksum FROM schema_migrations WHERE driver=? ORDER BY version",(DRIVER[bool(pg)],))
    return {int(r[0]):r[1] for r in rows}

def table_exists(root,pg,name):
    if pg:
        q="SELECT count(*)::bigint FROM information_schema.tables WHERE table_schema='public' AND table_name=?"
    else:
        q="SELECT count(*) FROM sqlite_schema WHERE type='table' AND name=?"
    return int(execute(root,pg,q,(name,))[0][0])==1

def column_exists(root,pg,table,column):
    if pg:
        q="SELECT count(*)::bigint FROM information_schema.columns WHERE table_schema='public' AND table_name=? AND column_name=?"
    else:
        q="SELECT count(*) FROM pragma_table_info(?) WHERE name=?"
    if pg:
        return int(execute(root,pg,q,(table,column))[0][0])==1
    return int(execute(root,pg,q,(table,column))[0][0])==1

def env_for(root,provider,pg_env,port):
    return {"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":str(root),"LD_LIBRARY_PATH":os.environ.get("LD_LIBRARY_PATH",""),
        "BOARD_DATA_DIR":str(root/"data"),"BOARD_BIND":"127.0.0.1","BOARD_PORT":str(port),
        "BOARD_PUBLIC_URL":f"http://127.0.0.1:{port}",
        "BOARD_AUTH_PROVIDER_ROOT":str(provider),"BOARD_GOOGLE_CLIENT_ID":"perf-fixture.apps.googleusercontent.com",
        "BOARD_GOOGLE_CLIENT_SECRET":secrets.token_urlsafe(32),"BOARD_AUTH_SESSION_KEY":secrets.token_urlsafe(32),
        "BOARD_AUTH_CURSOR_KEY":secrets.token_urlsafe(32),"BOARD_STORAGE_DRIVER":"local","BOARD_MODE":"single",
        "BOARD_MIGRATIONS":"auto","BOARD_REQUEST_TIMEOUT_SECONDS":"30","BLOOD_WORKERS":"8",**pg_env}

def setup_schema10(old_binary,root,env,port,browser,pg):
    rc,out,err=run_operator(old_binary,"migrate",root,env)
    assert rc==0,(rc,out,err)
    assert version(root,pg)==10
    rc,proof,err=run_operator(old_binary,"bootstrap-owner",root,env)
    assert rc==0,(rc,proof,err)
    proof=proof.strip()
    with bench.process([old_binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
        base,_=browser.login(proof,60)
        for path in ("general","work/item"):
            st,raw,_=browser.call(base+"/channels","POST",{"path":path})
            assert st==200,(st,raw)
        st,raw,_=browser.call(base+"/messages","POST",{"channel":"general","text":"before upgrade"})
        assert st==200,(st,raw)
        mid=json.loads(raw)["message"]["id"]
    assert proc.returncode==0,proc.returncode
    return base,mid

def assert_checksums(root,pg,versions):
    got=history(root,pg)
    exp=EXPECTED[bool(pg)]
    for v in versions:
        assert got.get(v)==exp[v][0],(v,got.get(v),exp[v][0])
    return {v:{"checksum":exp[v][0],"catalog_hash":exp[v][1]} for v in versions}

def serve_read_write(binary,root,env,port,browser,existing,label):
    with bench.process([binary,"serve"],root,env,port,60,grace=20) as (proc,*_):
        session=browser.json_call("/api/session")
        assert session.get("state")=="signedIn",(label,session.get("state"))
        base=session["workspaces"][0]["apiBase"]
        st,raw,_=browser.call(base+"/messages/"+existing)
        assert st==200,(label,st,raw[:200])
        assert json.loads(raw)["message"]["text"]=="before upgrade"
        st,raw,_=browser.call(base+"/messages","POST",{"channel":"general","text":"written by "+label})
        assert st in (200,201),(label,st,raw[:200])
        written=json.loads(raw)["message"]
        assert written["text"]=="written by "+label
        return written["id"]

def scenario_direct(a,provider,pg,pg_env):
    with tempfile.TemporaryDirectory(dir=a.scratch,prefix="mig-direct-data-") as raw:
        root=Path(raw); port=bench.free_port(); browser=bench.Browser(port)
        env=env_for(root,provider,pg_env,port)
        base,mid=setup_schema10(a.old_binary.resolve(),root,env,port,browser,pg)
        # upgrade directly from 10 to 12 (applies 11 then 12 in order)
        rc,out,err=run_operator(a.new_binary.resolve(),"migrate",root,env)
        assert rc==0,(rc,out,err)
        assert version(root,pg)==12,version(root,pg)
        hashes=assert_checksums(root,pg,[11,12])
        assert table_exists(root,pg,"sync_entries")
        assert column_exists(root,pg,"messages","blind")
        msgs=execute(root,pg,"SELECT count(*) FROM messages WHERE message_id=?",(mid,))[0][0]
        channels=execute(root,pg,"SELECT count(*) FROM channels")[0][0]
        assert msgs==1 and channels==2,(msgs,channels)
        assert int(execute(root,pg,"SELECT count(*) FROM sync_entries")[0][0])==0
        rc,out,err=run_operator(a.new_binary.resolve(),"migrate",root,{**env,"BOARD_MIGRATIONS":"check"})
        assert rc==0,(rc,out,err)
        # old schema-10 binary must fail closed on schema 12
        old_check_rc,old_check_out,old_check_err=run_operator(a.old_binary.resolve(),"migrate",root,{**env,"BOARD_MIGRATIONS":"check"})
        old_auto_rc,old_auto_out,old_auto_err=run_operator(a.old_binary.resolve(),"migrate",root,env)
        assert old_check_rc!=0 and old_auto_rc!=0,(old_check_rc,old_auto_rc)
        assert "NEWER_SCHEMA current 12 app 10" in (old_check_out+old_check_err),(old_check_out,old_check_err)
        assert "NEWER_SCHEMA current 12 app 10" in (old_auto_out+old_auto_err),(old_auto_out,old_auto_err)
        old_serve="not-tried"
        try:
            with bench.process([a.old_binary.resolve(),"serve"],root,env,port,10,grace=10) as (proc,*_):
                old_serve="ready"
        except Exception as e:
            old_serve=f"refused:{type(e).__name__}"
        assert old_serve.startswith("refused:"),old_serve
        # new schema-12 binary still reads and writes upgraded data
        new_id=serve_read_write(a.new_binary.resolve(),root,env,port,browser,mid,"schema12")
        compat=None
        if a.compat_binary is not None:
            before=int(execute(root,pg,"SELECT count(*) FROM messages")[0][0])
            compat_id=serve_read_write(a.compat_binary.resolve(),root,env,port,browser,mid,"schema10-compat")
            after=int(execute(root,pg,"SELECT count(*) FROM messages")[0][0])
            assert after==before+1,(before,after)
            assert version(root,pg)==12,version(root,pg)
            assert table_exists(root,pg,"sync_entries")
            compat={"binary":str(a.compat_binary.resolve()),"ready":True,"read":True,"write":True,
                    "messages_before":before,"messages_after":after,"written_id":compat_id}
        print(json.dumps({"database":"PG18 TLS/SCRAM" if pg else "SQLite","mode":"10->12-direct",
            "from":10,"to":12,"migrate_rc":rc,"messages_preserved":msgs,"channels_preserved":channels,
            "new_checksums":hashes,"new_migrate_check_rc":0,"new_serve_read_write":True,"new_message_id":new_id,
            "old_binary_migrate_check_rc":old_check_rc,"old_binary_migrate_check_out":(old_check_out+old_check_err).strip(),
            "old_binary_migrate_auto_rc":old_auto_rc,"old_binary_migrate_auto_out":(old_auto_out+old_auto_err).strip(),
            "old_binary_serve":old_serve,"compat":compat}),flush=True)

def scenario_via11(a,provider,pg,pg_env):
    if pg:
        execute(None,pg,"DROP SCHEMA public CASCADE")
        execute(None,pg,"CREATE SCHEMA public")
    with tempfile.TemporaryDirectory(dir=a.scratch,prefix="mig-via11-data-") as raw:
        root=Path(raw); port=bench.free_port(); browser=bench.Browser(port)
        env=env_for(root,provider,pg_env,port)
        base,mid=setup_schema10(a.old_binary.resolve(),root,env,port,browser,pg)
        # explicit 10 -> 11 step using Relay schema-11 binary
        rc11,out11,err11=run_operator(a.mid_binary.resolve(),"migrate",root,env)
        assert rc11==0,(rc11,out11,err11)
        v11=version(root,pg)
        assert v11==11,(v11,out11,err11)
        assert_checksums(root,pg,[11])
        assert column_exists(root,pg,"messages","blind")
        assert not table_exists(root,pg,"sync_entries")
        msgs11=execute(root,pg,"SELECT count(*) FROM messages WHERE message_id=?",(mid,))[0][0]
        assert msgs11==1
        mid_id=serve_read_write(a.mid_binary.resolve(),root,env,port,browser,mid,"schema11")
        # explicit 11 -> 12 step
        rc12,out12,err12=run_operator(a.new_binary.resolve(),"migrate",root,env)
        assert rc12==0,(rc12,out12,err12)
        v12=version(root,pg)
        assert v12==12,v12
        hashes=assert_checksums(root,pg,[11,12])
        assert table_exists(root,pg,"sync_entries")
        msgs=execute(root,pg,"SELECT count(*) FROM messages WHERE message_id IN (?,?)",(mid,mid_id))[0][0]
        channels=execute(root,pg,"SELECT count(*) FROM channels")[0][0]
        assert msgs==2 and channels==2,(msgs,channels)
        rc,out,err=run_operator(a.new_binary.resolve(),"migrate",root,{**env,"BOARD_MIGRATIONS":"check"})
        assert rc==0,(rc,out,err)
        new_id=serve_read_write(a.new_binary.resolve(),root,env,port,browser,mid,"schema12-after11")
        print(json.dumps({"database":"PG18 TLS/SCRAM" if pg else "SQLite","mode":"10->11->12",
            "step_10_11_rc":rc11,"version_after_11":v11,"schema11_read_write":True,"step_11_12_rc":rc12,
            "version_after_12":v12,"messages_preserved":msgs,"channels_preserved":channels,
            "checksums":hashes,"new_migrate_check_rc":0,"new_serve_read_write":True,
            "written_by_11_id":mid_id,"written_by_12_id":new_id}),flush=True)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--old-binary",type=Path,required=True)
    ap.add_argument("--mid-binary",type=Path)
    ap.add_argument("--new-binary",type=Path,required=True)
    ap.add_argument("--compat-binary",type=Path)
    ap.add_argument("--revision",required=True)
    ap.add_argument("--auth-venv",type=Path,required=True)
    ap.add_argument("--pg-native",type=Path,required=True)
    ap.add_argument("--scratch",type=Path,required=True)
    ap.add_argument("--postgres",action="store_true")
    a=ap.parse_args(); os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=a.scratch,prefix="mig-provider-") as pack, \
         database(a.pg_native,a.postgres) as (pg_env,pg):
        provider=Path(pack); bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.auth_venv.resolve(),revision=a.revision),provider)
        scenario_direct(a,provider,pg,pg_env)
        if a.mid_binary is not None:
            scenario_via11(a,provider,pg,pg_env)

if __name__=="__main__": main()
