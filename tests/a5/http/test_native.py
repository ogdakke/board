"""Actual native HTTP route dispatch + signed A2 browser cookie flow + Authlib.
No live Google login, no seeded bearer, no fake OAuth endpoints or authority.
"""
import base64, hashlib, json, os, secrets, sqlite3, subprocess, sys, tempfile, unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs,urlencode,urlsplit
BIN,HELPER,PYTHON=map(os.path.abspath,sys.argv[1:4]);sys.argv=[sys.argv[0]]
ORIGIN="https://board.example.invalid";RESOURCE=ORIGIN+"/mcp"
REDIRECT="http://127.0.0.1:8765/callback"
CONFIG={"clientId":"a2-fixture.apps.googleusercontent.com","clientSecret":"fixture-only-client-secret","publicOrigin":ORIGIN,"localDevelopment":False,"sessionKey":base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")}
CURSOR=base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode().rstrip("=")
MCP_HELPER=os.environ["A5_HELPER"]

class Page(HTMLParser):
    def __init__(self):super().__init__();self.inputs={};self.options=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="input" and "name" in a:self.inputs[a["name"]]=a.get("value","")
        if tag=="option":self.options.append(a.get("value"))

class HttpOAuth(unittest.TestCase):
    def open_db(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)/"board.sqlite"
    def extra_config(self):return {}
    def setUp(self):
        self.open_db();self.cookies={};self.csrf=""
        self.assertEqual(self.call("init")["status"],200)
        bootstrap=self.ok(self.call("seed"))["token"]
        self.csrf=self.json_response(self.get("/api/session",origin=ORIGIN))["csrf"]
        login=self.json_response(self.post_json("/auth/google/start",dict(enrollment="bootstrap",token=bootstrap)))
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        cb=self.get("/auth/google/callback?"+urlencode(dict(state=state,code="owner")))
        self.assertEqual(cb["status"],303)
        me=self.json_response(self.get("/api/session",origin=ORIGIN));self.assertEqual(me["state"],"signedIn")
        self.csrf=me["csrf"];self.ws=me["workspaces"][0]["id"]
        self.uid=self.sql("SELECT user_id FROM users")[0][0]
        self.sql("INSERT INTO actors VALUES('agent-a','agent',NULL,'agent-a','Agent A',NULL,1)")
        self.grant=self.ok(self.admin("grant",agent="agent-a",owner=self.uid,scopes=["board:read","message:write"]))["grant_id"]
        self.channel=self.ok(self.admin("create_channel",path="general"))["channel_id"]
        self.ok(self.call("mcp_register",client="registered",agent="agent-a",redirect=REDIRECT,scopes=["board:read","message:write"]))
    def sql(self,s,params=()):
        with sqlite3.connect(self.db) as c:return c.execute(s,params).fetchall()
    def call(self,action="http",**kw):
        cfg=dict(config=CONFIG,cursor_key=CURSOR,action=action,mcp_helper=MCP_HELPER,**self.extra_config(),**kw)
        p=subprocess.run([BIN,str(self.db),PYTHON,HELPER],input=json.dumps(cfg),text=True,capture_output=True,timeout=70)
        for secret in (CONFIG["clientSecret"],CONFIG["sessionKey"],CURSOR,*self.secrets()):
            self.assertNotIn(secret,p.stdout+p.stderr)
        self.assertEqual(p.returncode,0,"native process exit "+str(p.returncode))
        return json.loads(p.stdout)
    def secrets(self):return []
    def ok(self,r):self.assertIsNone(r["error"],r["error"]);return r
    def admin(self,action,**kw):
        return self.call(action,workspace=self.ws,session=self.cookies["__Host-board-session"],csrf=self.csrf,origin=ORIGIN,**kw)
    def request(self,target,method="GET",body="",origin=None,auth=True,ctype=None,extra=""):
        headers=""
        if origin is not None:headers+=f"Origin: {origin}\r\n"
        if auth and self.cookies:headers+="Cookie: "+"; ".join(k+"="+v for k,v in self.cookies.items())+"\r\n"
        if ctype is not None:headers+=f"Content-Type: {ctype}\r\n"
        r=self.call(method=method,target=target,headers=headers+extra,body=body)
        for line in r["headers"].splitlines():
            if line.startswith("Set-Cookie: "):
                key,value=line[12:].split("; ")[0].split("=",1)
                if value:self.cookies[key]=value
                else:self.cookies.pop(key,None)
        self.assertNotIn("Access-Control-Allow-Origin",r["headers"])
        return r
    def get(self,target,**kw):return self.request(target,**kw)
    def post_json(self,target,body):
        return self.request(target,method="POST",body=json.dumps(body),origin=ORIGIN,ctype="application/json",extra=f"X-Board-CSRF: {self.csrf}\r\n")
    def form(self,target,body,**kw):
        return self.request(target,method="POST",body=urlencode(body) if isinstance(body,dict) else body,ctype=kw.pop("ctype","application/x-www-form-urlencoded"),**kw)
    def json_response(self,r,status=200):
        self.assertEqual(r["status"],status, str(r["status"])+" "+r["body"][:120]);return json.loads(r["body"])
    def query(self,**changes):
        verifier=secrets.token_urlsafe(48)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        q=dict(response_type="code",client_id="registered",redirect_uri=REDIRECT,scope="board:read",state=secrets.token_urlsafe(24),resource=RESOURCE,code_challenge=challenge,code_challenge_method="S256")
        q.update(changes);return q,verifier
    def review(self,q):
        raw=urlencode(q)
        r=self.get("/oauth/authorize?"+raw)
        self.assertEqual(r["status"],200,r["body"][:120])
        self.assertIn("Content-Security-Policy",r["headers"]);self.assertIn("no-store",r["headers"])
        self.assertIn("form-action 'self' http://127.0.0.1:8765",r["headers"])
        self.assertIn("Referrer-Policy: strict-origin",r["headers"])
        self.assertIn("Fixture client",r["body"]);self.assertIn("board:read",r["body"])
        for secret in (self.csrf,self.cookies["__Host-board-session"],q["state"],q["code_challenge"],raw):self.assertNotIn(secret,r["body"])
        self.assertIn("/oauth/consent.js",r["body"])
        p=Page();p.feed(r["body"]);self.assertTrue(p.inputs["review"]);self.assertIn("0",p.options)
        return dict(review=p.inputs["review"],query=raw,choice="0",decision="approve",csrf=self.csrf)
    def authorize(self,q,**extra):
        f=self.review(q);f.update(extra)
        return self.form("/oauth/authorize",f,origin=ORIGIN)
    def code(self,r,q):
        self.assertEqual(r["status"],303,r["body"][:200])
        loc=next(line[10:] for line in r["headers"].splitlines() if line.startswith("Location: "))
        dst=urlsplit(loc);self.assertEqual(dst.hostname,"127.0.0.1");self.assertEqual(dst.path,"/callback")
        p=parse_qs(dst.query);self.assertEqual(p["state"],[q["state"]]);self.assertEqual(p["iss"],[ORIGIN])
        return p
    def exchange(self,q,code,verifier,**kw):
        f=dict(grant_type="authorization_code",client_id=q["client_id"],redirect_uri=q["redirect_uri"],code=code,code_verifier=verifier,resource=q["resource"]);f.update(kw)
        return self.form("/oauth/token",f,auth=False,ctype="application/x-www-form-urlencoded; charset=UTF-8")
    def m2(self,token,audience=RESOURCE):
        return self.ok(self.call("m2_auth",access=token,audience=audience,channel=self.channel))
    def test_metadata_signed_consent_pkce_and_m2_revocation(self):
        for path in ("/.well-known/oauth-authorization-server","/.well-known/oauth-protected-resource/mcp"):
            r=self.get(path,auth=False);v=self.json_response(r);self.assertIn("no-store",r["headers"])
            if "issuer" in v:
                self.assertEqual(v["issuer"],ORIGIN);self.assertEqual(v["authorization_endpoint"],ORIGIN+"/oauth/authorize")
                self.assertEqual(v["code_challenge_methods_supported"],["S256"])
                self.assertNotIn("registration_endpoint",v)
            else:self.assertEqual(v["resource"],RESOURCE);self.assertEqual(v["authorization_servers"],[ORIGIN])
        self.assertEqual(self.get("/oauth/consent.js",auth=False)["status"],200)
        q,verifier=self.query()
        self.assertEqual(self.get("/oauth/authorize?"+urlencode(q),auth=False)["status"],401)
        code=self.code(self.authorize(q),q)["code"][0]
        wrong=self.exchange(q,code,secrets.token_urlsafe(48))
        self.assertEqual(self.json_response(wrong,400)["error"],"invalid_grant")
        token_response=self.exchange(q,code,verifier);tok=self.json_response(token_response)["access_token"]
        self.assertIn("Cache-Control: no-store",token_response["headers"]);self.assertNotIn("Set-Cookie",token_response["headers"])
        self.assertEqual(self.sql("SELECT digest_or_issuer_ref FROM credentials WHERE kind='board-access'"),[(hashlib.sha256(b"board-mcp:access\0"+tok.encode()).hexdigest(),)])
        access=self.m2(tok);self.assertEqual(access["actor"],"agent-a");self.assertEqual(access["on_behalf"],self.uid);self.assertEqual(access["grant_id"],self.grant)
        self.assertIsNone(self.m2(tok,"https://other.invalid/mcp")["actor"])
        self.assertIsNone(self.m2(self.cookies["__Host-board-session"])["actor"])
        r=self.form("/oauth/revoke",dict(client_id="registered",token=tok,token_type_hint="access_token"),auth=False)
        self.assertEqual(r["status"],200);self.assertIsNone(self.m2(tok)["actor"])
    def test_review_binding_denial_and_strict_form(self):
        q,verifier=self.query();f=self.review(q)
        mutated=dict(f,query=urlencode(dict(q,state="changed")))
        self.assertEqual(self.form("/oauth/authorize",mutated,origin=ORIGIN)["status"],403)
        self.assertEqual(self.form("/oauth/authorize",dict(f,csrf="invalid"),origin=ORIGIN)["status"],403)
        self.assertEqual(self.form("/oauth/authorize",f,origin="https://attacker.invalid")["status"],403)
        self.assertEqual(self.form("/oauth/authorize",dict(f,choice="99"),origin=ORIGIN)["status"],403)
        self.assertEqual(self.form("/oauth/authorize",urlencode(f)+"&choice=0",origin=ORIGIN)["status"],400)
        self.assertEqual(self.form("/oauth/authorize",f,origin=ORIGIN,ctype="text/plain")["status"],400)
        self.assertEqual(self.get("/oauth/authorize?"+urlencode(dict(q,redirect_uri="https://attacker.invalid/callback")))["status"],400)
        self.assertEqual(self.sql("SELECT count(*) FROM mcp_oauth_codes"),[(0,)])
        deny=self.form("/oauth/authorize",dict(f,decision="deny"),origin=ORIGIN)
        self.assertEqual(self.code(deny,q)["error"],["access_denied"])
        self.assertEqual(self.sql("SELECT count(*) FROM mcp_oauth_codes"),[(0,)])
        self.assertNotEqual(self.form("/oauth/authorize",f,origin=ORIGIN)["status"],303)
        self.assertEqual(self.form("/oauth/token",{"bad":"request"},origin="https://attacker.invalid",auth=False)["status"],403)
        self.assertEqual(self.form("/oauth/token",{"bad":"request"},ctype="application/json",auth=False)["status"],400)
if __name__=="__main__":unittest.main()
