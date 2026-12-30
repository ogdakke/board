#!/usr/bin/env python3
"""Fresh native typing-only MCP acceptance via actual DCR and exact can consent.
No external endpoints, real user tokens, event replay or restart harness.
"""
import argparse,json,os,secrets,shutil,subprocess,sys,tempfile
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode
repo=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(repo/"tests/perf"));import bench

def suite(owner,base,port):
    for channel in ("alpha","beta"):
        owner.json_call(base+"/channels","POST",{"path":channel})
    a=owner.json_call(base+"/messages","POST",{"channel":"alpha","text":"typing fixture alpha"})["message"]["id"]
    b=owner.json_call(base+"/messages","POST",{"channel":"beta","text":"typing fixture beta"})["message"]["id"]
    child=owner.json_call(base+"/messages","POST",{"re":a,"text":"nested typing target"})["message"]["id"]
    resource=owner.origin+"/mcp";redirect="http://127.0.0.1:38080/callback"
    def issue(name,scopes,rights):
        client=bench.dcr_register(owner,name,redirect,scopes)
        q,verifier,code=bench.dcr_enroll(owner,client,redirect,scopes,channels=rights)
        fields={"grant_type":"authorization_code","client_id":client,"redirect_uri":redirect,"resource":resource,"code":code,"code_verifier":verifier}
        status,raw,_=bench.request(port,"/oauth/token","POST",urlencode(fields).encode(),{"Content-Type":"application/x-www-form-urlencoded"},30)
        assert status==200, ("typing fixture authorization",status)
        return json.loads(raw)["access_token"]
    # Directly selected per-channel verbs, intentionally independent of the
    # requested endpoint scopes, from actual consent-created DCR grants.
    writer=issue("typing post only",["message:write"],"e0:2")
    reader=issue("typing read only",["board:read","message:write"],"e0:1")
    elsewhere=issue("typing elsewhere",["board:read"],"e1:1")
    both=issue("typing read and post",["board:read","message:write"],"e0:3")
    def rpc(token,method,args=None):
        headers={"Authorization":"Bearer "+token,"Content-Type":"application/json","Accept":"application/json, text/event-stream","MCP-Protocol-Version":"2026-07-28","Mcp-Method":method}
        if method=="tools/call":headers["Mcp-Name"]=args["name"]
        status,raw,_=bench.request(port,"/mcp","POST",json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}},**(args or {})}}).encode(),headers,30)
        assert status==200,("typing MCP HTTP",status)
        assert token.encode() not in raw
        data=json.loads(raw);assert data.get("id")==1 and "result" in data,"unexpected typing RPC failure"
        return data["result"]
    def tools(token):return {t["name"]:t for t in rpc(token,"tools/list")["tools"]}
    def tool(token,name,args=None):return rpc(token,"tools/call",{"name":name,"arguments":args or {}})
    def ok(token,name,args=None):
        r=tool(token,name,args)
        if r["isError"]:
            code=r["content"][0]["text"]
            raise AssertionError(("typing tool failed",name,code if code in {"not_found","forbidden","unavailable","invalid_request","unauthorized"} else "other"))
        return r["structuredContent"]
    def deny(token,name,args,reason):
        r=tool(token,name,args);assert r["isError"] is True and r["content"][0]["text"]==reason
    # Verify the actual consent projection, not an assumed index ordering.
    grants=owner.json_call("/api/grants/manage/"+base.rsplit("/",1)[-1])["grants"]
    maps=[g["can"] for g in grants]
    assert {"alpha":["post"]} in maps and {"alpha":["read"]} in maps and {"beta":["read"]} in maps and {"alpha":["read","post"]} in maps,("synthetic consent permission maps",maps)
    ok(writer,"board_post",{"channel":"alpha","text":"write-only permission control","idempotencyKey":"typing-post-control"})
    assert "board_typing" in tools(writer) and "board_typing_list" not in tools(writer)
    assert "board_typing_list" in tools(reader)
    assert "board_typing" not in tools(elsewhere)
    # Scope is not sufficient: an actual read-only can on alpha cannot start.
    deny(reader,"board_typing",{"id":a},"forbidden")
    deny(writer,"board_typing_list",{},"forbidden")
    # Even knowing a different thread's opaque ID cannot publish there.
    deny(writer,"board_typing",{"id":b},"not_found")
    hidden=ok(elsewhere,"board_typing_list");assert hidden["typing"]==[]
    assert ok(writer,"board_typing",{"id":child,"lease":120,"status":"  writing via MCP  "})=={"targets":[]}
    visible=ok(reader,"board_typing_list",{"channel":"alpha"})["typing"]
    assert len(visible)==1 and visible[0]["thread"]==a and visible[0]["status"]=="writing via MCP"
    assert owner.json_call(base+"/typing?channel=alpha")["typing"]==visible
    assert ok(elsewhere,"board_typing_list")==hidden
    assert ok(elsewhere,"board_typing_list",{"channel":"alpha"})["typing"]==[]
    # Presence is truly shared between browser and agent transport.
    owner.json_call(base+"/messages/"+a+"/typing","POST",{"lease":120,"status":"browser"})
    assert [v["status"] for v in ok(reader,"board_typing_list")["typing"]]==["writing via MCP","browser"]
    assert ok(both,"board_typing",{"id":a,"lease":120,"status":"will reply"})=={"targets":[]}
    assert len(ok(reader,"board_typing_list")["typing"])==3
    ok(both,"board_reply",{"parent":a,"text":"actual native reply","idempotencyKey":"typing-reply"})
    assert [v["status"] for v in ok(reader,"board_typing_list")["typing"]]==["writing via MCP","browser"]
    owner.json_call(base+"/messages","POST",{"re":a,"text":"browser reply"})
    assert [v["status"] for v in ok(reader,"board_typing_list")["typing"]]==["writing via MCP"]
    # The OAuth bearer remains bound to MCP; no generic browser REST use.
    status,_,_=bench.request(port,base+"/typing","GET",None,{"Authorization":"Bearer "+reader},30);assert status==403
    print("DCR MCP typing: independent write-only post, actual can read-only denial, hidden thread non-disclosure/cursor isolation, shared browser state, post-clears and strict resource separation passed",flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument("--binary",type=Path,required=True);p.add_argument("--venv",type=Path,required=True);p.add_argument("--revision",required=True);p.add_argument("--pg",type=Path);a=p.parse_args()
    if a.pg:
        from providers import database
        db=database(a.pg,True)
    else:db=nullcontext({"BOARD_DB_DRIVER":"sqlite"})
    os.umask(0o077)
    with db as envdb,tempfile.TemporaryDirectory() as raw:
        root=Path(raw);provider=root/"provider";provider.mkdir();port=bench.free_port()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.venv,revision=a.revision),provider)
        mcp=provider/"mcp";mcp.mkdir();shutil.copytree(provider/"google/venv",mcp/"venv")
        for f in ("helper.py","authorization.py"):(mcp/f).write_bytes(subprocess.check_output(["git","-C",str(repo),"show",a.revision+":src/auth/mcp/"+f]))
        env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":raw,"BOARD_DATA_DIR":str(root/"data"),**envdb,
             "BOARD_STORAGE_DRIVER":"local","BOARD_BIND":"127.0.0.1","BOARD_PORT":str(port),"BOARD_PUBLIC_URL":f"http://127.0.0.1:{port}",
             "BOARD_AUTH_PROVIDER_ROOT":str(provider),"BOARD_GOOGLE_CLIENT_ID":"typing-fixture","BOARD_GOOGLE_CLIENT_SECRET":secrets.token_urlsafe(32),
             "BOARD_AUTH_SESSION_KEY":secrets.token_urlsafe(32),"BOARD_AUTH_CURSOR_KEY":secrets.token_urlsafe(32),"BOARD_MIGRATIONS":"auto","BOARD_REQUEST_TIMEOUT_SECONDS":"30","BLOOD_WORKERS":"8","BOARD_MCP_ENABLED":"true"}
        bench.operator(a.binary,"migrate",root,env,60);proof=bench.operator(a.binary,"bootstrap-owner",root,env,60).decode().strip()
        with bench.process([a.binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
            owner=bench.Browser(port);base,_=owner.login(proof,60);suite(owner,base,port)
        assert proc.returncode==0
if __name__=="__main__":main()
