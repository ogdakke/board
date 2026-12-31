#!/usr/bin/env python3
"""Actual native TCP OAuth consent with 10, 50 and 100 synthetic channels.

No production endpoints, credential seeds, event capture, or server restarts.
The upstream Google proof transport alone is the established signed fixture.
"""
import argparse
import base64
import hashlib
import json
import os
import pathlib
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit
REPO=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(REPO/"tests/perf"))
import bench

def native_dom(module, owner, session, count, client, callback, scopes, counts, existing=False, expires=None):
    """Run the actual served script/session against jsdom, then the native POST."""
    verifier=secrets.token_urlsafe(48)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    resource=owner.origin+"/mcp"
    params={"response_type":"code","client_id":client,"redirect_uri":callback,"scope":" ".join(scopes),
        "state":secrets.token_urlsafe(24),"resource":resource,"code_challenge":challenge,"code_challenge_method":"S256"}
    path="/oauth/authorize?"+urlencode(params)
    before=counts()
    status,html,_=owner.call(path)
    assert status==200
    status,script,_=owner.call("/oauth/consent.js")
    assert status==200
    payload=json.dumps(dict(html=html.decode(),script=script.decode(),url=owner.origin+path,session=session,count=count,existing=existing,expires=expires))
    result=subprocess.run(["node",str(REPO/"tests/coordinator/consent-picker-dom.mjs"),str(module)],
        input=payload,text=True,stdout=subprocess.PIPE,timeout=60,check=True)
    values=json.loads(result.stdout)
    assert counts()==before, "review produced database changes"
    headers=owner.headers();headers.update({"Content-Type":"application/x-www-form-urlencoded","Origin":owner.origin})
    def submit(values):
        return bench.request(owner.port,"/oauth/authorize","POST",urlencode(values).encode(),headers,30)
    if values["decision"]=="approve" and not existing:
        for bad in (dict(values,csrf="invalid-csrf"),dict(values,channels="e0:32")):
            status,_,_=submit(bad)
            assert status in (400,403)
            assert counts()==before
    status,_,h=submit(values)
    assert status==303
    loc=urlsplit(dict((k.lower(),v) for k,v in h)["location"])
    actual=parse_qs(loc.query)
    assert actual["state"]==[params["state"]] and actual["iss"]==[owner.origin]
    if values["decision"]=="deny":
        assert actual["error"]==["access_denied"]
        assert counts()==before
    else:
        assert counts()==[before[0]+(not existing),before[1]+(0 if existing else 3),before[2]+1]
        token=dict(grant_type="authorization_code",client_id=client,redirect_uri=callback,
            code=actual["code"][0],code_verifier=verifier,resource=resource)
        status,body,_=bench.request(owner.port,"/oauth/token","POST",urlencode(token).encode(),
            {"Content-Type":"application/x-www-form-urlencoded"},30)
        assert status==200
        issued=json.loads(body)
        assert issued["access_token"] and issued["refresh_token"]
        assert 0<issued["expires_in"]<=3600
        if expires:
            assert issued["expires_in"]<=max(0,(expires-int(time.time()*1000))//1000)+2
    decision=("existing finite review then approve" if expires else "existing persistent review then deny") if existing else values["decision"]
    print(f"Native HTTP + exact embedded JS DOM: {count} channels, {decision}, no writes before submit",flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--binary",required=True,type=pathlib.Path)
    parser.add_argument("--venv",required=True,type=pathlib.Path)
    parser.add_argument("--revision",required=True)
    parser.add_argument("--scratch",required=True,type=pathlib.Path)
    parser.add_argument("--dom-module",type=pathlib.Path,
        help="optional absolute pinned jsdom CJS entry point (for example node_modules/jsdom/lib/api.js); use DOM-only instead of Chromium")
    a=parser.parse_args()
    if a.dom_module:
        a.dom_module=a.dom_module.resolve(strict=True)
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
            if a.dom_module:
                session=owner.json_call("/api/session")
                scopes=["board:read","message:write"]
                callback="http://127.0.0.1:38080/callback"
            for n in (10,50,100):
                for path in paths[seeded:n]:owner.json_call(base+"/channels","POST",{"path":path})
                seeded=n
                assert query("SELECT count(*) FROM channels")==[(n,)]
                if a.dom_module:
                    client=bench.dcr_register(owner,f"Fixture assistant {n}",callback,scopes)
                    native_dom(a.dom_module,owner,session,n,client,callback,scopes,counts)
                else:
                    subprocess.run(["node",str(REPO/"tests/coordinator/consent-picker.mjs"),owner.origin,str(n)],check=True,timeout=180)
                if n!=100:assert counts()==before
            if a.dom_module:
                native_dom(a.dom_module,owner,session,100,client,callback,scopes,counts,existing=True)
            assert counts()==[1,3,1]
            assert query("SELECT persistent,expires_ms FROM delegations")==[(1,0)]
            if a.dom_module:
                # Model an existing pre-V10 finite grant without waiting or rewriting production state.
                finite=int(time.time()*1000)+20*60*1000
                with sqlite3.connect(db,timeout=5) as conn:
                    conn.execute("UPDATE delegations SET persistent=0,expires_ms=?",(finite,))
                native_dom(a.dom_module,owner,session,100,client,callback,scopes,counts,existing=True,expires=finite)
                assert counts()==[1,3,2]
                assert query("SELECT persistent,expires_ms FROM delegations")==[(0,finite)]
            assert query("SELECT pattern,permissions FROM grant_can_rules ORDER BY pattern")==[("*",0),("team-00",2),("team-00/",1)]
            assert query("SELECT COUNT(*) FROM grant_can_channels WHERE permissions<>0")==[(10,)]
            print("Independent SQLite readback: denied/review-only flows created no grant; final approval persisted exact 3 rules and 10 current channels")
        assert proc.returncode==0
if __name__=="__main__":main()
