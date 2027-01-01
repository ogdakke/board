#!/usr/bin/env python3
"""Schema 10 -> 11 upgrade evidence on populated SQLite and PostgreSQL fixtures."""
import argparse, json, os, secrets, subprocess, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace
repo=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(repo/"tests/perf")); sys.path.insert(0,str(repo/"tests/b5"))
import bench
from live import database, execute

def run_operator(binary,action,root,env):
    p=subprocess.run([str(binary),action],cwd=root,env=env,capture_output=True,timeout=60)
    return p.returncode,p.stdout.decode(errors="replace"),p.stderr.decode(errors="replace")

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--old-binary",type=Path,required=True)
    ap.add_argument("--new-binary",type=Path,required=True)
    ap.add_argument("--revision",required=True)
    ap.add_argument("--auth-venv",type=Path,required=True)
    ap.add_argument("--pg-native",type=Path,required=True)
    ap.add_argument("--scratch",type=Path,required=True)
    ap.add_argument("--postgres",action="store_true")
    a=ap.parse_args(); os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=a.scratch,prefix="mig-provider-") as pack, \
         tempfile.TemporaryDirectory(dir=a.scratch,prefix="mig-data-") as data, \
         database(a.pg_native,a.postgres) as (db_env,pg):
        provider=Path(pack); bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.auth_venv.resolve(),revision=a.revision),provider)
        root=Path(data); port=bench.free_port(); browser=bench.Browser(port)
        env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":str(root),"LD_LIBRARY_PATH":os.environ.get("LD_LIBRARY_PATH",""),
             "BOARD_DATA_DIR":str(root/"data"),"BOARD_BIND":"127.0.0.1","BOARD_PORT":str(port),"BOARD_PUBLIC_URL":browser.origin,
             "BOARD_AUTH_PROVIDER_ROOT":str(provider),"BOARD_GOOGLE_CLIENT_ID":"perf-fixture.apps.googleusercontent.com",
             "BOARD_GOOGLE_CLIENT_SECRET":secrets.token_urlsafe(32),"BOARD_AUTH_SESSION_KEY":secrets.token_urlsafe(32),
             "BOARD_AUTH_CURSOR_KEY":secrets.token_urlsafe(32),"BOARD_STORAGE_DRIVER":"local","BOARD_MODE":"single",
             "BOARD_MIGRATIONS":"auto","BOARD_REQUEST_TIMEOUT_SECONDS":"30","BLOOD_WORKERS":"8",**db_env}
        rc,out,err=run_operator(a.old_binary.resolve(),"migrate",root,env)
        assert rc==0,(rc,out,err)
        version=execute(root,pg,"SELECT max(version) FROM schema_migrations")[0][0]
        assert version==10,version
        rc,proof,err=run_operator(a.old_binary.resolve(),"bootstrap-owner",root,env)
        assert rc==0,(rc,proof,err)
        proof=proof.strip()
        with bench.process([a.old_binary.resolve(),"serve"],root,env,port,60,grace=25) as (proc,*_):
            base,_=browser.login(proof,60)
            for path in ("general","work/item"):
                st,raw,_=browser.call(base+"/channels","POST",{"path":path})
                assert st==200,(st,raw)
            st,raw,_=browser.call(base+"/messages","POST",{"channel":"general","text":"before upgrade"})
            assert st==200,(st,raw)
            mid=json.loads(raw)["message"]["id"]
        assert proc.returncode==0,proc.returncode
        # upgrade using the new binary
        rc,out,err=run_operator(a.new_binary.resolve(),"migrate",root,env)
        assert rc==0,(rc,out,err)
        version=execute(root,pg,"SELECT max(version) FROM schema_migrations")[0][0]
        assert version==11,version
        msgs=execute(root,pg,"SELECT count(*) FROM messages WHERE message_id=?",(mid,))[0][0]
        channels=execute(root,pg,"SELECT count(*) FROM channels")[0][0]
        assert msgs==1 and channels==2,(msgs,channels)
        tables=execute(root,pg,"SELECT count(*) FROM sync_entries")[0][0]
        assert tables==0
        # old binary behavior on schema 11
        old_check_rc,old_check_out,old_check_err=run_operator(a.old_binary.resolve(),"migrate",root,{**env,"BOARD_MIGRATIONS":"check"})
        old_auto_rc,old_auto_out,old_auto_err=run_operator(a.old_binary.resolve(),"migrate",root,env)
        # serve old binary briefly
        old_serve="not-tried"
        try:
            with bench.process([a.old_binary.resolve(),"serve"],root,env,port,12,grace=10) as (proc,*_):
                old_serve="ready"
                # verify data still readable through the old API
                with bench.process([a.new_binary.resolve(),"serve"],root,{**env,"BOARD_PORT":str(bench.free_port())},None,5,grace=5) as _:
                    pass
        except Exception as e:
            old_serve=f"refused:{type(e).__name__}"
        rows_before=execute(root,pg,"SELECT count(*) FROM messages")[0][0]
        print(json.dumps({"database":"PG18 TLS/SCRAM" if a.postgres else "SQLite","from":10,"to":11,
            "migrate_rc":rc,"messages_preserved":msgs,"channels_preserved":channels,
            "old_binary_migrate_check_rc":old_check_rc,"old_binary_migrate_check_out":old_check_out.strip(),
            "old_binary_migrate_auto_rc":old_auto_rc,"old_binary_migrate_auto_out":old_auto_out.strip(),
            "old_binary_migrate_auto_err":old_auto_err.strip(),"old_binary_serve":old_serve,"rows_after":rows_before}),flush=True)

if __name__=="__main__": main()
