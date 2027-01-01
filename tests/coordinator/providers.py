#!/usr/bin/env python3
"""Actual root listener startup, signed fixture, tasks and persistence on all four providers.
All credentials disposable and loopback; never actual AWS/Google.
"""
import argparse,base64,contextlib,hashlib,json,os,pathlib,secrets,shutil,sqlite3,subprocess,sys,tempfile
from types import SimpleNamespace
from urllib.parse import parse_qs,quote,urlencode,urlsplit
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


def db_query(root,env,pg,statement,params=()):
    if pg:
        import psycopg
        with psycopg.connect(env["BOARD_DB_URL"],autocommit=True) as db:
            cur=db.execute(statement.replace("?","%s"),params)
            return cur.fetchall() if cur.description else []
    with sqlite3.connect(root/"data"/"board.sqlite3",timeout=10) as db:
        db.execute("PRAGMA foreign_keys=ON")
        cur=db.execute(statement,params); rows=cur.fetchall() if cur.description else []
        db.commit(); return rows

def check_direct_uploads(owner,browser,base,port,root,env,pg,ws):
    """Board direct-upload flow and negative cases on the actual listener."""
    member=None
    def call(actor,path,method="POST",payload=None,headers=None):
        h=actor.headers(method!="GET")
        if headers:h.update(headers)
        body=json.dumps(payload).encode() if payload is not None else None
        try:return bench.request(port,path,method,body,h,30)
        except Exception:
            raise
    def json_call(actor,path,method="POST",payload=None):
        st,raw,_=call(actor,path,method,payload)
        assert st in (200,201),(path,st,raw[:300])
        return json.loads(raw)
    def start(actor,payload):
        st,raw,_=call(actor,base+"/attachments/uploads","POST",payload)
        assert st==200,(st,raw[:300])
        ticket=json.loads(raw)
        assert set(ticket)=={"id","url","headers","expiresAt"},ticket
        assert len(ticket["id"])==22 and ticket["id"][0]!="-",ticket
        assert "content-type" in ticket["headers"] and "x-board-upload" in ticket["headers"],ticket
        assert ticket["url"].startswith(browser.origin+"/workspaces/"+ws+"/attachments/uploads/"),ticket
        return ticket
    def put(ticket,data):
        parsed=urlsplit(ticket["url"])
        assert parsed.netloc==browser.origin.split("//",1)[1],ticket
        st,raw,_=bench.request(port,parsed.path,"PUT",data,dict(ticket["headers"]),30)
        return st,raw
    def finish(actor,upload_id,payload=None):
        return call(actor,base+"/attachments/uploads/"+upload_id,"POST",payload if payload is not None else {})

    # Enrollment of a separate member is needed only for wrong-owner checks.
    invitation=owner.json_call("/api/invitations/issue","POST",{"workspaceId":ws,"role":"member","email":"member@example.invalid"})
    member=bench.Browser(port); member.csrf=member.json_call("/api/session")["csrf"]
    invite=member.json_call("/auth/google/start","POST",{"enrollment":"invite","workspaceId":ws,"token":invitation["token"]})
    state=parse_qs(urlsplit(invite["authorizationUrl"]).query)["state"][0]
    st,_,_=member.call("/auth/google/callback?"+urlencode({"state":state,"code":"member"}))
    assert st==303
    info=member.json_call("/api/session"); assert info["state"]=="signedIn"; member.csrf=info["csrf"]
    assert info["actor"]["id"]!=owner.json_call("/api/session")["actor"]["id"]

    data=b"direct upload bytes"
    digest=base64.b64encode(hashlib.sha256(data).digest()).decode()
    ticket=start(owner,{"name":"screens/run.bin","type":"Application/Octet-Stream; charset=binary","size":len(data),"sha256":digest})
    assert ticket["headers"]["content-type"]=="application/octet-stream",ticket
    # Before bytes: finish is 409 not_uploaded and metadata is hidden.
    st,raw,_=finish(owner,ticket["id"])
    assert st==409 and json.loads(raw)["error"]["code"]=="not_uploaded",(st,raw)
    st,_,_=bench.request(port,base+"/attachments/"+ticket["id"],"GET",None,browser.headers(),30)
    assert st==404,st
    st,raw=put(ticket,data); assert st==200,(st,raw[:200])
    first=finish(owner,ticket["id"])
    assert first[0]==201,(first[0],first[1][:300])
    made=json.loads(first[1])["attachment"]
    assert made=={"id":ticket["id"],"name":"run.bin","type":"application/octet-stream","size":len(data)},made
    # Double completion is idempotent and answers the same attachment.
    second=finish(owner,ticket["id"])
    assert second[0]==201 and json.loads(second[1])==json.loads(first[1]),(second[0],second[1][:300])
    st,got,_=bench.request(port,base+"/attachments/"+ticket["id"],"GET",None,browser.headers(),30)
    assert st==200 and got==data,(st,got[:100])
    listed=browser.json_call(base+"/channels?limit=500")
    assert all(c["path"]!="plasma-direct-uploads" for c in listed["channels"]), listed
    linked=browser.json_call(base+"/messages","POST",{"channel":"integration","text":"direct upload post","id":"provider-direct-upload","attachments":[ticket["id"]]})["message"]
    assert linked["attachments"]==[made],linked
    assert db_query(root,env,pg,"SELECT status FROM attachments WHERE workspace_id=? AND attachment_id=?",(ws,ticket["id"]))[0][0]=="attached"

    # Wrong owner cannot finish or discover the upload; owner can still finish.
    owned=start(owner,{"name":"owned.bin","type":"application/octet-stream","size":4})
    assert put(owned,b"safe")[0]==200
    st,raw,_=finish(member,owned["id"])
    assert st==404 and json.loads(raw)["error"]["code"]=="upload_not_found",(st,raw)
    assert finish(owner,owned["id"])[0]==201

    # Size mismatch and checksum mismatch are rejected and stay quarantined.
    sized=start(owner,{"name":"short.bin","type":"application/octet-stream","size":5})
    assert put(sized,b"tiny")[0]==200
    st,raw,_=finish(owner,sized["id"])
    assert st==400 and json.loads(raw)["error"]["code"]=="size_mismatch",(st,raw)
    expected_digest=base64.b64encode(hashlib.sha256(b"good").digest()).decode()
    hashed=start(owner,{"name":"hash.bin","type":"application/octet-stream","size":4,"sha256":expected_digest})
    assert put(hashed,b"evil")[0]==200
    st,raw,_=finish(owner,hashed["id"])
    assert st==400 and json.loads(raw)["error"]["code"]=="checksum_mismatch",(st,raw)

    # Expired pending upload cannot finish.
    expired=start(owner,{"name":"expired.bin","type":"application/octet-stream","size":4})
    assert put(expired,b"late")[0]==200
    db_query(root,env,pg,"UPDATE attachments SET expires_ms=? WHERE workspace_id=? AND attachment_id=?",(1,ws,expired["id"]))
    st,raw,_=finish(owner,expired["id"])
    assert st==404 and json.loads(raw)["error"]["code"]=="upload_not_found",(st,raw)

    # Abandoned upload cleanup: a later start expires the old pending row and
    # removes its stored object, marking the metadata deleted.
    abandoned=start(owner,{"name":"abandon.bin","type":"application/octet-stream","size":8})
    assert put(abandoned,b"orphaned")[0]==200
    object_key=db_query(root,env,pg,"SELECT object_key FROM attachments WHERE workspace_id=? AND attachment_id=?",(ws,abandoned["id"]))[0][0]
    if env["BOARD_STORAGE_DRIVER"]=="local":
        local_path=root/"data"/"objects"/"objects"/"v1"/object_key[11:13]/object_key[14:]
        assert local_path.is_file(),local_path
    else:
        import boto3
        from botocore.config import Config as BotoConfig
        s3=boto3.client("s3",endpoint_url=env["BOARD_S3_ENDPOINT"],region_name=env["BOARD_S3_REGION"],
            aws_access_key_id=env["BOARD_S3_ACCESS_KEY_ID"],aws_secret_access_key=env["BOARD_S3_SECRET_ACCESS_KEY"],
            config=BotoConfig(s3={"addressing_style":"path"}))
        s3_key=(env["BOARD_S3_PREFIX"]+"/" if env.get("BOARD_S3_PREFIX") else "")+object_key
        assert s3.head_object(Bucket=env["BOARD_S3_BUCKET"],Key=s3_key)["ContentLength"]==8
    db_query(root,env,pg,"UPDATE attachments SET expires_ms=? WHERE workspace_id=? AND attachment_id=?",(1,ws,abandoned["id"]))
    replacement=start(owner,{"name":"replacement.bin","type":"application/octet-stream","size":2})
    no_bytes=finish(owner,replacement["id"])
    assert no_bytes[0]==409 and json.loads(no_bytes[1])["error"]["code"]=="not_uploaded",no_bytes
    state=db_query(root,env,pg,"SELECT status FROM attachments WHERE workspace_id=? AND attachment_id=?",(ws,abandoned["id"]))[0][0]
    assert state=="deleted",state
    if env["BOARD_STORAGE_DRIVER"]=="local":
        assert not local_path.exists(),local_path
    else:
        from botocore.exceptions import ClientError
        try:
            s3.head_object(Bucket=env["BOARD_S3_BUCKET"],Key=s3_key)
        except ClientError as error:
            assert error.response["ResponseMetadata"]["HTTPStatusCode"]==404,error
        else:
            raise AssertionError("abandoned S3 object remained")

    # Limits: rejected before creating metadata.
    st,raw,_=call(owner,base+"/attachments/uploads","POST",{"name":"too.bin","type":"application/octet-stream","size":100*1024*1024+1})
    assert st==400 and json.loads(raw)["error"]["code"]=="invalid_request",(st,raw)
    st,raw,_=call(owner,base+"/attachments/uploads","POST",{"name":"zero.bin","type":"application/octet-stream","size":0})
    assert st==400 and json.loads(raw)["error"]["code"]=="invalid_request",(st,raw)
    st,raw,_=call(owner,base+"/attachments/uploads","POST",{"name":"bad.bin","type":"application/octet-stream","size":1,"sha256":"not-base64"})
    assert st==400 and json.loads(raw)["error"]["code"]=="invalid_request",(st,raw)
    return {"linked":made}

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
                    for removed in ("mcp-client-provision","mcp-client-disable"):
                        result=subprocess.run([a.binary,removed],cwd=root,env=env,input=b"{}",capture_output=True,timeout=60)
                        assert result.returncode!=0, "removed operator command remained available"
                    with bench.process([a.binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
                        base,_=browser.login(proof,60)
                        bench.dcr_register(browser,"Fixture connector","http://127.0.0.1:38080/callback",["board:read"])
                        meta=browser.json_call("/.well-known/oauth-authorization-server")
                        assert meta["issuer"]==browser.origin
                        resource=browser.json_call("/.well-known/oauth-protected-resource/mcp")
                        assert resource["resource"]==browser.origin+"/mcp"
                        status,_,_=bench.request(port,"/mcp","POST",b'{"jsonrpc":"2.0","id":1,"method":"ping"}',{"Content-Type":"application/json","Accept":"application/json, text/event-stream","MCP-Protocol-Version":"2026-07-28","Mcp-Method":"ping"},30)
                        assert status==401, f"unauthenticated MCP returned {status}"

                        ch=browser.json_call(base+"/channels","POST",{"path":"integration"})
                        assert ch["channel"]["path"]=="integration"
                        # Keep the matrix lean; the local SQLite lane covers the exact
                        # new HTTP max. S1/S2 separately exercise 100 MiB storage.
                        payload=bytes(range(256))*(409600 if name=="sqlite-local" else 102400)
                        headers=browser.headers(True)
                        headers.update({"Content-Type":"application/octet-stream","X-Board-Channel":"integration","X-Board-Filename":"probe.bin"})
                        status,raw,_=bench.request(port,base+"/attachments","POST",payload,headers,30)
                        assert status==201, f"upload status {status}"
                        attachment=json.loads(raw)["attachment"]
                        assert set(attachment)=={"id","name","type","size"} and attachment["size"]==len(payload)
                        attachment_url=base+"/attachments/"+quote(attachment["id"],safe="")
                        status,data,_=bench.request(port,attachment_url,headers=browser.headers(),timeout=30)
                        assert status==200 and data==payload
                        assert bench.request(port,attachment_url,timeout=30)[0]==401
                        status,data,_=bench.request(port,attachment_url,headers={**browser.headers(),"Range":"bytes=3-9"},timeout=30)
                        assert status==206 and data==payload[3:10]
                        linked=browser.json_call(base+"/messages","POST",{"channel":"integration","text":"actual linked binary","id":"provider-attachment","attachments":[attachment["id"]]})["message"]
                        assert linked["attachments"]==[attachment]
                        direct=check_direct_uploads(browser,browser,base,port,root,env,pg,base.rsplit("/",1)[1])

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
