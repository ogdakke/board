#!/usr/bin/env python3
"""Actual root listener startup, signed fixture, tasks and persistence on all four providers.
All credentials disposable and loopback; never actual AWS/Google.
"""
import argparse,contextlib,json,os,pathlib,secrets,shutil,subprocess,sys,tempfile
from types import SimpleNamespace
from urllib.parse import quote,urlencode
repo=pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0,str(repo/"tests/perf"));import bench
sys.path.insert(0,str(repo/"tests/d2"));from fixture import cluster
sys.path.insert(0,str(repo/"tests/c5"));from test_s3_probe import LocalServer,BUCKET,REGION
import psycopg
from psycopg import sql

@contextlib.contextmanager
def database(pg_path,postgres):
    if not postgres:
        yield {"BOARD_DB_DRIVER":"sqlite"}
        return
    with cluster(pg_path) as (admin,_):
        def pg_conn(c):
            return psycopg.connect(host=c["host"],hostaddr=c["hostaddr"],port=c["port"],dbname=c["database"],user=c["user"],password=c["password"],sslmode="verify-full",sslrootcert=c["ca"],channel_binding="require",autocommit=True)
        runtime=dict(admin,user="plasma_runtime",database="plasma_fixture",password=secrets.token_urlsafe(36))
        with pg_conn(admin) as db:
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(runtime["user"]),sql.Literal(runtime["password"])))
            db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(runtime["database"]),sql.Identifier(runtime["user"])))
            db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(runtime["database"])))
        dsn="postgresql://"+quote(runtime["user"],safe="")+":"+quote(runtime["password"],safe="")+"@"+runtime["host"]+":"+str(runtime["port"])+"/"+runtime["database"]+"?"+urlencode({"hostaddr":runtime["hostaddr"],"sslmode":"verify-full","sslrootcert":runtime["ca"]})
        yield {"BOARD_DB_DRIVER":"postgres","BOARD_DB_URL":dsn}

@contextlib.contextmanager
def storage(weed,s3):
    if not s3:
        yield {"BOARD_STORAGE_DRIVER":"local"}
        return
    server=LocalServer(weed)
    try:
        yield {"BOARD_STORAGE_DRIVER":"s3","BOARD_S3_ENDPOINT":server.endpoint,"BOARD_S3_REGION":REGION,
               "BOARD_S3_BUCKET":BUCKET,"BOARD_S3_ADDRESSING":"path","BOARD_S3_PREFIX":"plasma-test",
               "BOARD_S3_ACCESS_KEY_ID":server.service[0],"BOARD_S3_SECRET_ACCESS_KEY":server.service[1]}
    finally:server.close()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--binary",required=True,type=pathlib.Path)
    parser.add_argument("--revision",required=True)
    parser.add_argument("--google-venv",required=True,type=pathlib.Path)
    parser.add_argument("--s3-venv",required=True,type=pathlib.Path)
    parser.add_argument("--pg-native",required=True,type=pathlib.Path)
    parser.add_argument("--weed",required=True,type=pathlib.Path)
    parser.add_argument("--scratch",required=True,type=pathlib.Path)
    parser.add_argument("--only",choices=["sqlite-local","sqlite-s3","pg-local","pg-s3"])
    parser.add_argument("--mode",choices=["single","shared"],help="explicit test mode; default preserves historical fixture modes")
    a=parser.parse_args();a.binary=a.binary.resolve();a.scratch=a.scratch.resolve()
    if a.mode=="shared" and a.only!="pg-s3":parser.error("shared mode requires --only pg-s3")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=a.scratch,prefix="provider-pack-") as raw:
        providers=pathlib.Path(raw)
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.google_venv.resolve(),revision=a.revision),providers)
        s3_path=providers/"s3";s3_path.mkdir()
        source=a.s3_venv.resolve()
        shutil.copytree(source,s3_path/"venv",symlinks=False,ignore=lambda path,names:["lib64"] if pathlib.Path(path)==source and "lib64" in names else [])
        shutil.copyfile(repo/"src/storage/s3/helper.py",s3_path/"helper.py")
        mcp_path=providers/"mcp";mcp_path.mkdir()
        oauth_venv=a.google_venv.resolve()
        shutil.copytree(oauth_venv,mcp_path/"venv",symlinks=False,ignore=lambda path,names:["lib64"] if pathlib.Path(path)==oauth_venv and "lib64" in names else [])
        shutil.copyfile(repo/"src/auth/mcp/helper.py",mcp_path/"helper.py")
        shutil.copyfile(repo/"src/auth/mcp/authorization.py",mcp_path/"authorization.py")

        for pg in (False,True):
            for s3 in (False,True):
                name=("pg" if pg else "sqlite")+"-"+("s3" if s3 else "local")
                if a.only and a.only!=name:continue
                with tempfile.TemporaryDirectory(dir=a.scratch,prefix=name+"-") as data,database(a.pg_native,pg) as db,storage(a.weed,s3) as blob:
                    root=pathlib.Path(data);port=bench.free_port();browser=bench.Browser(port)
                    env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":str(root),
                        "LD_LIBRARY_PATH":os.environ.get("LD_LIBRARY_PATH",""),
                        "BOARD_DATA_DIR":str(root/"data"),"BOARD_BIND":"127.0.0.1","BOARD_PORT":str(port),"BOARD_PUBLIC_URL":browser.origin,
                        "BOARD_AUTH_PROVIDER_ROOT":str(providers),"BOARD_MCP_ENABLED":"true","BOARD_GOOGLE_CLIENT_ID":"perf-fixture.apps.googleusercontent.com",
                        "BOARD_GOOGLE_CLIENT_SECRET":secrets.token_urlsafe(32),"BOARD_AUTH_SESSION_KEY":secrets.token_urlsafe(32),
                        "BOARD_AUTH_CURSOR_KEY":secrets.token_urlsafe(32),"BOARD_MIGRATIONS":"auto","BOARD_REQUEST_TIMEOUT_SECONDS":"30","BLOOD_WORKERS":"8",
                        **db,**blob}
                    env["BOARD_MODE"]=a.mode or ("shared" if pg and s3 else "single")
                    bench.operator(a.binary,"migrate",root,env,60)
                    proof=bench.operator(a.binary,"bootstrap-owner",root,env,60).decode().strip()
                    def op(command, payload, expected, override=None):
                        result=subprocess.run([a.binary,command],cwd=root,env={**env,**(override or {})},input=json.dumps(payload).encode(),capture_output=True,timeout=60)
                        assert result.returncode==expected,(command,result.returncode)
                        return result.stdout
                    fixture_client={"clientId":"fixture-connector","displayName":"Fixture connector","redirectUris":["http://127.0.0.1:38080/callback"],"scopes":["board:read"]}
                    op("mcp-client-provision",fixture_client,78,{"BOARD_MCP_ENABLED":"false"})
                    actor=json.loads(op("mcp-client-provision",fixture_client,0))
                    assert set(actor)=={"clientId","actorId"} and actor["clientId"]==fixture_client["clientId"]
                    op("mcp-client-provision",fixture_client,70)
                    op("mcp-client-disable",{"clientId":fixture_client["clientId"]},0,{"BOARD_MCP_ENABLED":"false"})
                    op("mcp-client-disable",{"clientId":fixture_client["clientId"]},66,{"BOARD_MCP_ENABLED":"false"})
                    with bench.process([a.binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
                        base,_=browser.login(proof,60)
                        meta=browser.json_call("/.well-known/oauth-authorization-server")
                        assert meta["issuer"]==browser.origin
                        resource=browser.json_call("/.well-known/oauth-protected-resource/mcp")
                        assert resource["resource"]==browser.origin+"/mcp"
                        status,_,_=bench.request(port,"/mcp","POST",b'{"jsonrpc":"2.0","id":1,"method":"ping"}',{"Content-Type":"application/json","Accept":"application/json, text/event-stream","MCP-Protocol-Version":"2026-07-28","Mcp-Method":"ping"},30)
                        assert status==401, f"unauthenticated MCP returned {status}"

                        ch=browser.json_call(base+"/channels","POST",{"path":"integration"})
                        assert ch["channel"]["path"]=="integration"
                        payload=bytes(range(256))*102400 # 25 MiB: exactly the default upload.max_bytes
                        headers=browser.headers(True)
                        headers.update({"Content-Type":"application/octet-stream","X-Board-Channel":"integration","X-Board-Filename":"probe.bin"})
                        status,raw,_=bench.request(port,base+"/attachments","POST",payload,headers,30)
                        assert status==200, f"upload status {status}"
                        attachment=json.loads(raw)
                        assert set(attachment)=={"id","name","type","size"} and attachment["size"]==len(payload)
                        attachment_url=base+"/attachments/"+quote(attachment["id"],safe="")
                        status,data,_=bench.request(port,attachment_url,headers=browser.headers(),timeout=30)
                        assert status==200 and data==payload
                        assert bench.request(port,attachment_url,timeout=30)[0]==401
                        status,data,_=bench.request(port,attachment_url,headers={**browser.headers(),"Range":"bytes=3-9"},timeout=30)
                        assert status==206 and data==payload[3:10]
                        linked=browser.json_call(base+"/messages","POST",{"channel":"integration","text":"actual linked binary","id":"provider-attachment","attachments":[attachment["id"]]})["message"]
                        assert linked["attachments"]==[attachment]

                        m=browser.json_call(base+"/messages","POST",{"channel":"integration","text":"actual persisted thread","id":"provider-root"})["message"]
                        root_id=m["id"]
                        browser.json_call(base+"/messages","POST",{"re":root_id,"text":"actual reply","id":"provider-reply"})
                        first=browser.json_call(base+"/tasks","POST",{"channel":"integration","text":"first real task","id":"provider-task","claim":True,"lease":3600})
                        task=first["task"];task_id=task["id"];proof=first["claim"]
                        assert task["task"]["state"]=="claimed" and proof["epoch"]>0
                        second=browser.json_call(base+"/tasks","POST",{"channel":"integration","text":"dependent task","needs":[task_id]})["task"]
                        second_id=second["id"]
                        assert second["task"]["state"]=="waiting"
                        browser.json_call(base+"/tasks/"+task_id+"/complete","POST",{"epoch":proof["epoch"],"token":proof["token"],"result":"verified"})
                        assert browser.json_call(base+"/messages/"+second_id)["message"]["task"]["state"]=="ready"
                    assert proc.returncode==0
                    env["BOARD_MIGRATIONS"]="check"
                    with bench.process([a.binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
                        thread=browser.json_call(base+"/messages/"+root_id)
                        assert thread["message"]["text"]=="actual persisted thread" and thread["replies"][0]["text"]=="actual reply"
                        assert browser.json_call(base+"/messages/"+task_id)["message"]["task"]["state"]=="completed"
                        assert browser.json_call(base+"/messages/"+second_id)["message"]["task"]["state"]=="ready"
                        assert browser.json_call(base+"/messages/"+linked["id"])["message"]["attachments"]==[attachment]
                        status,data,_=bench.request(port,attachment_url,headers=browser.headers(),timeout=30)
                        assert status==200 and data==payload
                    assert proc.returncode==0
                    if pg:assert not (root/"data"/"board.sqlite3").exists(), "DB fallback"
                    print(name,"actual startup/login/channel/post/reply/task/attachment bytes/range/restart and MCP public metadata + unauthenticated denial PASS; actual bearer tool calls separate M2 fixture",flush=True)
if __name__=="__main__":main()
