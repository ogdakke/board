#!/usr/bin/env python3
"""Actual native TCP OAuth consent with 10, 50 and 100 synthetic channels.

No production endpoints, credential seeds, event capture, or server restarts.
The upstream Google proof transport alone is the established signed fixture.
"""
import argparse
import os
import pathlib
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
REPO=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(REPO/"tests/perf"))
import bench

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--binary",required=True,type=pathlib.Path)
    parser.add_argument("--venv",required=True,type=pathlib.Path)
    parser.add_argument("--revision",required=True)
    parser.add_argument("--scratch",required=True,type=pathlib.Path)
    a=parser.parse_args()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=a.scratch,prefix="consent-native-") as raw:
        root=pathlib.Path(raw);provider=root/"providers";provider.mkdir()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=REPO,fixture_venv=a.venv,revision=a.revision),provider)
        mcp=provider/"mcp";mcp.mkdir();shutil.copytree(provider/"google/venv",mcp/"venv")
        for name in ("helper.py","authorization.py"):
            (mcp/name).write_bytes(subprocess.check_output(["git","-C",str(REPO),"show",a.revision+":src/auth/mcp/"+name]))
        port=bench.free_port();owner=bench.Browser(port);binary=a.binary.absolute()
        env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":str(root),
            "LD_LIBRARY_PATH":os.environ.get("LD_LIBRARY_PATH",""),"BOARD_DATA_DIR":str(root/"data"),
            "BOARD_DB_DRIVER":"sqlite","BOARD_STORAGE_DRIVER":"local","BOARD_MODE":"single",
            "BOARD_BIND":"127.0.0.1","BOARD_PORT":str(port),"BOARD_PUBLIC_URL":owner.origin,
            "BOARD_AUTH_PROVIDER_ROOT":str(provider),"BOARD_MCP_ENABLED":"true",
            "BOARD_GOOGLE_CLIENT_ID":"fixture-google","BOARD_GOOGLE_CLIENT_SECRET":secrets.token_urlsafe(32),
            "BOARD_AUTH_SESSION_KEY":secrets.token_urlsafe(32),"BOARD_AUTH_CURSOR_KEY":secrets.token_urlsafe(32),
            "BOARD_MIGRATIONS":"auto","BOARD_REQUEST_TIMEOUT_SECONDS":"30","BLOOD_WORKERS":"8"}
        bench.operator(binary,"migrate",root,env,60);proof=bench.operator(binary,"bootstrap-owner",root,env,60).decode().strip()
        db=root/"data/board.sqlite3"
        def query(sql):
            with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True) as conn:return conn.execute(sql).fetchall()
        def counts():
            return [query("SELECT count(*) FROM "+t)[0][0] for t in ("delegations","grant_can_rules","mcp_oauth_codes")]
        with bench.process([binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
            base,_=owner.login(proof,60)
            assert query("SELECT count(*) FROM channels")==[(0,)]
            before=counts();assert before==[0,0,0]
            paths=[path for i in range(10) for path in [f"team-{i:02}"]+[f"team-{i:02}/topic-{j:02}" for j in range(1,10)]]
            seeded=0
            for n in (10,50,100):
                for path in paths[seeded:n]:owner.json_call(base+"/channels","POST",{"path":path})
                seeded=n
                assert query("SELECT count(*) FROM channels")==[(n,)]
                subprocess.run(["node",str(REPO/"tests/coordinator/consent-picker.mjs"),owner.origin,str(n)],check=True,timeout=180)
                if n!=100:assert counts()==before
            assert counts()==[1,3,1]
            assert query("SELECT pattern,permissions FROM grant_can_rules ORDER BY pattern")==[("*",0),("team-00",2),("team-00/",1)]
            assert query("SELECT COUNT(*) FROM grant_can_channels WHERE permissions<>0")==[(10,)]
            print("Independent SQLite readback: denied/review-only flows created no grant; final approval persisted exact 3 rules, 10 current channels, 1 code")
        assert proc.returncode==0
if __name__=="__main__":main()
