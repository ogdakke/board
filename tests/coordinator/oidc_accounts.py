"""Live loopback only, synthetic signed IdP codes. No credentials in diagnostics."""
from urllib.parse import parse_qs, urlencode, urlsplit

ISSUER="https://idp.example.invalid/realms/staff"

def verify_identities(Browser, port):
    def begin(b, provider, mode="start", payload=None):
        s=b.json_call("/api/session")
        b.csrf=s["csrf"]
        if mode=="start":
            assert [(p["id"],p["issuer"]) for p in s["providers"]]==[("google","https://accounts.google.com"),("staff",ISSUER)]
        r=b.json_call("/auth/"+provider+"/"+mode,"POST",payload) if mode=="start" else b.json_call("/auth/"+provider+"/link","POST")
        q=parse_qs(urlsplit(r["authorizationUrl"]).query)
        assert q["redirect_uri"]==[b.origin+"/auth/"+provider+"/callback"]
        return q["state"][0]
    def finish(b, provider, state, code, ok):
        status,_,headers=b.call("/auth/"+provider+"/callback?"+urlencode({"state":state,"code":code}))
        location=dict((k.lower(),v) for k,v in headers)["location"]
        assert status==303 and location==("/board/workspaces" if ok else "/board/sign-in?login=failed")
    def existing(b, provider, code, ok):
        finish(b,provider,begin(b,provider,payload={"enrollment":"existing"}),code,ok)

    # The preceding browser test enrolled exactly the Google owner.
    owner=Browser(port); existing(owner,"google","owner",True)
    me=owner.json_call("/api/session"); owner.csrf=me["csrf"]; ws=me["workspaces"][0]["id"]
    other=Browser(port)
    for code in ("owner","other-owner-email","wrong-issuer"):
        existing(other,"staff",code,False)
        assert other.json_call("/api/session")["state"]=="signedOut"
    signedout=other.json_call("/api/session"); other.csrf=signedout["csrf"]
    assert other.call("/auth/not-configured/start","POST",{"enrollment":"existing"})[0]==404
    # Successful Google proof cannot be consumed through the other callback.
    state=begin(other,"google",payload={"enrollment":"existing"})
    finish(other,"staff",state,"owner",False)
    invite=owner.json_call("/api/invitations/issue","POST",{"workspaceId":ws,"role":"member","issuer":ISSUER,"subject":"owner-sub"})
    state=begin(other,"staff",payload={"enrollment":"invite","workspaceId":ws,"token":invite["token"]})
    finish(other,"staff",state,"owner",True)
    member=other.json_call("/api/session")
    assert member["actor"]["id"]!=me["actor"]["id"] and member["workspaces"][0]["id"]==ws
    # Existing other account cannot be linked; a fresh proof + explicit session
    # may attach an as-yet-unassigned identity. Emails cannot trigger a link.
    state=begin(owner,"staff","link")
    finish(owner,"staff",state,"owner",False)
    state=begin(owner,"staff","link")
    finish(owner,"staff",state,"link",True)
    again=Browser(port);existing(again,"staff","link",True)
    assert again.json_call("/api/session")["actor"]["id"]==me["actor"]["id"]
    print("Signed two-issuer OIDC login, invitation, callback binding, explicit linking and same-sub/email isolation passed")

def main():
    """Standalone dual-provider account + signed-out DCR consent regression, on either DB."""
    import argparse,json,os,secrets,shutil,subprocess,sys,tempfile
    from pathlib import Path
    from types import SimpleNamespace
    repo=Path(__file__).resolve().parents[2]
    sys.path.insert(0,str(repo/"tests/perf"));import bench
    parser=argparse.ArgumentParser()
    parser.add_argument("--binary",required=True,type=Path)
    parser.add_argument("--venv",required=True,type=Path)
    parser.add_argument("--revision",required=True)
    parser.add_argument("--pg",type=Path,help="disposable PostgreSQL 18.7 bin/lib root")
    a=parser.parse_args()
    from contextlib import nullcontext
    if a.pg:
        from providers import database
        db=database(a.pg,True)
    else:db=nullcontext({"BOARD_DB_DRIVER":"sqlite"})
    os.umask(0o077)
    with db as database_env, tempfile.TemporaryDirectory() as temp:
        root=Path(temp); providers=root/"providers"; providers.mkdir()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo,fixture_venv=a.venv,revision=a.revision),providers)
        mcp=providers/"mcp";mcp.mkdir();shutil.copytree(providers/"google/venv",mcp/"venv")
        for filename in ("helper.py","authorization.py"):
            (mcp/filename).write_bytes(subprocess.check_output(["git","-C",str(repo),"show",a.revision+":src/auth/mcp/"+filename]))
        port=bench.free_port(); origin=f"http://127.0.0.1:{port}"; binary=a.binary.absolute()
        env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":temp,"BOARD_DATA_DIR":str(root/"data"),
            **database_env,"BOARD_STORAGE_DRIVER":"local","BOARD_BIND":"127.0.0.1","BOARD_PORT":str(port),
            "BOARD_PUBLIC_URL":origin,"BOARD_AUTH_PROVIDER_ROOT":str(providers),"BOARD_MCP_ENABLED":"true",
            "BOARD_GOOGLE_CLIENT_ID":"fixture-google","BOARD_GOOGLE_CLIENT_SECRET":secrets.token_urlsafe(32),
            "BOARD_OIDC_PROVIDERS":json.dumps([{"id":"staff","issuer":ISSUER,"clientId":"fixture-staff","clientSecret":secrets.token_urlsafe(32)}]),
            "BOARD_AUTH_SESSION_KEY":secrets.token_urlsafe(32),"BOARD_AUTH_CURSOR_KEY":secrets.token_urlsafe(32),
            "BOARD_MIGRATIONS":"auto","BOARD_REQUEST_TIMEOUT_SECONDS":"30","BLOOD_WORKERS":"8"}
        bench.operator(binary,"migrate",root,env,60);proof=bench.operator(binary,"bootstrap-owner",root,env,60).decode().strip()
        with bench.process([binary,"serve"],root,env,port,60,grace=25) as (proc,*_):
            owner=bench.Browser(port);base,_=owner.login(proof,60)
            owner.json_call(base+"/channels","POST",{"path":"oidc-fixture"})
            verify_identities(bench.Browser,port)
            subprocess.run(["node",str(repo/"tests/coordinator/oidc-mcp-picker.mjs"),origin],check=True,timeout=60)
        assert proc.returncode==0
if __name__=="__main__":main()
