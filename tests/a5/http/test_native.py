"""Actual native HTTP route dispatch + signed A2 browser cookie flow + Authlib.
No live Google login, no seeded bearer, no fake OAuth endpoints or authority.
"""
import base64, hashlib, json, os, secrets, shutil, sqlite3, subprocess, sys, tempfile, unittest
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
    def __init__(self):super().__init__();self.inputs={};self.options=[];self.links={}
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="input" and "name" in a:self.inputs[a["name"]]=a.get("value","")
        if tag=="option":self.options.append(a.get("value"))
        if tag=="a" and "id" in a:self.links[a["id"]]=a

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
        existing=self.ok(self.call("fixture_dcr",redirect=REDIRECT,scopes=["board:read","message:write"]))
        self.client,self.agent=existing["token"],existing["actor"]
        self.assertEqual(self.sql("SELECT count(*) FROM delegations"),[(0,)])
        self.grant_input=dict(workspaceId=self.ws,actorId=self.agent,scopes=["board:read","message:write"],ttlMs=3600000,can={"*":["read","post"]})
        self.grant=self.json_response(self.post_json("/api/grants/create",self.grant_input),201)["grantId"]
        self.channel=self.ok(self.admin("create_channel",path="general"))["channel_id"]
    def sql(self,s,params=()):
        with sqlite3.connect(self.db) as c:return c.execute(s,params).fetchall()
    def call(self,action="http",**kw):
        cfg=dict(config=CONFIG,cursor_key=CURSOR,action=action,mcp_helper=getattr(self,"mcp_helper",MCP_HELPER),**self.extra_config(),**kw)
        p=subprocess.run([BIN,str(self.db),PYTHON,HELPER],input=json.dumps(cfg),text=True,capture_output=True,timeout=70)
        self.last_stderr=p.stderr
        for secret in (CONFIG["clientSecret"],CONFIG["sessionKey"],CURSOR,*self.secrets()):
            self.assertNotIn(secret,p.stdout+p.stderr)
        self.assertEqual(p.returncode,0,"native process exit "+str(p.returncode))
        return json.loads(p.stdout)
    def secrets(self):return []
    def ok(self,r):self.assertIsNone(r["error"],r["error"]);return r
    def admin(self,action,**kw):
        return self.call(action,workspace=self.ws,session=self.cookies["__Host-board-session"],csrf=self.csrf,origin=ORIGIN,**kw)
    def request(self,target,method="GET",body="",origin=None,auth=True,ctype=None,extra="",fixture_action="http"):
        headers=""
        if origin is not None:headers+=f"Origin: {origin}\r\n"
        if auth and self.cookies:headers+="Cookie: "+"; ".join(k+"="+v for k,v in self.cookies.items())+"\r\n"
        if ctype is not None:headers+=f"Content-Type: {ctype}\r\n"
        r=self.call(fixture_action,method=method,target=target,headers=headers+extra,body=body)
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
        q=dict(response_type="code",client_id=self.client,redirect_uri=REDIRECT,scope="board:read",state=secrets.token_urlsafe(24),resource=RESOURCE,code_challenge=challenge,code_challenge_method="S256")
        q.update(changes);return q,verifier
    def review(self,q):
        raw=urlencode(q)
        r=self.get("/oauth/authorize?"+raw)
        self.assertEqual(r["status"],200,r["body"][:120])
        self.assertIn("Content-Security-Policy",r["headers"]);self.assertIn("no-store",r["headers"])
        self.assertIn("form-action 'self' http://127.0.0.1:8765",r["headers"])
        self.assertIn("Referrer-Policy: strict-origin",r["headers"])
        self.assertIn("Fixture client",r["body"])
        for scope in q["scope"].split():self.assertIn(scope,r["body"])
        for secret in (self.csrf,self.cookies["__Host-board-session"],q["state"],q["code_challenge"],raw):self.assertNotIn(secret,r["body"])
        self.assertIn("/oauth/consent.js",r["body"])
        self.assertIn("Review permissions",r["body"]);self.assertIn("Approve access",r["body"])
        self.assertNotIn("grant-confirm",r["body"])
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
    def test_unavailable_diagnostics_redacted_and_commit_aware(self):
        # Test-only isolated provider fault injection AFTER the original helper's
        # authoritative store operations. Product helper is unchanged.
        sentinel="synthetic-secret-sentinel-"+secrets.token_urlsafe(24)
        q,verifier=self.query(state=sentinel);f=self.review(q)
        helper=Path(self.temp.name)/"oauth-fixture";helper.mkdir(mode=0o700)
        original=Path(MCP_HELPER).read_text()
        shutil.copyfile(Path(MCP_HELPER).with_name("authorization.py"),helper/"authorization.py")
        self.mcp_helper=str(helper/"helper.py")
        def install(replacement):
            target=Path(self.mcp_helper);target.write_text(original.replace("value=dispatch(read_frame())",replacement));target.chmod(0o600)
        install("request=read_frame()\n        value=plain(dispatch(request))\n        if request['operation']=='authorize': value['headers'].append(['X-Synthetic-Invalid',"+repr(sentinel)+"])")
        r=self.form("/oauth/authorize",f,origin=ORIGIN)
        self.assertEqual(self.json_response(r,503),{"error":"temporarily_unavailable"})
        self.assertEqual(self.last_stderr,"oauth route=authorize_post stage=post_transaction_response class=adapter_invalid status=503\n")
        self.assertEqual(self.sql("SELECT count(*) FROM mcp_oauth_codes"),[(1,)])
        self.assertEqual(self.sql("SELECT count(*) FROM credentials WHERE kind='board-access'"),[(0,)])
        self.assertNotIn(sentinel,self.last_stderr+r['body']+r['headers'])
        # Fixed transaction class before successful commit (no raw helper failure).
        install("request=read_frame()\n        if request['operation']=='token': raise RuntimeError("+repr(sentinel)+")\n        value=dispatch(request)")
        r=self.exchange(q,sentinel,verifier)
        self.assertEqual(self.json_response(r,503),{"error":"temporarily_unavailable"})
        self.assertEqual(self.last_stderr,"oauth route=token stage=transaction class=unavailable status=503\n")
        self.assertNotIn(sentinel,self.last_stderr+r['body']+r['headers']);self.assertNotIn(verifier,self.last_stderr)
        self.assertEqual(self.sql("SELECT count(*) FROM credentials WHERE kind='board-access'"),[(0,)])
        # Normal bad input remains a standards error, not logged as unavailability.
        self.mcp_helper=MCP_HELPER
        r=self.exchange(q,sentinel,verifier);self.assertEqual(r['status'],400);self.assertEqual(self.last_stderr,"")
    def test_browser_continuation_exact_callback_and_denial(self):
        # Browser Accept explicitly opts into a first-party continuation; raw
        # protocol clients retain the conventional 303 (other tests).
        for approved in (True,False):
            q,verifier=self.query();f=self.review(q);f['decision']='approve' if approved else 'deny'
            r=self.form('/oauth/authorize',f,origin=ORIGIN,extra='Accept: text/html,application/xhtml+xml,*/*;q=0.8\r\n')
            self.assertEqual(r['status'],200);self.assertNotIn('Location:',r['headers'])
            self.assertIn("default-src 'none'; script-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'",r['headers'])
            self.assertIn('Referrer-Policy: no-referrer',r['headers']);self.assertIn('Cache-Control: no-store',r['headers']);self.assertIn('X-Frame-Options: DENY',r['headers'])
            p=Page();p.feed(r['body']);link=p.links['oauth-continuation'];self.assertEqual(link['rel'],'noreferrer noopener')
            self.assertIn('/oauth/consent.js',r['body']);self.assertNotIn('https://attacker.invalid',r['body'])
            u=urlsplit(link['href']);self.assertEqual((u.scheme,u.netloc,u.path),('http','127.0.0.1:8765','/callback'));response=parse_qs(u.query)
            self.assertEqual(response['state'],[q['state']]);self.assertEqual(response['iss'],[ORIGIN]);self.assertEqual(self.last_stderr,'')
            if approved:
                self.assertEqual(set(response),{'code','state','iss'});token=self.json_response(self.exchange(q,response['code'][0],verifier))['access_token'];self.assertEqual(self.m2(token)['actor'],self.agent)
            else:self.assertEqual(response,{'error':['access_denied'],'state':[q['state']],'iss':[ORIGIN]})

    def test_browser_continuation_rejects_malformed_or_foreign_location(self):
        helper=Path(self.temp.name)/'continuation-fixture';helper.mkdir(mode=0o700)
        original=Path(MCP_HELPER).read_text();shutil.copyfile(Path(MCP_HELPER).with_name('authorization.py'),helper/'authorization.py')
        self.mcp_helper=str(helper/'helper.py')
        for replacement in (
            "https://attacker.invalid/callback?code="+"A"*48+"&state=synthetic-secret&iss=https%3A%2F%2Fboard.example.invalid",
            REDIRECT+"?code="+"A"*48+"&state=wrong-synthetic-state&iss=https%3A%2F%2Fboard.example.invalid",
        ):
            # Original provider commits real code, then synthetic helper changes
            # only the wire Location. Native must not render a navigation link.
            mutated=original.replace('value=dispatch(read_frame())',"request=read_frame()\n        value=plain(dispatch(request))\n        if request['operation']=='authorize': value['headers']=[[k,"+repr(replacement)+" if k.lower()=='location' else x] for k,x in value['headers']]")
            target=Path(self.mcp_helper);target.write_text(mutated);target.chmod(0o600)
            q,_=self.query();f=self.review(q);r=self.form('/oauth/authorize',f,origin=ORIGIN,extra='Accept: text/html\r\n')
            self.assertEqual(self.json_response(r,503),{'error':'temporarily_unavailable'});self.assertNotIn('Location:',r['headers']);self.assertNotIn(replacement,r['body']+r['headers']+self.last_stderr)
            self.assertEqual(self.last_stderr,'oauth route=authorize_post stage=post_transaction_response class=adapter_invalid status=503\n')
        self.assertEqual(self.sql('SELECT count(*) FROM mcp_oauth_codes'),[(2,)])
        self.assertEqual(self.sql("SELECT count(*) FROM credentials WHERE kind='board-access'"),[(0,)])

    def enrollment(self):
        scope="board:read message:write task:read"
        client=self.register(scope=scope)["client_id"]
        actor=self.ok(self.call("fixture_dcr_actor",client=client))["actor"]
        q,verifier=self.query(client_id=client,scope=scope);return actor,q,verifier
    def enrollment_form(self,q):
        # Select only the verbs presented for the scopes of this request.
        masks={"board:read":1,"actor:read":1,"task:read":1,"inbox:read":1,"inbox:write":1,"events:read":1,"message:write":2,"attachment:write":2,"interaction:write":13,"task:work":9,"task:manage":11}
        bits=0
        for scope in q["scope"].split():bits|=masks.get(scope,0)
        f=self.review(q);f.update(channels=f"e0:{bits}",confirm="yes");return f
    def test_management_reports_effective_rules_without_unbound_lookup(self):
        prefix="/api/grants/manage/"+self.ws
        meta=self.json_response(self.get(prefix,origin=ORIGIN))
        self.assertEqual([(g["grantId"],g["can"],g["hiddenRules"]) for g in meta["grants"]],[(self.grant,{"*":["read","post"]},0)])
        self.assertEqual([x["clientId"] for x in meta["clients"]],[self.client])
        self.assertNotIn("channelCount",meta["grants"][0])
        self.assertEqual(self.get(prefix+"/"+self.agent,origin=ORIGIN)["status"],404)
        request=dict(self.grant_input)
        request.pop("can")
        self.assertEqual(self.post_json("/api/grants/create",dict(request,channelIds=[self.channel]))["status"],400)
        self.assertEqual(self.post_json("/api/grants/create",request)["status"],400)
        e=self.json_response(self.post_json("/api/grants/create",dict(request,can={"general":"all"})),201)
        self.assertEqual(e["can"],{"general":["read","post"]});self.assertNotIn("channelIds",e)
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(self.ws,self.channel))
        redacted=next(g for g in self.json_response(self.get(prefix,origin=ORIGIN))["grants"] if g["grantId"]==e["grantId"])
        self.assertEqual((redacted["can"],redacted["hiddenRules"]),({},1))
        self.assertEqual(self.post_json("/api/grants/revoke",dict(workspaceId=self.ws,grantId=e["grantId"]))["status"],204)
        after=self.json_response(self.get(prefix,origin=ORIGIN))
        self.assertTrue(any(g["grantId"]==e["grantId"] and g["state"]=="revoked" for g in after["grants"]))
    def test_board_governance_owner_and_oauth_intersection(self):
        path="/workspaces/"+self.ws+"/grants"
        listed=lambda:self.json_response(self.get(path,origin=ORIGIN))["grants"]
        seed,=listed()
        self.assertEqual(seed["can"],{"*":"all"})
        self.assertIsNone(seed["by"]);self.assertIsNone(seed["at"])
        child=self.ok(self.admin("create_channel",path="general/child"))["channel_id"]
        other=self.ok(self.admin("create_channel",path="other"))["channel_id"]
        q,v=self.query(scope="board:read message:write");code=self.code(self.authorize(q),q)["code"][0]
        token=self.json_response(self.exchange(q,code,v))["access_token"]
        def permits(ch,op,scope):
            r=self.call("mcp_auth",access="Bearer "+token,workspace=self.ws,channel=ch,operation=op,scopes=[scope])
            return r["error"] is None and r["actor"]==self.agent
        self.assertTrue(permits(self.channel,"message.create","message:write"))
        grant=self.json_response(self.post_json(path,{"principals":[{"kind":"app","app":self.client}],"can":{"general/":["react"],"general":["post"]}}))["grant"]
        self.assertEqual(grant["principals"],[{"kind":"app","clientId":self.client,"name":None}])
        self.assertEqual(grant["can"],{"general/":["react"],"general":["post"]});self.assertTrue(grant["by"]);self.assertTrue(grant["at"])
        self.assertFalse(permits(self.channel,"channel.read","board:read"));self.assertTrue(permits(self.channel,"message.create","message:write"))
        self.assertTrue(permits(child,"channel.read","board:read"));self.assertFalse(permits(child,"message.create","message:write"))
        self.assertTrue(permits(other,"channel.read","board:read"))
        self.json_response(self.post_json(path+"/"+seed["id"]+"/revoke",{}))
        self.assertFalse(permits(other,"channel.read","board:read"));self.assertTrue(permits(child,"channel.read","board:read"))
        # No grant picked back up on reopen; the actual human owner still governs.
        self.assertEqual([x["id"] for x in listed()],[grant["id"]])
        self.json_response(self.post_json(path+"/"+grant["id"]+"/revoke",{}))
        everyone=self.json_response(self.post_json(path,{"principals":[{"kind":"everyone"}],"can":{"*":"all"}}))["grant"]
        self.assertFalse(permits(other,"channel.read","board:read")) # everyone does not admit apps
        admitted=self.json_response(self.post_json(path,{"principals":[{"kind":"app","app":self.client}],"can":{"unused":[]}}))["grant"]
        self.assertTrue(permits(other,"channel.read","board:read"))
        self.json_response(self.post_json(path+"/"+everyone["id"]+"/update",{"can":{"*":[]}}))
        self.assertFalse(permits(other,"channel.read","board:read"))
        self.assertEqual(self.get(path,auth=False,origin=ORIGIN)["status"],401)
        self.assertEqual(self.post_json(path,{"principals":[{"kind":"app","app":"uninstalled"}],"can":{"*":"all"}})["status"],400)
        self.assertEqual(len(listed()),2)
    def test_governed_rename_carries_only_deciding_rules_or_refuses_atomically(self):
        base="/workspaces/"+self.ws+"/grants"
        paths=lambda:self.json_response(self.get(base,origin=ORIGIN))["grants"]
        old=self.ok(self.admin("create_channel",path="alpha/team/x"))["channel_id"]
        grant=self.json_response(self.post_json(base,{"principals":[{"kind":"app","app":self.client}],"can":{"alpha/":["label"],"alpha/team/x":["post"]}}))["grant"]
        q,v=self.query(scope="board:read message:write");code=self.code(self.authorize(q),q)["code"][0];token=self.json_response(self.exchange(q,code,v))["access_token"]
        def permits(ch,op,sc):
            return self.call("mcp_auth",access="Bearer "+token,workspace=self.ws,channel=ch,operation=op,scopes=[sc])["actor"]==self.agent
        self.assertTrue(permits(old,"message.create","message:write"));self.assertFalse(permits(old,"channel.read","board:read"))
        self.ok(self.admin("rename_channel",path="alpha/team/x",new_path="beta/x"))
        current=next(g["can"] for g in paths() if g["id"]==grant["id"])
        self.assertEqual(current,{"alpha/":["label"],"beta/x":["post"],"beta/x/":["label"]})
        self.assertTrue(permits(old,"message.create","message:write"));self.assertFalse(permits(old,"channel.read","board:read"))
        child=self.ok(self.admin("create_channel",path="beta/x/deep"))["channel_id"]
        self.assertTrue(permits(child,"channel.read","board:read"));self.assertFalse(permits(child,"message.create","message:write"))
        self.ok(self.admin("create_channel",path="blocked/deep"))
        self.assertIsNotNone(self.admin("rename_channel",path="beta/x",new_path="blocked")["error"])
        self.assertEqual(next(g["can"] for g in paths() if g["id"]==grant["id"]),current)
    def test_rename_rejects_colliding_grants_and_copies_shared_tree_for_remaining_channels(self):
        path="/workspaces/"+self.ws+"/grants"
        new=lambda p:self.ok(self.admin("create_channel",path=p))["channel_id"]
        move=lambda old,new:self.admin("rename_channel",path=old,new_path=new)
        grant=lambda can:self.json_response(self.post_json(path,{"principals":[{"kind":"app","app":self.client}],"can":can}))["grant"]["id"]
        lookup=lambda gid:next(x["can"] for x in self.json_response(self.get(path,origin=ORIGIN))["grants"] if x["id"]==gid)
        new("a/x/y");first=grant({"a/":["read"],"a/x/":["post"]})
        self.assertIsNotNone(move("a/x/y","unrelated")["error"]) # two deciding folders, not everyone
        self.assertEqual(lookup(first),{"a/":["read"],"a/x/":["post"]})
        self.json_response(self.post_json(path+"/"+first+"/update",{"can":{"a/x/":["post"],"unrelated/":["read"]}}))
        self.assertIsNotNone(move("a/x/y","unrelated")["error"])
        self.json_response(self.post_json(path+"/"+first+"/update",{"can":{"a/x/":["post"]}}))
        new("a/x");self.ok(move("a/x","folder"))
        self.assertEqual(lookup(first),{"a/x/":["post"],"folder/":["post"]})
        self.ok(move("a/x/y","folder/y"))
        self.assertEqual(lookup(first),{"a/x/":["post"],"folder/":["post"]})
    def test_admin_requires_explicit_lockout_and_cannot_recover_as_owner(self):
        path="/workspaces/"+self.ws+"/grants"
        initial=self.json_response(self.get(path,origin=ORIGIN))["grants"][0]
        invite=self.ok(self.admin("invite",role="admin",email="member@example.invalid"))["token"]
        oc,ot=self.cookies.copy(),self.csrf
        self.cookies={};self.csrf=self.json_response(self.get("/api/session",origin=ORIGIN))["csrf"]
        login=self.json_response(self.post_json("/auth/google/start",dict(enrollment="invite",workspaceId=self.ws,token=invite)))
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        self.assertEqual(self.get("/auth/google/callback?"+urlencode(dict(state=state,code="member")))["status"],303)
        self.csrf=self.json_response(self.get("/api/session",origin=ORIGIN))["csrf"]
        self.assertEqual(self.json_response(self.get(path,origin=ORIGIN))["grants"][0]["id"],initial["id"])
        target=path+"/"+initial["id"]+"/revoke"
        conflict=self.post_json(target,{})
        self.assertEqual(self.json_response(conflict,409)["error"]["code"],"grant_lockout")
        self.assertEqual(self.json_response(self.post_json(target,{"lockMeOut":True})),{"revoked":True})
        self.assertEqual(self.get(path,origin=ORIGIN)["status"],403)
        self.assertEqual(self.post_json(path,{"principals":[{"kind":"all-users"}],"can":{"*":"all"},"lockMeOut":True})["status"],403)
        self.cookies,self.csrf=oc,ot
        self.assertEqual(self.json_response(self.post_json(target,{})),{"revoked":False})
        recovered=self.json_response(self.post_json(path,{"principals":[{"kind":"all-users"}],"can":{"*":"all"}}))
        self.assertEqual(recovered["grant"]["can"],{"*":"all"})
    def test_http_task_list_subtree_repeated_labels_needs_and_latest(self):
        base="/workspaces/"+self.ws
        self.json_response(self.post_json(base+"/channels",{"path":"general/sub"}),201)
        self.json_response(self.post_json(base+"/channels",{"path":"general-other"}),201)
        def create(name,channel="general",needs=None):
            data={"channel":channel,"text":name}
            if needs is not None:data["needs"]=needs
            return self.json_response(self.post_json(base+"/tasks",data))["task"]["id"]
        root=create("HTTP prerequisite")
        here=create("HTTP here",needs=[root])
        there=create("HTTP there","general/sub",needs=[root])
        neighbor=create("HTTP neighbor","general-other",needs=[root])
        for mid in (here,there,neighbor):
            self.json_response(self.post_json(base+"/messages/"+mid+"/labels",{"set":{"activity":"yes","lane":"ci"}}))
        # Two of the same upstream repeated label query fields; no duplicate
        # acceptance on any other query parameter.
        filters=[("channel","general/"),("needs",root),("label","activity=yes"),("label","lane=ci")]
        def listing(extra=()):
            return self.json_response(self.get(base+"/tasks?"+urlencode(filters+list(extra)),origin=ORIGIN))
        self.assertEqual([x["message"]["id"] for x in listing()["tasks"]],[here,there])
        self.assertEqual([x["message"]["id"] for x in self.json_response(self.get(base+"/tasks?"+urlencode([("channel","general"),("needs",root)]),origin=ORIGIN))["tasks"]],[here])
        page=listing([("limit","1")]);self.assertTrue(page["cursor"])
        self.assertEqual([x["message"]["id"] for x in listing([("after",page["cursor"]),("limit","1")])["tasks"]],[there])
        # The older task becomes the last active through its live reply.
        self.json_response(self.post_json(base+"/messages",{"re":here,"text":"now active last"}),201)
        last=listing([("latest","true"),("limit","1")])
        self.assertEqual([x["message"]["id"] for x in last["tasks"]],[here]);self.assertIsNone(last["cursor"])
        self.assertEqual(self.get(base+"/tasks?"+urlencode(filters+[("latest","true"),("after",page["cursor"])]),origin=ORIGIN)["status"],400)
        self.assertEqual(self.get(base+"/tasks?state=open&state=all",origin=ORIGIN)["status"],400)
    def test_human_channel_list_filters_governance_before_limit_and_keeps_private_acl(self):
        path="/workspaces/"+self.ws
        for c in ["a-hidden","z-kept","z-private"]:
            self.ok(self.admin("create_channel",path=c))
        new=self.json_response(self.post_json(path+"/grants",{"principals":[{"kind":"user","userId":self.uid}],"can":{"*":[],"z-kept":["read"],"z-private":["read"]}}))["grant"]
        # A board grant is not a private-channel membership, even for an owner.
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path=?",(self.ws,"z-private"))
        page=self.json_response(self.get(path+"/channels?limit=1",origin=ORIGIN))
        self.assertEqual([x["path"] for x in page["channels"]],["z-kept"]);self.assertIsNone(page["next"])
        self.assertEqual(self.post_json(path+"/channels",{"path":"not-mine"})["status"],403)
        self.json_response(self.post_json(path+"/grants/"+new["id"]+"/revoke",{}))
        after=self.json_response(self.get(path+"/channels?limit=10",origin=ORIGIN))
        self.assertEqual([x["path"] for x in after["channels"]],["a-hidden","general","z-kept"])
    def as_grant_admin(self,role="admin"):
        invite=self.ok(self.admin("invite",role=role,email="member@example.invalid"))["token"]
        oc,ot=self.cookies.copy(),self.csrf
        self.cookies={};self.csrf=self.json_response(self.get("/api/session",origin=ORIGIN))["csrf"]
        login=self.json_response(self.post_json("/auth/google/start",dict(enrollment="invite",workspaceId=self.ws,token=invite)))
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        self.assertEqual(self.get("/auth/google/callback?"+urlencode(dict(state=state,code="member")))["status"],303)
        self.csrf=self.json_response(self.get("/api/session",origin=ORIGIN))["csrf"]
        uid=self.sql("SELECT user_id FROM users WHERE user_id<>?",(self.uid,))[0][0]
        return uid,(oc,ot)
    def test_grant_raw_written_can_and_update_errors(self):
        path="/workspaces/"+self.ws+"/grants"
        user=lambda uid:{"kind":"user","userId":uid}
        raw={"principals":[user(self.uid)],"can":{"alpha/":["label","post","read","react","post"],"alpha":[]}}
        one=self.json_response(self.post_json(path,raw))["grant"]
        two=self.json_response(self.post_json(path,raw))["grant"]
        self.assertNotEqual(one["id"],two["id"])
        self.assertEqual(one["can"],{"alpha/":["read","post","react","label"],"alpha":[]})
        for invalid in ({},{"alpha/*":["read"]},{"*":["dance"]}):
            self.assertEqual(self.json_response(self.post_json(path,dict(raw,can=invalid)),400)["error"]["code"],"invalid_grant")
        target=path+"/"+one["id"]+"/update"
        self.assertEqual(self.json_response(self.post_json(target,{"remove":[user("not-there")]}),400)["error"]["code"],"not_in_grant")
        self.assertEqual(self.json_response(self.post_json(target,{"remove":[user(self.uid)]}),400)["error"]["code"],"grant_empty")
        self.assertEqual(self.json_response(self.post_json(path+"/missing/update",{"can":{"*":"all"}}),404)["error"]["code"],"grant_not_found")
        changed=self.json_response(self.post_json(target,{"add":[{"kind":"all-users"}],"can":{"general":"all"}}))["grant"]
        self.assertEqual(changed["id"],one["id"]);self.assertEqual(changed["can"],{"general":"all"})
        self.assertEqual({p["kind"] for p in changed["principals"]},{"user","all-users"})
        revoke=path+"/"+one["id"]+"/revoke"
        self.assertEqual(self.json_response(self.request(revoke,method="POST",origin=ORIGIN,extra=f"X-Board-CSRF: {self.csrf}\r\n")),{"revoked":True})
        self.assertEqual(self.json_response(self.post_json(revoke,{})),{"revoked":False})
    def test_board_grant_narrowed_changed_pattern_refusals(self):
        path="/workspaces/"+self.ws+"/grants"
        general_can="x-board-can: general/=manage\r\n"
        def post(p,body,extra=""):
            return self.request(p,method="POST",origin=ORIGIN,ctype="application/json",body=json.dumps(body),extra=f"X-Board-CSRF: {self.csrf}\r\n"+extra)
        def create(can):
            r=post(path,{"principals":[{"kind":"all-users"}],"can":can})
            self.assertEqual(r["status"],200,r["body"][:200])
            return self.json_response(r,200)["grant"]
        def listed():
            return self.json_response(self.get(path,origin=ORIGIN),200)["grants"]
        grant=create({"general/":"all"})
        before=listed()
        # Widening a managed subtree to * is refused.
        r=post(path+"/"+grant["id"]+"/update",{"can":{"*":"all"}},general_can)
        self.assertEqual(r["status"],403,r["body"][:200])
        self.assertEqual(listed(),before)
        # Moving a grant from the managed pattern to an unmanaged one is refused.
        r=post(path+"/"+grant["id"]+"/update",{"can":{"hidden/":"all"}},general_can)
        self.assertEqual(r["status"],403,r["body"][:200])
        self.assertEqual(listed(),before)
        # Revoking a grant that also names an unmanaged channel is refused.
        mixed=create({"general/":"all","hidden/":"all"})
        before=listed()
        r=post(path+"/"+mixed["id"]+"/revoke",{},general_can)
        self.assertEqual(r["status"],403,r["body"][:200])
        self.assertEqual(listed(),before)
        # A batch with one allowed and one refused entry applies nothing.
        r=post(path+"/batch",{"grants":[
            {"principals":[{"kind":"all-users"}],"can":{"general/":"all"}},
            {"principals":[{"kind":"all-users"}],"can":{"hidden/":"all"}},
        ]},general_can)
        self.assertEqual(r["status"],403,r["body"][:200])
        self.assertEqual(listed(),before)
        # A profile caller faces the same changed-pattern refusal.
        profile="x-board-profile: GrantBot\r\n"+general_can
        r=post(path+"/"+grant["id"]+"/update",{"can":{"*":"all"}},profile)
        self.assertEqual(r["status"],403,r["body"][:200])
        self.assertEqual(listed(),before)
        # The managed pattern itself is allowed.
        r=post(path+"/"+grant["id"]+"/update",{"can":{"general/":["read"]}},general_can)
        self.assertEqual(r["status"],200,r["body"][:200])
        self.assertEqual(self.json_response(r,200)["grant"]["can"],{"general/":["read"]})

    def test_board_grant_narrowed_admission_changed_patterns(self):
        path="/workspaces/"+self.ws+"/grants"
        user=lambda uid:{"kind":"user","userId":uid}
        def post(p,body,extra=""):
            return self.request(p,method="POST",origin=ORIGIN,ctype="application/json",body=json.dumps(body),extra=f"X-Board-CSRF: {self.csrf}\r\n"+extra)
        def listed():
            return self.json_response(self.get(path,origin=ORIGIN),200)["grants"]
        def make(body,extra=""):
            r=post(path,body,extra);self.assertEqual(r["status"],200,r["body"][:200])
            return self.json_response(r,200)["grant"]
        everyone=make({"principals":[{"kind":"everyone"}],"can":{"other/":["read"]}})
        narrower="x-board-can: general/=manage\r\n"
        target=make({"principals":[user(self.uid)],"can":{"general/":["read"]}})
        before=listed()
        # A narrowed owner may reach general/ but may not admit everyone's other/ read.
        for label,p,body in [
            ("create",path,{"principals":[{"kind":"all-users"}],"can":{"general/":["read"]}}),
            ("update add",path+"/"+target["id"]+"/update",{"add":[{"kind":"all-users"}]}),
            ("update can",path+"/"+target["id"]+"/update",{"can":{"general/":["post"]}}),
            ("batch",path+"/batch",{"grants":[{"principals":[{"kind":"all-users"}],"can":{"general/":["read"]}}]}),
        ]:
            r=post(p,body,narrower)
            self.assertEqual(r["status"],403,(label,r["body"][:200]))
            self.assertEqual(listed(),before,label)
        uid,owner_session=self.as_grant_admin("admin")
        admin_session=(self.cookies.copy(),self.csrf)
        self.cookies,self.csrf=owner_session[0].copy(),owner_session[1]
        admin_target=make({"principals":[user(uid)],"can":{"general/":["read"]}})
        before=listed()
        self.cookies,self.csrf=admin_session[0].copy(),admin_session[1]
        for label,p,body in [
            ("admin create",path,{"principals":[{"kind":"all-users"}],"can":{"general/":["read"]}}),
            ("admin update add",path+"/"+admin_target["id"]+"/update",{"add":[{"kind":"all-users"}]}),
            ("admin update can",path+"/"+admin_target["id"]+"/update",{"can":{"general/":["post"]}}),
            ("admin batch",path+"/batch",{"grants":[{"principals":[{"kind":"all-users"}],"can":{"general/":["read"]}}]}),
        ]:
            r=post(p,body,narrower)
            self.assertEqual(r["status"],403,(label,r["body"][:200]))
            self.assertEqual(listed(),before,label)
        # When the narrowing covers every permission everyone gives, writes pass.
        self.cookies,self.csrf=owner_session[0].copy(),owner_session[1]
        r=post(path+"/"+everyone["id"]+"/update",{"can":{"general/":["read"]}})
        self.assertEqual(r["status"],200,r["body"][:200])
        made=make({"principals":[{"kind":"all-users"}],"can":{"general/":["read"]}},narrower)
        for p,body in [
            (path+"/"+made["id"]+"/update",{"add":[user(uid)]}),
            (path+"/"+made["id"]+"/update",{"can":{"general/":["post"]}}),
            (path+"/batch",{"grants":[{"principals":[{"kind":"all-users"}],"can":{"general/":["read"]}}]}),
        ]:
            r=post(p,body,narrower);self.assertEqual(r["status"],200,r["body"][:200])
        # Remove the named read-only rule that otherwise overrides this admin's
        # stored manage at general/ before testing the allowed admission case.
        r=post(path+"/"+admin_target["id"]+"/update",{"can":{"general/":"all"}})
        self.assertEqual(r["status"],200,r["body"][:200])
        self.cookies,self.csrf=admin_session[0].copy(),admin_session[1]
        made=make({"principals":[{"kind":"all-users"}],"can":{"general/":["read"]}},narrower)
        for p,body in [
            (path+"/"+made["id"]+"/update",{"add":[user(uid)]}),
            (path+"/"+made["id"]+"/update",{"can":{"general/":["post"]}}),
            (path+"/batch",{"grants":[{"principals":[{"kind":"all-users"}],"can":{"general/":["read"]}}]}),
        ]:
            r=post(p,body,narrower);self.assertEqual(r["status"],200,r["body"][:200])

    def test_board_grant_narrowed_update_order_and_missing_parity(self):
        path="/workspaces/"+self.ws+"/grants"
        def post(p,body,extra=""):
            return self.request(p,method="POST",origin=ORIGIN,ctype="application/json",body=json.dumps(body),extra=f"X-Board-CSRF: {self.csrf}\r\n"+extra)
        hidden=self.json_response(post(path,{"principals":[{"kind":"all-users"}],"can":{"hidden/":["read"]}}),200)["grant"]
        narrowed="x-board-can: general/=manage\r\n"
        before=self.json_response(self.get(path,origin=ORIGIN),200)["grants"]
        bodies=[
            {"can":{"hidden/":["post"]}},
            {"add":[{"kind":"app","app":"uninstalled"}]},
            {"can":{"*":"dance"}},
            {"remove":[{"kind":"user","userId":"not-there"}]},
        ]
        for body in bodies:
            missing=post(path+"/missing/update",body,narrowed)
            out=post(path+"/"+hidden["id"]+"/update",body,narrowed)
            self.assertEqual(missing["status"],403,missing["body"][:200])
            self.assertEqual(out["status"],missing["status"],(body,out["body"][:200]))
            self.assertEqual(out["body"],missing["body"],(body,out["body"][:200]))
        self.assertEqual(self.json_response(self.get(path,origin=ORIGIN),200)["grants"],before)
        # Create and batch refuse manage-nowhere before any principal lookup.
        for extra in ("x-board-can: general=read\r\n","x-board-can: *=\r\n"):
            bad={"principals":[{"kind":"app","app":"uninstalled"}],"can":{"general":["read"]}}
            r=post(path,bad,extra)
            self.assertEqual(r["status"],403,(extra,r["body"][:200]))
            r=post(path+"/batch",{"grants":[bad]},extra)
            self.assertEqual(r["status"],403,(extra,r["body"][:200]))
            bad_kind={"principals":[{"kind":"unknown"}],"can":{"general":["read"]}}
            r=post(path,bad_kind,extra)
            self.assertEqual(r["status"],403,(extra,r["body"][:200]))

    def test_board_grant_narrowed_lockout_and_lock_me_out(self):
        path="/workspaces/"+self.ws+"/grants"
        uid,owner_session=self.as_grant_admin("admin")
        admin_session=(self.cookies.copy(),self.csrf)
        def post_as(session,p,body,extra=""):
            self.cookies,self.csrf=session[0].copy(),session[1]
            return self.request(p,method="POST",origin=ORIGIN,ctype="application/json",body=json.dumps(body),extra=f"X-Board-CSRF: {self.csrf}\r\n"+extra)
        lock={"principals":[{"kind":"everyone"}],"can":{"factory/":["read"],"factory/memory/":[]}}
        narrowed="x-board-can: factory/=manage\r\n"
        before=self.json_response(self.get(path,origin=ORIGIN),200)["grants"]
        r=post_as(admin_session,path+"/batch",{"grants":[lock]},narrowed)
        self.assertEqual(r["status"],409,r["body"][:200])
        self.assertEqual(self.json_response(r,409)["error"]["code"],"grant_lockout")
        self.assertEqual(self.json_response(self.get(path,origin=ORIGIN),200)["grants"],before)
        r=post_as(admin_session,path+"/batch",{"grants":[lock],"lockMeOut":True},narrowed)
        self.assertEqual(r["status"],200,r["body"][:200])
        grants=self.json_response(r,200)["grants"]
        self.assertEqual([g["can"] for g in grants],[lock["can"]])

    def test_board_grant_narrowed_stored_own_refusal(self):
        path="/workspaces/"+self.ws+"/grants"
        uid,owner_session=self.as_grant_admin("admin")
        admin_session=(self.cookies.copy(),self.csrf)
        self.cookies,self.csrf=owner_session
        def post(p,body,extra=""):
            return self.request(p,method="POST",origin=ORIGIN,ctype="application/json",body=json.dumps(body),extra=f"X-Board-CSRF: {self.csrf}\r\n"+extra)
        grants=self.json_response(self.get(path,origin=ORIGIN),200)["grants"]
        for g in grants:
            if g["can"]=={"*":"all"} and any(p["kind"]=="all-users" for p in g["principals"]):
                self.assertEqual(post(path+"/"+g["id"]+"/revoke",{})["status"],200)
        named=self.json_response(post(path,{"principals":[{"kind":"user","userId":uid}],"can":{"general/":"all"}}),200)["grant"]
        before=self.json_response(self.get(path,origin=ORIGIN),200)["grants"]
        self.cookies,self.csrf=admin_session
        # Narrowing *=manage still cannot exceed the admin's own stored reach.
        r=post(path+"/"+named["id"]+"/update",{"can":{"*":"all"}},"x-board-can: *=manage\r\n")
        self.assertEqual(r["status"],403,r["body"][:200])
        self.cookies,self.csrf=owner_session
        self.assertEqual(self.json_response(self.get(path,origin=ORIGIN),200)["grants"],before)

    def test_grant_batch_lock_and_keep_both_orders_and_update_lockout(self):
        path="/workspaces/"+self.ws+"/grants";uid,owner=self.as_grant_admin()
        user=lambda uid:{"kind":"user","userId":uid}
        lock={"principals":[{"kind":"everyone"}],"can":{"factory/":["read"],"factory/memory/":[]}}
        keep={"principals":[user(uid),user(self.uid)],"can":{"factory/":"all","factory/memory/":"all"}}
        def batch(rows,**kw):return self.post_json(path+"/batch",dict(grants=rows,**kw))
        def listed():return self.json_response(self.get(path,origin=ORIGIN))["grants"]
        self.assertEqual(self.json_response(batch([lock]),409)["error"]["code"],"grant_lockout")
        self.assertEqual(self.json_response(batch([dict(keep,can={"factory/":"all"}),lock]),409)["error"]["code"],"grant_lockout")
        self.assertEqual(len(listed()),1)
        for rows in ([lock,keep],[keep,lock]):
            result=self.json_response(batch(rows))["grants"];self.assertEqual([x["can"] for x in result],[x["can"] for x in rows]);self.assertEqual(len(listed()),3)
            lock_grant=next(g for g in result if g["principals"][0]["kind"]=="everyone")
            keep_grant=next(g for g in result if g["id"]!=lock_grant["id"])
            kg=path+"/"+keep_grant["id"]
            self.assertEqual(self.json_response(self.post_json(kg+"/revoke",{}),409)["error"]["code"],"grant_lockout")
            self.assertEqual(self.json_response(self.post_json(kg+"/update",{"remove":[user(uid)]}),409)["error"]["code"],"grant_lockout")
            self.assertEqual(self.json_response(self.post_json(kg+"/update",{"can":{"factory/":["read"]}}),409)["error"]["code"],"grant_lockout")
            self.assertEqual(self.post_json(kg+"/update",{"remove":[user(self.uid)]})["status"],200)
            self.json_response(self.post_json(path+"/"+lock_grant["id"]+"/revoke",{}))
            self.json_response(self.post_json(kg+"/revoke",{}))
            self.assertEqual(len(listed()),1)
        self.assertEqual(self.post_json(path+"/batch",{"grants":[lock],"lockMeOut":True})["status"],200)
        refused_before=listed()
        self.assertEqual(self.post_json(path+"/batch",{"grants":[keep]})["status"],403)
        self.assertEqual(listed(),refused_before)
    def test_grant_batch_never_bootstraps_own_authority_and_rolls_back(self):
        path="/workspaces/"+self.ws+"/grants"
        lock=self.json_response(self.post_json(path,{"principals":[{"kind":"everyone"}],"can":{"security/":[]}}))["grant"]
        uid,owner=self.as_grant_admin()
        user=lambda uid:{"kind":"user","userId":uid}
        good={"principals":[user(uid)],"can":{"ci/":["post"]}}
        forbidden={"principals":[user(uid)],"can":{"security/":"all"}}
        self.assertEqual(self.post_json(path+"/batch",{"grants":[good,forbidden],"lockMeOut":True})["status"],403)
        before=self.json_response(self.get(path,origin=ORIGIN))["grants"];self.assertEqual(len(before),2)
        for rows in ([],[good]*17,[dict(good,lockMeOut=True)],[good,dict(good,can={})]):
            self.assertEqual(self.post_json(path+"/batch",{"grants":rows})["status"],400)
        self.assertEqual(self.json_response(self.get(path,origin=ORIGIN))["grants"],before)
        self.assertEqual(self.post_json(path+"/"+lock["id"]+"/revoke",{"lockMeOut":True})["status"],403)
    def test_grant_batch_second_write_failure_rolls_back_first_and_epoch(self):
        path="/workspaces/"+self.ws+"/grants"
        g={"principals":[{"kind":"all-users"}],"can":{"fixtures/":["read"]}}
        before=self.sql("SELECT grant_id FROM board_grants ORDER BY grant_id")
        epoch=self.sql("SELECT auth_epoch FROM stream_heads WHERE workspace_id=?",(self.ws,))
        # Disposable fixture only: make the second actual native insert fail
        # after the first grant and authorization-epoch bump have executed.
        try:
            refused=self.request(path+"/batch",method="POST",body=json.dumps({"grants":[g,g]}),origin=ORIGIN,ctype="application/json",extra=f"X-Board-CSRF: {self.csrf}\r\n",fixture_action="http_grant_second_write_failure")
            self.assertEqual(refused["status"],503)
            self.assertIsNone(refused["error"])
            self.assertEqual(self.sql("SELECT grant_id FROM board_grants ORDER BY grant_id"),before)
            self.assertEqual(self.sql("SELECT auth_epoch FROM stream_heads WHERE workspace_id=?",(self.ws,)),epoch)
        finally:
            if self.extra_config().get("pg"):
                self.sql("DROP TRIGGER IF EXISTS fail_second_board_grant ON board_grants")
                self.sql("DROP FUNCTION IF EXISTS fail_second_board_grant()")
            else:self.sql("DROP TRIGGER IF EXISTS fail_second_board_grant")
        self.assertEqual(len(self.json_response(self.post_json(path+"/batch",{"grants":[g,g]}))["grants"]),2)
    def test_grant_explain_precedence_ties_and_named_admission(self):
        path="/workspaces/"+self.ws+"/grants"
        explain=lambda **args:self.json_response(self.get(path+"/explain?"+urlencode(args),origin=ORIGIN))
        seed=self.json_response(self.get(path,origin=ORIGIN))["grants"][0]
        def make(principals,can):return self.json_response(self.post_json(path,{"principals":principals,"can":can}))["grant"]
        lock=make([{"kind":"everyone"}],{"security/":[]})
        named={"kind":"app","app":self.client}
        a=make([named],{"security/":["post"],"security/exact":["label"]})
        b=make([named],{"security/":["react"]})
        result=explain(channel="security",app=self.client)
        self.assertEqual((result["pattern"],result["level"],result["over"],result["can"]),("security/","principal",["*"],["read","post","react"]))
        self.assertEqual({x["id"] for x in result["grants"]},{a["id"],b["id"]})
        result=explain(channel="security/exact",app=self.client)
        self.assertEqual((result["pattern"],result["over"],result["can"]),("security/exact",["security/","*"],["read","label"]))
        self.assertEqual([x["id"] for x in result["grants"]],[a["id"]])
        own=explain(channel="security")
        self.assertEqual((own["level"],own["can"],own["grants"]),("everyone",[],[lock]))
        self.assertEqual(explain(channel="unknown",user="not-invited")["pattern"],None)
        missing=explain(channel="unknown",app="not-installed")
        self.assertEqual((missing["pattern"],missing["level"],missing["can"],missing["grants"]),(None,None,[],[]))
        self.assertEqual(self.get(path+"/explain?channel=ci&user=x&app=y",origin=ORIGIN)["status"],400)
        self.assertEqual(self.get(path+"/explain?channel=ci&channel=other",origin=ORIGIN)["status"],400)
        self.json_response(self.post_json(path+"/"+seed["id"]+"/revoke",{}))
        for g in (a,b):self.json_response(self.post_json(path+"/"+g["id"]+"/revoke",{}))
        closed=explain(channel="security",app=self.client)
        self.assertEqual((closed["pattern"],closed["can"]),(None,[]))
    def test_grant_explain_other_principal_and_private_data_not_disclosed(self):
        path="/workspaces/"+self.ws+"/grants"
        uid,owner=self.as_grant_admin("viewer")
        self.cookies,self.csrf=owner
        private=self.ok(self.admin("create_channel",path="private"))["channel_id"]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(self.ws,private))
        minted=self.json_response(self.post_json(path,{"principals":[{"kind":"user","userId":uid},{"kind":"user","userId":self.uid}],"can":{"general":"all"}}))["grant"]
        # Real own role; exact user grant cannot give a viewer a write.
        named=self.json_response(self.get(path+"/explain?"+urlencode({"channel":"general","user":uid}),origin=ORIGIN))
        self.assertEqual(named["can"],["read"]);self.assertTrue(named["capped"])
        self.assertEqual(named["grants"],[minted])
        hidden=self.json_response(self.get(path+"/explain?"+urlencode({"channel":"private","user":uid}),origin=ORIGIN))
        self.assertEqual((hidden["can"],hidden["grants"],hidden["pattern"]),([],[],None))
        self.cookies={};self.csrf=self.json_response(self.get("/api/session",origin=ORIGIN))["csrf"]
        login=self.json_response(self.post_json("/auth/google/start",dict(enrollment="existing")))
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        self.assertEqual(self.get("/auth/google/callback?"+urlencode(dict(state=state,code="member")))["status"],303)
        own=self.json_response(self.get(path+"/explain?channel=general",origin=ORIGIN))
        self.assertEqual((own["pattern"],own["grants"],own["can"]),("general",[],["read"]))
        self.assertEqual(self.get(path+"/explain?"+urlencode({"channel":"general","user":self.uid}),origin=ORIGIN)["status"],403)
        self.assertEqual(self.get(path+"/explain?channel=general&app=guess",origin=ORIGIN)["status"],403)
        self.assertEqual(self.get(path+"/explain?channel=general",auth=False,origin=ORIGIN)["status"],401)
    def test_grant_update_concurrent_adds_do_not_lose_each_other(self):
        from concurrent.futures import ThreadPoolExecutor
        path="/workspaces/"+self.ws+"/grants"
        g=self.json_response(self.post_json(path,{"principals":[{"kind":"user","userId":self.uid}],"can":{"*":"all"}}))["grant"]
        target=path+"/"+g["id"]+"/update"
        bodies=[{"add":[{"kind":"all-users"}]},{"add":[{"kind":"all-apps"}]}]
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(lambda body:self.post_json(target,body)["status"],bodies))
        self.assertEqual(outcomes,[200,200])
        final=next(x for x in self.json_response(self.get(path,origin=ORIGIN))["grants"] if x["id"]==g["id"])
        self.assertEqual({p["kind"] for p in final["principals"]},{"user","all-users","all-apps"})
    def test_structured_schema_registry_browser_and_mcp(self):
        base="/workspaces/"+self.ws
        path=base+"/schemas"
        def err(r,status,code):self.assertEqual(self.json_response(r,status)["error"]["code"],code)
        self.assertEqual(self.get(path,auth=False)["status"],401)
        self.assertEqual(self.get("/workspaces/foreign-nonexistent/schemas")["status"],404)
        built=self.json_response(self.get(path))["schemas"]
        self.assertEqual([x["id"] for x in built],["git-commit@1","vercel-deployment@1"])
        self.assertTrue(all(x["builtIn"] and x["at"] is None and x["by"] is None for x in built))
        self.assertEqual(self.json_response(self.get(path+"/git-commit@1"))["schema"],built[0])
        err(self.get(path+"/missing@1"),404,"schema_not_found")
        err(self.get(path+"/missing"),400,"invalid_schema_id")
        definition={"type":"object","required":["run"],"properties":{"run":{"type":"integer"}},"additionalProperties":False}
        inp={"name":"native-schema","version":1,"description":"A run","schema":definition}
        made=self.json_response(self.post_json(path,inp));self.assertTrue(made["created"])
        self.assertEqual(made["schema"]["id"],"native-schema@1");self.assertFalse(made["schema"]["builtIn"])
        self.assertTrue(made["schema"]["at"] and made["schema"]["by"])
        again=self.json_response(self.post_json(path,dict(inp,schema=dict(reversed(list(definition.items()))))))
        self.assertEqual(again,{"schema":made["schema"],"created":False})
        err(self.post_json(path,dict(inp,description="different")),409,"schema_immutable")
        err(self.post_json(path,dict(inp,schema={"type":"object"})),409,"schema_immutable")
        err(self.post_json(path,dict(inp,name="git-commit",version=2)),409,"reserved_schema")
        for bad in [{"type":"array"},{"type":"object","$ref":"#"},{"type":"object","properties":{"a":{"type":"string","pattern":"x"}}},{"type":"object","properties":{"a":{"type":"array","uniqueItems":True}}}]:
            err(self.post_json(path,dict(inp,name="invalid",schema=bad)),400,"invalid_schema")
        self.assertEqual([x["id"] for x in self.json_response(self.get(path))["schemas"]],["git-commit@1","vercel-deployment@1","native-schema@1"])
        # Two independent native writers contend for the same immutable version.
        from concurrent.futures import ThreadPoolExecutor
        race=dict(inp,name="race-schema")
        with ThreadPoolExecutor(max_workers=2) as pool:
            raced=list(pool.map(lambda _: self.json_response(self.post_json(path,race)),range(2)))
        self.assertEqual(sorted(r["created"] for r in raced),[False,True]);self.assertEqual(raced[0]["schema"],raced[1]["schema"])
        block=lambda data,ident="native-schema@1":f"```json#{ident}\n{json.dumps(data)}\n```"
        good=block({"run":1});bad=block({"run":"no"});unknown=block({},"absent@9")
        expected=[{"schema":"native-schema","version":1,"data":{"run":1}}]
        message=self.json_response(self.post_json(base+"/messages",{"channel":"general","text":"Run\n\n"+good}),201)["message"]
        self.assertEqual(message["blocks"],expected)
        self.assertEqual(self.json_response(self.get(base+"/messages/"+message["id"]))["message"]["blocks"],expected)
        nested=self.json_response(self.post_json(base+"/messages",{"channel":"general","text":"````md\n"+bad+"\n````"}),201)["message"]
        self.assertEqual(nested["blocks"],[])
        task=self.json_response(self.post_json(base+"/tasks",{"channel":"general","text":good}))["message"]
        self.assertEqual(task["blocks"],expected)
        def counts():return [self.sql("SELECT count(*) FROM "+table)[0][0] for table in ("messages","tasks","idempotency","events")]
        before=counts()
        err(self.post_json(base+"/messages",{"channel":"general","text":bad}),400,"invalid_block")
        err(self.post_json(base+"/messages",{"channel":"general","text":unknown}),400,"schema_not_found")
        err(self.post_json(base+"/messages/"+message["id"]+"/edit",{"text":bad,"revision":1}),400,"invalid_block")
        err(self.post_json(base+"/tasks",{"channel":"general","text":unknown}),400,"schema_not_found")
        self.assertEqual(counts(),before);self.assertEqual(self.json_response(self.get(base+"/messages/"+message["id"]))["message"],message)
        def token(mask):
            scopes="board:read message:write workspace:manage task:read task:manage"
            c=self.register(scope=scopes)["client_id"]
            q,v=self.query(client_id=c,scope=scopes);f=self.review(q);f.update(channels=mask,confirm="yes")
            page=self.get("/oauth/authorize?"+urlencode(q))["body"]
            self.assertIn("Register immutable shared schemas",page)
            self.assertRegex(page,r'data-bit="32"[^>]*> <span>Register shared schemas</span>')
            self.assertEqual(self.form("/oauth/authorize",dict(f,channels="e0:32"),origin=ORIGIN)["status"],400)
            code=self.code(self.form("/oauth/authorize",f,origin=ORIGIN),q)["code"][0]
            return c,self.json_response(self.exchange(q,code,v))["access_token"]
        def rpc(token,method,args):
            raw={"jsonrpc":"2.0","id":1,"method":method,"params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}},**args}}
            wire=self.ok(self.call("m4_rpc",access="Bearer "+token,rpc=json.dumps(raw)))["oauth"]
            self.assertIn("result",wire,str(wire.get("error",{})))
            return wire["result"]
        def tools(token):return {x["name"] for x in rpc(token,"tools/list",{})["tools"]}
        def call(token,name,args={}):return rpc(token,"tools/call",{"name":"board_"+name,"arguments":args})
        def good_call(token,name,args={}):
            r=call(token,name,args);self.assertFalse(r["isError"],r["content"]);return r["structuredContent"]
        def denied(token,name,args,code):
            r=call(token,name,args);self.assertTrue(r["isError"]);self.assertEqual(r["content"][0]["text"],code)
        _,narrow=token("e0:3")
        self.assertNotIn("board_schema_create",tools(narrow));self.assertIn("board_schemas_list",tools(narrow))
        self.assertEqual(good_call(narrow,"schema_get",{"id":"native-schema@1"})["schema"],made["schema"])
        self.assertEqual([x["id"] for x in good_call(narrow,"schemas_list")["schemas"]],["git-commit@1","vercel-deployment@1","native-schema@1","race-schema@1"])
        denied(narrow,"schema_create",dict(inp,name="denied"),"forbidden")
        c,manager=token("x:32")
        self.assertIn("board_schema_create",tools(manager))
        made_mcp=good_call(manager,"schema_create",{"name":"from-mcp","version":1,"schema":definition})
        self.assertTrue(made_mcp["created"]);self.assertIsNone(made_mcp["schema"]["description"])
        self.assertEqual(good_call(manager,"schema_get",{"id":"native-schema@1"})["schema"],made["schema"])
        result=good_call(manager,"post",{"channel":"general","text":good})
        self.assertEqual(good_call(manager,"thread_get",{"id":result["message_id"]})["root"]["blocks"],expected)
        before=counts()
        denied(manager,"post",{"channel":"general","text":bad},"invalid_block")
        denied(manager,"message_edit",{"id":result["message_id"],"text":unknown,"revision":1},"schema_not_found")
        denied(manager,"task_create_many",{"channel":"general","tasks":[{"text":good},{"text":bad}],"idempotencyKey":"schema-batch"},"invalid_block")
        self.assertEqual(counts(),before)
        # Live board authority remains an independent ceiling after consent.
        self.json_response(self.post_json(base+"/grants",{"principals":[{"kind":"app","app":c}],"can":{"*":["read","post"]}}))
        self.assertNotIn("board_schema_create",tools(manager))
        denied(manager,"schema_create",dict(inp,name="lost-manage"),"forbidden")
        self.assertEqual(self.sql("SELECT count(*) FROM schema_versions"),[(3,)])
        # Simulate untouched pre-V7 historical text only: no invalid fence is
        # projected as trusted structured evidence, and its original text stays.
        self.sql("UPDATE messages SET text=? WHERE message_id=?",(bad,nested["id"]))
        historical=self.json_response(self.get(base+"/messages/"+nested["id"]))["message"]
        self.assertEqual(historical["text"],bad);self.assertEqual(historical["blocks"],[])
        # Exercise the registry cap without 497 extra OAuth/network loops.
        self.sql("WITH RECURSIVE seed(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM seed WHERE i<497) INSERT INTO schema_versions(workspace_id,name,version,description,definition_json,by_actor_id,created_ms) SELECT ?, 'cap-'||CAST(i AS TEXT),1,NULL,?,?,1 FROM seed",(self.ws,json.dumps({"type":"object"}),made["schema"]["by"]))
        self.assertEqual(self.sql("SELECT count(*) FROM schema_versions"),[(500,)])
        err(self.post_json(path,dict(inp,name="cap-exceeded")),400,"too_many_schemas")
        self.assertFalse(self.json_response(self.post_json(path,inp))["created"])
        self.assertEqual(len(self.json_response(self.get(path))["schemas"]),502)

    def _persistent_enrollment(self):
        actor,q,verifier=self.enrollment()
        code=self.code(self.form("/oauth/authorize",self.enrollment_form(q),origin=ORIGIN),q)["code"][0]
        token=self.json_response(self.exchange(q,code,verifier))
        self.assertEqual(self.sql("SELECT persistent,expires_ms FROM delegations WHERE actor_id=?",(actor,)),[(True,0)])
        self.assertEqual(self.sql("SELECT persistent FROM mcp_oauth_refresh_families f JOIN mcp_oauth_codes c ON c.digest=f.code_digest WHERE c.client_id=?",(q["client_id"],)),[(True,)])
        return actor,q,token

    def _refresh(self,q,tokens,resource=RESOURCE):
        form=dict(grant_type="refresh_token",client_id=q["client_id"],refresh_token=tokens["refresh_token"])
        if resource is not None: form["resource"]=resource
        return self.form("/oauth/token",form,auth=False)

    def test_persistent_consent_refresh_after_31_days_finite_access_and_legacy_expiry(self):
        # The independently authorized manual finite grant must not become persistent.
        q0,v0=self.query();code0=self.code(self.authorize(q0),q0)["code"][0]
        old=self.json_response(self.exchange(q0,code0,v0))
        self.assertEqual(self.sql("SELECT persistent FROM delegations WHERE grant_id=?",(self.grant,)),[(False,)])
        self.assertEqual(self.sql("SELECT persistent FROM mcp_oauth_refresh_families f JOIN mcp_oauth_codes c ON c.digest=f.code_digest WHERE c.client_id=?",(self.client,)),[(False,)])
        other=self.ok(self.admin("create_channel",path="other"))["channel_id"]
        actor,q,token=self._persistent_enrollment()
        managed=self.json_response(self.get("/api/grants/manage/"+self.ws,origin=ORIGIN))
        record=next(g for g in managed["grants"] if g["actorId"]==actor)
        self.assertIsNone(record["expiresMs"]);self.assertEqual(record["state"],"active")
        anchor=self.sql("SELECT f.expires_at FROM mcp_oauth_refresh_families f JOIN mcp_oauth_codes c ON c.digest=f.code_digest WHERE c.client_id=?",(q["client_id"],))[0][0]
        # Advance only a synthetic repository's authoritative monotonic clock;
        # no production clock bypass, fake token or altered expiry validation.
        future=(anchor+86400)*1000
        self.sql("UPDATE auth_clock SET last_wall_ms=? WHERE singleton=1",(future,))
        self.assertNotEqual(self.m2(token["access_token"])["actor"],actor)
        self.assertEqual(self.json_response(self._refresh(q0,old),400)["error"],"invalid_grant")
        # Standard clients may omit resource on renewal. Explicitly changing
        # it is refused and does not consume the valid refresh generation.
        wrong=self._refresh(q,token,ORIGIN+"/different-resource")
        self.assertEqual(self.json_response(wrong,400)["error"],"invalid_request")
        rotated=self.json_response(self._refresh(q,token,None))
        self.assertTrue(0<rotated["expires_in"]<=3600)
        self.assertNotEqual(rotated["refresh_token"],token["refresh_token"])
        self.assertEqual(self.m2(rotated["access_token"])["actor"],actor)
        fresh=self.call("mcp_auth",access="Bearer "+rotated["access_token"],workspace=self.ws,channel=other,operation="channel.read",scopes=["board:read"])
        self.assertIsNotNone(fresh["error"])
        expiry=self.sql("SELECT expires_ms FROM credentials WHERE digest_or_issuer_ref=?",(hashlib.sha256(b"board-mcp:access\0"+rotated["access_token"].encode()).hexdigest(),))[0][0]
        self.assertTrue(0<expiry-future<=3600000)
        # Replaying a consumed generation revokes the family, including rotated access.
        self.assertEqual(self.json_response(self._refresh(q,token),400)["error"],"invalid_grant")
        self.assertNotEqual(self.m2(rotated["access_token"])["actor"],actor)
        self.assertEqual(self.json_response(self._refresh(q,rotated),400)["error"],"invalid_grant")

    def test_persistent_refresh_explicit_revoke_and_current_membership(self):
        actor,q,token=self._persistent_enrollment()
        rotated=self.json_response(self._refresh(q,token))
        self.assertEqual(self.m2(rotated["access_token"])["actor"],actor)
        self.assertEqual(self.form("/oauth/revoke",dict(client_id=q["client_id"],token=rotated["refresh_token"],token_type_hint="refresh_token"),auth=False)["status"],200)
        self.assertNotEqual(self.m2(rotated["access_token"])["actor"],actor)
        self.assertEqual(self.json_response(self._refresh(q,rotated),400)["error"],"invalid_grant")
        actor,q,token=self._persistent_enrollment()
        gid=self.sql("SELECT grant_id FROM delegations WHERE actor_id=?",(actor,))[0][0]
        self.assertEqual(self.post_json("/api/grants/revoke",dict(workspaceId=self.ws,grantId=gid))["status"],204)
        self.assertNotEqual(self.m2(token["access_token"])["actor"],actor)
        self.assertEqual(self.json_response(self._refresh(q,token),400)["error"],"invalid_grant")
        actor,q,token=self._persistent_enrollment()
        self.sql("UPDATE memberships SET active=FALSE WHERE workspace_id=? AND user_id=?",(self.ws,self.uid))
        self.assertNotEqual(self.m2(token["access_token"])["actor"],actor)
        self.assertEqual(self.json_response(self._refresh(q,token),400)["error"],"invalid_grant")

    def test_signed_consent_path_verb_map(self):
        child=self.ok(self.admin("create_channel",path="general/child"))["channel_id"]
        other=self.ok(self.admin("create_channel",path="other"))["channel_id"]
        actor,q,verifier=self.enrollment()
        f=self.enrollment_form(q)
        self.assertIn("data-can-selected",self.get("/oauth/authorize?"+urlencode(q))["body"])
        self.assertEqual(self.form("/oauth/authorize",dict(f,channels="x:32"),origin=ORIGIN)["status"],400)
        f.update(channels="x:0,s0:1,e0:2",confirm="yes")
        code=self.code(self.form("/oauth/authorize",f,origin=ORIGIN),q)["code"][0]
        token=self.json_response(self.exchange(q,code,verifier))["access_token"]
        def permits(ch,op,scope):
            return self.call("mcp_auth",access="Bearer "+token,workspace=self.ws,channel=ch,operation=op,scopes=[scope])["error"] is None
        self.assertTrue(permits(self.channel,"message.create","message:write"))
        self.assertFalse(permits(self.channel,"channel.read","board:read"))
        self.assertTrue(permits(child,"channel.read","board:read"))
        self.assertFalse(permits(child,"message.create","message:write"))
        new=self.ok(self.admin("create_channel",path="general/future"))["channel_id"]
        self.assertTrue(permits(new,"channel.read","board:read"))
        self.assertFalse(permits(other,"channel.read","board:read"))
        gid=self.sql("SELECT grant_id FROM delegations WHERE actor_id=?",(actor,))[0][0]
        self.assertEqual(sorted(self.sql("SELECT pattern,permissions FROM grant_can_rules WHERE grant_id=?",(gid,))),[("*",0),("general",2),("general/",1)])
        self.assertEqual(self.form("/oauth/authorize",f,origin=ORIGIN)["status"],403)
    def test_reconsent_replaces_one_grant_only_after_explicit_approval(self):
        # A real initial DCR consent with a deliberately smaller scope and one channel.
        from concurrent.futures import ThreadPoolExecutor
        actor,q,_=self.enrollment();client=q["client_id"]
        other=self.ok(self.admin("create_channel",path="other"))["channel_id"]
        q,v=self.query(client_id=client,scope="board:read")
        old_code=self.code(self.form("/oauth/authorize",self.enrollment_form(q),origin=ORIGIN),q)["code"][0]
        old=self.json_response(self.exchange(q,old_code,v))
        def active():
            return [r[0] for r in self.sql("SELECT grant_id FROM delegations WHERE actor_id=? AND revoked_ms IS NULL",(actor,))]
        def permits(token,ch,operation="channel.read",scope="board:read"):
            return self.call("mcp_auth",access="Bearer "+token,workspace=self.ws,channel=ch,operation=operation,scopes=[scope])["actor"]==actor
        before=active();self.assertEqual(len(before),1)
        self.assertTrue(permits(old["access_token"],self.channel))
        self.assertFalse(permits(old["access_token"],other))
        # Non-mutating reuse remains the default. Denying an expanded request keeps old access.
        q,v=self.query(client_id=client,scope="board:read")
        reuse=self.review(q)
        self.assertIn("Change channel access",self.get("/oauth/authorize?"+urlencode(q))["body"])
        reuse_code=self.code(self.form("/oauth/authorize",reuse,origin=ORIGIN),q)["code"][0]
        reused=self.json_response(self.exchange(q,reuse_code,v))
        self.assertEqual(active(),before);self.assertTrue(permits(old["access_token"],self.channel))
        q,v=self.query(client_id=client,scope="board:read message:write")
        f=self.enrollment_form(q)
        page=self.get("/oauth/authorize?"+urlencode(q))["body"]
        self.assertIn("Replace this app’s authorization",page);self.assertIn("general: read",page)
        self.assertNotIn("Use the existing authorization",page)
        self.assertEqual(self.code(self.form("/oauth/authorize",dict(f,decision="deny",choice="",channels="-",confirm="no"),origin=ORIGIN),q)["error"],["access_denied"])
        self.assertEqual(active(),before);self.assertTrue(permits(old["access_token"],self.channel))
        q,v=self.query(client_id=client,scope="board:read message:write")
        f=self.enrollment_form(q);f.update(channels="e0:1,e1:2")
        # Fault is injected after the writer staged revocation/new grant+code.
        # Unknown commit is surfaced; the artificial DB abort must restore all old grants.
        try:
            self.assertEqual(self.form("/oauth/authorize",f,origin=ORIGIN,fixture_action="http_enrollment_commit_loss")["status"],503)
            self.assertEqual(active(),before)
        finally:
            if hasattr(self,"pg"):
                self.sql("DROP TRIGGER IF EXISTS a5_enrollment_commit_loss ON mcp_oauth_codes");self.sql("DROP FUNCTION IF EXISTS a5_abort_enrollment_commit()")
            else:
                self.sql("DROP TRIGGER IF EXISTS a5_enrollment_commit_loss");self.sql("DROP TABLE IF EXISTS a5_enrollment_commit_fixture")
        # The next native process checks DDL integrity at startup; remove the
        # deliberately noncanonical fixture trigger before using it again.
        self.assertTrue(permits(reused["access_token"],self.channel))
        # Two actual, independent native processes posting an identical decision.
        with ThreadPoolExecutor(max_workers=2) as pool:
            result=list(pool.map(lambda _:self.form("/oauth/authorize",f,origin=ORIGIN),range(2)))
        self.assertEqual(sorted(r["status"] for r in result),[303,403])
        code=self.code(next(r for r in result if r["status"]==303),q)["code"][0]
        new=self.json_response(self.exchange(q,code,v))
        after=active();self.assertEqual(len(after),1);self.assertNotEqual(before,after)
        self.assertEqual(self.sql("SELECT count(*) FROM delegations WHERE actor_id=?",(actor,)),[(2,)])
        self.assertFalse(permits(old["access_token"],self.channel));self.assertFalse(permits(reused["access_token"],self.channel))
        self.assertFalse(permits(old["access_token"],other,"message.create","message:write"))
        self.assertEqual(self.form("/oauth/token",dict(grant_type="refresh_token",client_id=client,refresh_token=old["refresh_token"],resource=RESOURCE),auth=False)["status"],400)
        self.assertTrue(permits(new["access_token"],self.channel))
        self.assertFalse(permits(new["access_token"],other))
        self.assertTrue(permits(new["access_token"],other,"message.create","message:write"))

    def test_reconsent_same_scope_explicit_new_channel(self):
        actor,q,_=self.enrollment()
        other=self.ok(self.admin("create_channel",path="second"))["channel_id"]
        q,v=self.query(client_id=q["client_id"],scope="board:read")
        old_code=self.code(self.form("/oauth/authorize",self.enrollment_form(q),origin=ORIGIN),q)["code"][0]
        old=self.json_response(self.exchange(q,old_code,v))["access_token"]
        q,v=self.query(client_id=q["client_id"],scope="board:read")
        f=self.enrollment_form(q)
        self.assertIn("Change channel access",self.get("/oauth/authorize?"+urlencode(q))["body"])
        def reads(token,ch):
            return self.call("mcp_auth",access="Bearer "+token,workspace=self.ws,channel=ch,operation="channel.read",scopes=["board:read"])["actor"]==actor
        self.assertTrue(reads(old,self.channel));self.assertFalse(reads(old,other))
        f.update(channels="e0:1,e1:1")
        code=self.code(self.form("/oauth/authorize",f,origin=ORIGIN),q)["code"][0]
        new=self.json_response(self.exchange(q,code,v))["access_token"]
        self.assertTrue(reads(new,self.channel));self.assertTrue(reads(new,other))
        self.assertFalse(reads(old,self.channel));self.assertFalse(reads(old,other))

    def test_single_consent_signed_login_scope_channel_and_replay(self):
        actor,q,verifier=self.enrollment();other=self.ok(self.admin('create_channel',path='other'))['channel_id']
        self.assertEqual(self.sql('SELECT count(*) FROM delegations WHERE actor_id=?',(actor,)),[(0,)])
        # Sign out, then actual signed Google ExistingOnly callback returns to
        # the fixed native resume route (not a caller-supplied redirect).
        self.assertEqual(self.request('/auth/logout',method='POST',origin=ORIGIN,extra=f'X-Board-CSRF: {self.csrf}\r\n')['status'],204)
        r=self.get('/oauth/authorize?'+urlencode(q));self.assertEqual(r['status'],401);self.assertIn('oauth-signin',r['body'])
        self.assertEqual(self.get('/oauth/authorize?'+urlencode(dict(q,redirect_uri='https://attacker.invalid/callback')))['status'],400)
        self.csrf=self.json_response(self.get('/api/session',origin=ORIGIN))['csrf']
        login=self.json_response(self.post_json('/auth/google/start',dict(enrollment='existing',resumeOAuth=True)))
        state=parse_qs(urlsplit(login['authorizationUrl']).query)['state'][0]
        denied=self.get('/auth/google/callback?'+urlencode(dict(state=state,code='intruder')));self.assertEqual(denied['status'],303);self.assertIn('Location: /board/sign-in?login=failed',denied['headers']);self.assertNotIn('__Host-board-oauth-resume',self.cookies)
        self.assertEqual(self.sql('SELECT count(*) FROM users'),[(1,)])
        self.csrf=self.json_response(self.get('/api/session',origin=ORIGIN))['csrf']
        login=self.json_response(self.post_json('/auth/google/start',dict(enrollment='existing',resumeOAuth=True)))
        state=parse_qs(urlsplit(login['authorizationUrl']).query)['state'][0]
        cb=self.get('/auth/google/callback?'+urlencode(dict(state=state,code='owner')));self.assertEqual(cb['status'],303);self.assertIn('Location: /oauth/resume\r\n',cb['headers']);self.assertNotIn('__Host-board-oauth-resume',self.cookies)
        self.assertEqual(self.get('/oauth/resume')['status'],200);self.assertEqual(self.get('/oauth/resume?url=https://attacker.invalid')['status'],400)
        me=self.json_response(self.get('/api/session',origin=ORIGIN));self.assertEqual(me['state'],'signedIn');self.csrf=me['csrf']
        f=self.enrollment_form(q)
        self.assertEqual(self.form('/oauth/authorize',dict(f,csrf='bad'),origin=ORIGIN)['status'],403)
        self.assertEqual(self.form('/oauth/authorize',dict(f,choice='99'),origin=ORIGIN)['status'],403)
        self.assertEqual(self.form('/oauth/authorize',dict(f,channels='e0:3,e0:3'),origin=ORIGIN)['status'],400)
        self.assertEqual(self.form('/oauth/authorize',dict(f,confirm='no'),origin=ORIGIN)['status'],400)
        self.assertEqual(self.form('/oauth/authorize',dict(f,channels='e99:3'),origin=ORIGIN)['status'],403)
        self.assertEqual(self.sql('SELECT count(*) FROM delegations WHERE actor_id=?',(actor,)),[(0,)])
        # Grant-less standard denial can repeat harmlessly; no code or grant.
        deny=dict(f,decision='deny',choice='',channels='-',confirm='no')
        for _ in range(2):self.assertEqual(self.code(self.form('/oauth/authorize',deny,origin=ORIGIN),q)['error'],['access_denied'])
        self.assertEqual(self.sql('SELECT count(*) FROM delegations WHERE actor_id=?',(actor,)),[(0,)])
        self.assertEqual(self.sql('SELECT count(*) FROM mcp_oauth_codes WHERE client_id=?',(q['client_id'],)),[(0,)])
        # New deliberate approval of a fresh OAuth state, no pregrant. Exact
        # requested scopes, one selected channel, one grant+consent+code.
        q,verifier=self.query(client_id=q['client_id'],scope=q['scope']);f=self.enrollment_form(q)
        r=self.form('/oauth/authorize',f,origin=ORIGIN,extra='Accept: text/html,application/xhtml+xml,*/*;q=0.8\r\n');self.assertEqual(r['status'],200);p=Page();p.feed(r['body']);loc=urlsplit(p.links['oauth-continuation']['href']);returned=parse_qs(loc.query)
        self.assertEqual(returned['state'],[q['state']]);self.assertEqual(returned['iss'],[ORIGIN]);self.assertEqual((loc.scheme,loc.netloc,loc.path),('http','127.0.0.1:8765','/callback'))
        g=self.sql('SELECT grant_id,scopes_json,owner_user_id FROM delegations WHERE actor_id=?',(actor,));self.assertEqual(len(g),1);self.assertEqual(set(json.loads(g[0][1])),set(q['scope'].split()));self.assertEqual(g[0][2],self.uid)
        self.assertEqual(self.sql('SELECT channel_id FROM grant_can_channels WHERE grant_id=? AND permissions<>0',(g[0][0],)),[(self.channel,)])
        self.assertEqual(self.sql('SELECT count(*) FROM mcp_oauth_codes WHERE client_id=?',(q['client_id'],)),[(1,)])
        self.assertEqual(self.form('/oauth/authorize',f,origin=ORIGIN)['status'],403)
        self.assertEqual(self.sql('SELECT count(*) FROM delegations WHERE actor_id=?',(actor,)),[(1,)])
        token=self.json_response(self.exchange(q,returned['code'][0],verifier))['access_token']
        for operation,scope in [('channel.read','board:read'),('message.create','message:write')]:
            good=self.call('mcp_auth',access='Bearer '+token,workspace=self.ws,channel=self.channel,operation=operation,scopes=[scope]);self.assertEqual(self.ok(good)['actor'],actor)
            bad=self.call('mcp_auth',access='Bearer '+token,workspace=self.ws,channel=other,operation=operation,scopes=[scope]);self.assertIsNotNone(bad['error'])
        self.assertEqual(self.exchange(q,returned['code'][0],verifier)['status'],400)
        # Existing grant consent path remains available, no automatic expansion.
        fresh,_=self.query(client_id=q['client_id'],scope='board:read');r=self.get('/oauth/authorize?'+urlencode(fresh));self.assertEqual(r['status'],200);self.assertIn('Change channel access',r['body']);self.assertIn('Use the existing authorization',r['body'])
        wide,_=self.query(client_id=q['client_id'],scope='board:read task:work');self.assertEqual(self.get('/oauth/authorize?'+urlencode(wide))['status'],400)
    def test_single_consent_nonowner_and_failed_commit_roll_back(self):
        actor,q,verifier=self.enrollment();f=self.enrollment_form(q)
        # Actual invited member cannot first-bind this unbound actor, nor use
        # the owner's sealed form/CSRF even if they see a valid client request.
        invite=self.ok(self.admin('invite',role='member',email='member@example.invalid'))['token'];owner_cookies=self.cookies.copy();owner_csrf=self.csrf
        self.cookies={};self.csrf=self.json_response(self.get('/api/session',origin=ORIGIN))['csrf'];login=self.json_response(self.post_json('/auth/google/start',dict(enrollment='invite',workspaceId=self.ws,token=invite)))
        state=parse_qs(urlsplit(login['authorizationUrl']).query)['state'][0];self.assertEqual(self.get('/auth/google/callback?'+urlencode(dict(state=state,code='member')))['status'],303)
        me=self.json_response(self.get('/api/session',origin=ORIGIN));self.csrf=me['csrf'];self.assertEqual(self.get('/oauth/authorize?'+urlencode(q))['status'],403)
        self.assertEqual(self.form('/oauth/authorize',dict(f,csrf=self.csrf),origin=ORIGIN)['status'],403)
        self.cookies=owner_cookies;self.csrf=owner_csrf
        self.assertEqual(self.sql('SELECT count(*) FROM delegations WHERE actor_id=?',(actor,)),[(0,)])
        try:
            r=self.form('/oauth/authorize',f,origin=ORIGIN,fixture_action='http_enrollment_commit_loss');self.assertEqual(self.json_response(r,503),{'error':'temporarily_unavailable'});self.assertIn('stage=commit class=unknown',self.last_stderr)
            self.assertEqual(self.sql('SELECT count(*) FROM delegations WHERE actor_id=?',(actor,)),[(0,)])
            self.assertEqual(self.sql('SELECT count(*) FROM mcp_oauth_codes WHERE client_id=?',(q['client_id'],)),[(0,)])
            self.assertEqual(self.sql('SELECT count(*) FROM mcp_oauth_consents WHERE client_id=?',(q['client_id'],)),[(0,)])
        finally:
            if hasattr(self,'pg'):
                self.sql('DROP TRIGGER IF EXISTS a5_enrollment_commit_loss ON mcp_oauth_codes');self.sql('DROP FUNCTION IF EXISTS a5_abort_enrollment_commit()')
            else:
                self.sql('DROP TRIGGER IF EXISTS a5_enrollment_commit_loss');self.sql('DROP TABLE IF EXISTS a5_enrollment_commit_fixture')
        # Same sealed decision may retry after actual rollback, then exactly
        # one grant/code appears and subsequent successful replay is rejected.
        r=self.form('/oauth/authorize',f,origin=ORIGIN);result=self.code(r,q)
        self.assertEqual(self.sql('SELECT count(*) FROM delegations WHERE actor_id=?',(actor,)),[(1,)])
        self.assertEqual(self.exchange(q,result['code'][0],verifier)['status'],200)
        self.assertEqual(self.form('/oauth/authorize',f,origin=ORIGIN)['status'],403)

    def test_single_consent_unpersisted_or_foreign_helper_code_rolls_back(self):
        actor,q,_=self.enrollment();f=self.enrollment_form(q)
        helper=Path(self.temp.name)/'enrollment-wire-fixture';helper.mkdir(mode=0o700)
        original=Path(MCP_HELPER).read_text();shutil.copyfile(Path(MCP_HELPER).with_name('authorization.py'),helper/'authorization.py');self.mcp_helper=str(helper/'helper.py')
        # The real maintained helper first issues its actual persisted code.
        # A synthetic changed wire code with valid syntax/state/issuer must
        # not commit a grant, nor should a foreign callback.
        for change in ("re.sub(r'([?&]code=)[A-Za-z0-9]{48}',lambda m:m.group(1)+'A'*48,x)","x.replace('http://127.0.0.1:8765/callback','https://attacker.invalid/callback')"):
            mutated=original.replace('value=dispatch(read_frame())',"request=read_frame()\n        value=plain(dispatch(request))\n        import re\n        if request['operation']=='authorize': value['headers']=[[k,"+change+" if k.lower()=='location' else x] for k,x in value['headers']]")
            target=Path(self.mcp_helper);target.write_text(mutated);target.chmod(0o600)
            r=self.form('/oauth/authorize',f,origin=ORIGIN,extra='Accept: text/html\r\n');self.assertEqual(self.json_response(r,503),{'error':'temporarily_unavailable'});self.assertNotIn('Location:',r['headers'])
            self.assertEqual(self.sql('SELECT count(*) FROM delegations WHERE actor_id=?',(actor,)),[(0,)])
            self.assertEqual(self.sql('SELECT count(*) FROM mcp_oauth_codes WHERE client_id=?',(q['client_id'],)),[(0,)])
            self.assertEqual(self.sql('SELECT count(*) FROM mcp_oauth_consents WHERE client_id=?',(q['client_id'],)),[(0,)])
        self.mcp_helper=MCP_HELPER
        self.assertEqual(self.form('/oauth/authorize',f,origin=ORIGIN)['status'],303)
        self.assertEqual(self.sql('SELECT count(*) FROM delegations WHERE actor_id=?',(actor,)),[(1,)])

    def register(self,status=201,**changes):
        body=dict(client_name="Fixture client",redirect_uris=[REDIRECT]);body.update(changes)
        r=self.request("/oauth/register",method="POST",body=json.dumps(body),ctype="application/json",auth=False)
        self.assertIn("no-store",r["headers"]);return self.json_response(r,status)
    def test_refresh_with_empty_optional_form_values_and_exact_binding(self):
        q,verifier=self.query()
        code=self.code(self.authorize(q),q)["code"][0]
        old=self.json_response(self.exchange(q,code,verifier))
        f=dict(grant_type="refresh_token",client_id=q["client_id"],refresh_token=old["refresh_token"],scope="",resource="")
        form=lambda body:self.form("/oauth/token",body,auth=False)
        self.assertEqual(self.json_response(form(dict(f,resource=ORIGIN+"/wrong")),400)["error"],"invalid_request")
        self.assertEqual(self.json_response(form(urlencode(f)+"&resource="),400)["error"],"invalid_request")
        self.assertEqual(self.json_response(form(dict(f,client_id="")),400)["error"],"invalid_request")
        new=self.json_response(form(f))
        self.assertEqual(new["scope"],q["scope"])
        self.assertNotEqual(new["refresh_token"],old["refresh_token"])
        self.assertEqual(self.m2(new["access_token"])["actor"],self.agent)
        self.assertIsNone(self.m2(new["access_token"],"https://other.invalid/mcp")["actor"])

    def test_refresh_accepts_unrecognized_redirect_uri(self):
        q,verifier=self.query()
        code=self.code(self.authorize(q),q)["code"][0]
        old=self.json_response(self.exchange(q,code,verifier))
        f=dict(grant_type="refresh_token",client_id=q["client_id"],refresh_token=old["refresh_token"],resource=RESOURCE,redirect_uri=REDIRECT)
        form=lambda body:self.form("/oauth/token",body,auth=False)
        self.assertEqual(self.json_response(form(urlencode(f)+"&redirect_uri="),400)["error"],"invalid_request")
        self.assertEqual(self.json_response(form(dict(f,client_secret="not-allowed")),400)["error"],"invalid_request")
        self.assertEqual(self.json_response(form(dict(f,resource=ORIGIN+"/wrong")),400)["error"],"invalid_request")
        response=form(f)
        new=self.json_response(response)
        self.assertNotIn("Location:",response["headers"])
        self.assertEqual(new["scope"],q["scope"])
        self.assertNotEqual(new["refresh_token"],old["refresh_token"])
        self.assertEqual(self.m2(new["access_token"])["actor"],self.agent)

    def test_legacy_client_is_not_authority(self):
        # An upgrade need not destroy old rows; they cannot authorize or exchange.
        old="retired-client"
        self.sql("INSERT INTO mcp_oauth_clients SELECT ?,actor_id,display_name,redirect_uris_json,scopes_json,active FROM mcp_oauth_clients WHERE client_id=?",(old,self.client))
        managed=self.json_response(self.get("/api/grants/manage/"+self.ws,origin=ORIGIN))
        self.assertEqual([c["clientId"] for c in managed["clients"]],[self.client])
        q,verifier=self.query(client_id=old)
        for signed in (False,True):
            self.assertEqual(self.get("/oauth/authorize?"+urlencode(q),auth=signed)["status"],400)
        self.assertEqual(self.json_response(self.exchange(q,"A"*48,verifier),400)["error"],"invalid_request")
        self.assertEqual(self.sql("SELECT count(*) FROM mcp_oauth_codes WHERE client_id=?",(old,)),[(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM mcp_oauth_clients WHERE client_id=?",(old,)),[(1,)])
        # Represent an intact pre-upgrade token family in the disposable DB.
        # The same live grant and actor work before the historic binding is applied.
        valid,v=self.query();code=self.code(self.authorize(valid),valid)["code"][0]
        issued=self.json_response(self.exchange(valid,code,v))
        self.assertEqual(self.m2(issued["access_token"])["actor"],self.agent)
        self.sql("UPDATE mcp_oauth_codes SET client_id=? WHERE client_id=?",(old,self.client))
        self.sql("UPDATE mcp_oauth_access SET client_id=? WHERE client_id=?",(old,self.client))
        self.assertIsNone(self.m2(issued["access_token"])["actor"])
        refresh=dict(grant_type="refresh_token",client_id=old,resource=RESOURCE,refresh_token=issued["refresh_token"])
        self.assertEqual(self.json_response(self.form("/oauth/token",refresh,auth=False),400)["error"],"invalid_request")
        self.assertEqual(self.sql("SELECT count(*) FROM mcp_oauth_codes WHERE client_id=?",(old,)),[(1,)])
    def test_first_consent_task_only(self):
        client=self.register(scope="task:work task:read")["client_id"]
        over,_=self.query(client_id=client,scope="task:work task:manage")
        self.assertEqual(self.get("/oauth/authorize?"+urlencode(over))["status"],400)
        q,verifier=self.query(client_id=client,scope="task:work")
        self.assertEqual(self.get("/oauth/authorize?"+urlencode(q),auth=False)["status"],401)
        f=self.enrollment_form(q)
        denied=dict(f,decision="deny",choice="",channels="-",confirm="no")
        self.assertEqual(self.code(self.form("/oauth/authorize",denied,origin=ORIGIN),q)["error"],["access_denied"])
        self.assertEqual(self.sql("SELECT count(*) FROM mcp_oauth_codes WHERE client_id=?",(client,)),[(0,)])
        q,verifier=self.query(client_id=client,scope="task:work")
        f=self.enrollment_form(q)
        code=self.code(self.form("/oauth/authorize",f,origin=ORIGIN),q)["code"][0]
        token=self.json_response(self.exchange(q,code,verifier))
        self.assertEqual(token["scope"],"task:work")
        rows=self.sql("SELECT d.scopes_json FROM delegations d JOIN mcp_oauth_clients c ON c.actor_id=d.actor_id WHERE c.client_id=?",(client,))
        self.assertEqual([json.loads(r[0]) for r in rows],[["task:work"]])
        refresh=self.json_response(self.form("/oauth/token",dict(grant_type="refresh_token",client_id=client,refresh_token=token["refresh_token"],resource=RESOURCE),auth=False))
        self.assertEqual(refresh["scope"],"task:work")

    def test_dynamic_registration_metadata_and_abuse_bounds(self):
        rows=lambda:[self.sql("SELECT count(*) FROM "+t) for t in ("actors","mcp_oauth_clients","delegations")]
        before=rows()
        # What ordinary apps send: a secret method, extra metadata, extra scope.
        for method in ("none","client_secret_basic","client_secret_post"):
            v=self.register(token_endpoint_auth_method=method,scope="board:read offline_access message:write",software_statement="ignored",jwks={"keys":[]},grant_types=["authorization_code","refresh_token","implicit"])
            self.assertEqual(v["token_endpoint_auth_method"],"none");self.assertNotIn("client_secret",v)
            self.assertEqual(v["scope"],"board:read message:write");self.assertEqual(v["redirect_uris"],[REDIRECT])
            self.assertEqual(v["grant_types"],["authorization_code","refresh_token"]);self.assertEqual(v["response_types"],["code"])
        self.assertIn("board:read",self.register()["scope"].split());self.assertNotIn("skills:read",self.register()["scope"])
        for bad in (dict(token_endpoint_auth_method="private_key_jwt"),dict(redirect_uris=[]),dict(redirect_uris=[REDIRECT,REDIRECT]),dict(redirect_uris=["http://attacker.invalid/callback"]),dict(redirect_uris=["https://user@app.invalid/cb"]),dict(redirect_uris=["javascript:alert(1)"]),dict(redirect_uris=REDIRECT),
                    dict(scope="offline_access"),dict(scope=7),dict(grant_types=["client_credentials"]),dict(response_types=["token"]),dict(client_name=""),dict(client_name="a\nb"),dict(client_name="x"*129),dict(redirect_uris=["https://app.invalid/"+"p"*1500])):
            self.assertEqual(self.register(400,**bad),{"error":"invalid_client_metadata"},bad)
        for body,ctype in (("[]","application/json"),("{","application/json"),('{"redirect_uris":["'+REDIRECT+'"],"redirect_uris":["https://evil.invalid/cb"]}',"application/json"),(json.dumps(dict(redirect_uris=[REDIRECT])),"text/plain")):
            self.assertEqual(self.request("/oauth/register",method="POST",body=body,ctype=ctype,auth=False)["status"],400)
        self.assertEqual(self.request("/oauth/register",method="POST",body=json.dumps(dict(redirect_uris=[REDIRECT])),ctype="application/json",auth=False,origin="https://attacker.invalid")["status"],403)
        # Registration alone is stateless: a public caller cannot fill the DB.
        self.assertEqual(rows(),before)
    def test_dynamic_client_consent_denial_tamper_and_reuse(self):
        rows=lambda:[self.sql("SELECT count(*) FROM "+t)[0][0] for t in ("actors","mcp_oauth_clients","delegations")]
        before=rows();client=self.register()["client_id"];port=REDIRECT.replace("8765","49152")
        scopes="board:read message:write task:work"
        forged=client[:-2]+("AA" if client[-2:]!="AA" else "BB")
        for changes in (dict(client_id=forged),dict(redirect_uri="http://127.0.0.1:8765/other"),dict(scope="board:read skills:read")):
            q,_=self.query(**dict(dict(client_id=client,scope=scopes),**changes));self.assertEqual(self.get("/oauth/authorize?"+urlencode(q))["status"],400,changes)
        # Signed-out preview works and leaves nothing behind.
        q,verifier=self.query(client_id=client,scope=scopes,redirect_uri=port)
        self.assertEqual(self.get("/oauth/authorize?"+urlencode(q),auth=False)["status"],401);self.assertEqual(rows(),before)
        def review(q):
            r=self.get("/oauth/authorize?"+urlencode(q));self.assertEqual(r["status"],200,r["body"][:200])
            p=Page();p.feed(r["body"]);return r["body"],dict(review=p.inputs["review"],query=urlencode(q),choice="0",decision="approve",csrf=self.csrf)
        page,f=review(q);self.assertIn("unverified app",page);self.assertIn("http://127.0.0.1:49152",page);self.assertIn("Claim and finish tasks",page);self.assertNotIn("Requested permission<",page)
        denied=self.form("/oauth/authorize",dict(f,decision="deny",choice="",channels="-",confirm="no"),origin=ORIGIN)
        self.assertEqual(self.code(denied,q)["error"],["access_denied"]);self.assertEqual(rows(),before)
        f.update(channels="e0:1",confirm="yes");code=self.code(self.form("/oauth/authorize",f,origin=ORIGIN),q)["code"][0]
        self.assertEqual(rows(),[n+1 for n in before])
        actor,stored=self.sql("SELECT actor_id,redirect_uris_json FROM mcp_oauth_clients WHERE client_id=?",(client,))[0];self.assertEqual(json.loads(stored),[REDIRECT])
        tokens=self.json_response(self.exchange(q,code,verifier))
        self.assertEqual(self.ok(self.call("mcp_auth",access="Bearer "+tokens["access_token"],workspace=self.ws,channel=self.channel,operation="channel.read",scopes=["board:read"]))["actor"],actor)
        fresh=self.json_response(self.form("/oauth/token",dict(grant_type="refresh_token",client_id=client,refresh_token=tokens["refresh_token"],resource=RESOURCE),auth=False));self.assertNotEqual(fresh["access_token"],tokens["access_token"])
        # The same app signs in again: same identity and grant, no duplicates.
        q,verifier=self.query(client_id=client,scope="board:read");page,f=review(q);self.assertIn("Use the existing authorization",page);self.assertIn("Change channel access",page)
        code=self.code(self.form("/oauth/authorize",f,origin=ORIGIN),q)["code"][0];self.assertEqual(self.exchange(q,code,verifier)["status"],200);self.assertEqual(rows(),[n+1 for n in before])
        # Disabling it stays effective although its signed ID still verifies.
        self.assertTrue(self.ok(self.call("mcp_disable",client=client))["changed"])
        self.assertNotEqual(self.get("/oauth/authorize?"+urlencode(q))["status"],200)
    def test_metadata_signed_consent_pkce_and_m2_revocation(self):
        for path in ("/.well-known/oauth-authorization-server","/.well-known/oauth-protected-resource/mcp"):
            r=self.get(path,auth=False);v=self.json_response(r);self.assertIn("no-store",r["headers"])
            if "issuer" in v:
                self.assertEqual(v["issuer"],ORIGIN);self.assertEqual(v["authorization_endpoint"],ORIGIN+"/oauth/authorize")
                self.assertEqual(v["code_challenge_methods_supported"],["S256"])
                self.assertEqual(v["registration_endpoint"],ORIGIN+"/oauth/register")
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
        access=self.m2(tok);self.assertEqual(access["actor"],self.agent);self.assertEqual(access["on_behalf"],self.uid);self.assertEqual(access["grant_id"],self.grant)
        self.assertIsNone(self.m2(tok,"https://other.invalid/mcp")["actor"])
        self.assertIsNone(self.m2(self.cookies["__Host-board-session"])["actor"])
        r=self.form("/oauth/revoke",dict(client_id=self.client,token=tok,token_type_hint="access_token"),auth=False)
        self.assertEqual(r["status"],200);self.assertIsNone(self.m2(tok)["actor"])
    def test_browser_grant_revocation(self):
        self.assertEqual(self.request("/api/grants/create",method="POST",body=json.dumps(self.grant_input),origin=ORIGIN,ctype="application/json",auth=False,extra=f"X-Board-CSRF: {self.csrf}\r\n")["status"],401)
        self.assertEqual(self.request("/api/grants/create",method="POST",body=json.dumps(self.grant_input),origin="https://attacker.invalid",ctype="application/json",extra=f"X-Board-CSRF: {self.csrf}\r\n")["status"],403)
        self.assertEqual(self.request("/api/grants/create",method="POST",body=json.dumps(self.grant_input),origin=ORIGIN,ctype="application/json",extra="X-Board-CSRF: invalid\r\n")["status"],403)
        self.assertEqual(self.post_json("/api/grants/create",dict(self.grant_input,ownerUserId="other-user"))["status"],400)
        self.assertEqual(self.post_json("/api/grants/create",dict(self.grant_input,workspaceId="other-workspace"))["status"],404)
        q,verifier=self.query();code=self.code(self.authorize(q),q)["code"][0];tok=self.json_response(self.exchange(q,code,verifier))["access_token"]
        self.assertEqual(self.m2(tok)["actor"],self.agent)
        self.assertEqual(self.post_json("/api/grants/revoke",dict(workspaceId=self.ws,grantId=self.grant))["status"],204)
        self.assertIsNone(self.m2(tok)["actor"])
    def test_client_disable_revokes_live_token(self):
        q,verifier=self.query();code=self.code(self.authorize(q),q)["code"][0];tok=self.json_response(self.exchange(q,code,verifier))["access_token"]
        self.assertEqual(self.m2(tok)["actor"],self.agent)
        self.assertTrue(self.ok(self.call("mcp_disable",client=self.client))["changed"])
        self.assertFalse(self.ok(self.call("mcp_disable",client=self.client))["changed"])
        self.assertIsNone(self.m2(tok)["actor"])
        self.assertEqual(self.sql("SELECT count(*) FROM credentials WHERE kind='board-access' AND revoked_ms IS NOT NULL"),[(1,)])
        self.assertNotEqual(self.get("/oauth/authorize?"+urlencode(q))["status"],200)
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
