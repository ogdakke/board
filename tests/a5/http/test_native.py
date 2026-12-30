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
        admitted=self.json_response(self.post_json(path,{"principals":[{"kind":"app","app":self.client}],"can":{}}))["grant"]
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
    def test_watch_schedule_storage_repository_only(self):
        # Actual browser authority and existing message routes, no watch
        # producer, worker execution, subscription or scheduler firing.
        self.assertTrue(self.ok(self.admin("watch_schedule_init"))["changed"])
        path="/workspaces/"+self.ws+"/messages"
        first=self.json_response(self.post_json(path,{"channel":"general","text":"first fixture message"}))["message"]["id"]
        second=self.json_response(self.post_json(path,{"re":first,"text":"second fixture message"}))["message"]["id"]
        self.assertTrue(self.ok(self.admin("watch_schedule_queue",channel=first,path=second))["changed"])
        self.assertEqual(self.sql("SELECT sent,canceled_reason FROM scheduled_posts"),[(0,"canceled")])
        text,mentions,labels=self.sql("SELECT text,frozen_mentions_json,labels_json FROM scheduled_posts")[0]
        self.assertIn("@future-unresolved",text)
        ids=json.loads(mentions)
        self.assertEqual(len(ids),1)
        self.assertIn("@["+ids[0]+"]",text)
        self.assertEqual(json.loads(labels),[{"key":"state","value":"planned"}])
        self.assertEqual(self.sql("SELECT terminal_reason,event_view_json,lease_digest FROM watch_matches WHERE match_id='m1'"),[("acked",None,None)])
        self.assertEqual(self.sql("SELECT count(*) FROM watch_matches"),[(3,)])
        capture=self.ok(self.admin("schedule_capture",channel=second))["channel_id"]
        row=self.sql("SELECT root_id,sent,no_sync,text,frozen_mentions_json,labels_json FROM scheduled_posts WHERE schedule_id=?",(capture,))[0]
        self.assertEqual(row[:3],(first,0,True))
        ids=json.loads(row[4]);self.assertEqual(len(ids),1)
        self.assertIn("@["+ids[0]+"]",row[3]);self.assertIn("@future-unresolved",row[3])
        self.assertEqual(json.loads(row[5]),[{"key":"state","value":"planned"}])
    def test_schedule_capture_actual_oauth_binding_only(self):
        # Real DCR + consent + PKCE, then durable identity capture under exact
        # write scope. The private probe checks references; no scheduler fires.
        actor,q,v=self.enrollment()
        f=self.enrollment_form(q);f.update(channels="e0:2")
        code=self.code(self.form("/oauth/authorize",f,origin=ORIGIN),q)["code"][0]
        issued=self.json_response(self.exchange(q,code,v))
        def capture(token):return self.call("schedule_capture_mcp",workspace=self.ws,path="general",access="Bearer "+token)
        first=self.ok(capture(issued["access_token"]))["channel_id"]
        refreshed=self.json_response(self.form("/oauth/token",dict(grant_type="refresh_token",client_id=q["client_id"],refresh_token=issued["refresh_token"],resource=RESOURCE),auth=False))
        second=self.ok(capture(refreshed["access_token"]))["channel_id"]
        rows=self.sql("SELECT creator_actor_id,creator_credential_id,grant_id,client_id,captured_scopes_json,blind,sent FROM scheduled_posts ORDER BY created_ms,schedule_id")
        self.assertEqual(len(rows),2);self.assertNotEqual(rows[0][1],rows[1][1])
        gid=rows[0][2]
        for row in rows:
            self.assertEqual((row[0],row[2],row[3],bool(row[5]),row[6]),(actor,gid,q["client_id"],True,0))
            self.assertEqual(set(json.loads(row[4])),set(q["scope"].split()))
        self.assertTrue(self.ok(self.admin("schedule_binding_status",channel=first))["changed"])
        self.assertTrue(self.ok(self.admin("schedule_binding_status",channel=second))["changed"])
        # Age one original access credential in this disposable database.
        # Rotation and expiration alone must not revoke a scheduled draft.
        self.sql("UPDATE credentials SET expires_ms=0 WHERE credential_id=(SELECT creator_credential_id FROM scheduled_posts WHERE schedule_id=?)",(first,))
        self.assertTrue(self.ok(self.admin("schedule_binding_status",channel=first))["changed"])
        self.assertTrue(self.ok(self.admin("schedule_binding_status",channel=second))["changed"])
        # Explicit OAuth revocation affects the durable family even though its
        # board grant and named app still remain active.
        self.assertEqual(self.form("/oauth/revoke",dict(client_id=q["client_id"],token=refreshed["refresh_token"],token_type_hint="refresh_token"),auth=False)["status"],200)
        self.assertEqual(self.sql("SELECT revoked_ms FROM delegations WHERE grant_id=?",(gid,)),[(None,)])
        self.assertFalse(self.ok(self.admin("schedule_binding_status",channel=first))["changed"])
        self.assertFalse(self.ok(self.admin("schedule_binding_status",channel=second))["changed"])
        self.assertTrue(self.ok(self.admin("revoke_grant",grant=gid))["changed"])
        self.assertFalse(self.ok(self.admin("schedule_binding_status",channel=first))["changed"])
        self.assertFalse(self.ok(self.admin("schedule_binding_status",channel=second))["changed"])
        self.assertFalse(capture(refreshed["access_token"])["changed"])
        self.assertEqual(self.sql("SELECT count(*) FROM scheduled_messages"),[(0,)])
    def test_private_schedule_management_and_due_permission_only(self):
        path="/workspaces/"+self.ws+"/messages"
        root=self.json_response(self.post_json(path,{"channel":"general","text":"fixture root"}))["message"]["id"]
        reply=self.json_response(self.post_json(path,{"re":root,"text":"fixture reply"}))["message"]["id"]
        sid=self.ok(self.admin("schedule_capture",channel=reply,operation="due"))["channel_id"]
        self.assertEqual(self.ok(self.admin("schedule_policy_probe",channel=sid))["body"],"ready")
        def view(query=None):
            return json.loads(self.ok(self.admin("schedule_manage_list",schedule_query=query or {}))["body"])["schedules"]
        row=view(dict(re=reply,by="me",limit=1))[0]
        self.assertEqual((row["id"],row["re"],row["channel"],row["sent"],row["no_sync"]),(sid,root,"general",0,True))
        self.assertNotIn("creator_credential_id",row);self.assertNotIn("frozen_mentions_json",row)
        changed=json.loads(self.ok(self.admin("schedule_manage_update",channel=sid,path="1m"))["body"])
        self.assertFalse(changed["changed"]);self.assertEqual(changed["schedule"]["next_ms"],row["next_ms"])
        changed=json.loads(self.ok(self.admin("schedule_manage_update",channel=sid,path="2m"))["body"])
        self.assertTrue(changed["changed"]);self.assertEqual(changed["schedule"]["every_ms"],120000)
        self.assertEqual(self.ok(self.admin("schedule_policy_probe",channel=sid))["body"],"early")
        self.ok(self.admin("rename_channel",path="general",new_path="renamed"))
        self.assertEqual(view(dict(channel="general")),[])
        self.assertEqual(view(dict(channel="renamed"))[0]["id"],sid)
        self.assertTrue(json.loads(self.ok(self.admin("schedule_manage_cancel",channel=sid))["body"])["changed"])
        self.assertFalse(json.loads(self.ok(self.admin("schedule_manage_cancel",channel=sid))["body"])["changed"])
        self.assertEqual(self.admin("schedule_manage_update",channel=sid,path="3m")["error"],"SCHEDULE_ENDED")
        self.assertEqual(view(),[]);self.assertEqual(view(dict(include_all=True))[0]["state"],"canceled")
        self.assertEqual(self.sql("SELECT count(*) FROM scheduled_messages"),[(0,)])
    def test_private_delegated_schedule_blind_list_and_current_can(self):
        path="/workspaces/"+self.ws+"/messages"
        root=self.json_response(self.post_json(path,{"channel":"general","text":"private human root"}))["message"]["id"]
        own_human=self.ok(self.admin("schedule_capture",channel=root))["channel_id"]
        actor,q,v=self.enrollment();f=self.enrollment_form(q);f.update(channels="e0:2")
        code=self.code(self.form("/oauth/authorize",f,origin=ORIGIN),q)["code"][0]
        token=self.json_response(self.exchange(q,code,v))["access_token"]
        def m(action,**kw):return self.call(action,workspace=self.ws,access="Bearer "+token,**kw)
        sid=self.ok(m("schedule_capture_mcp",path="general",operation="due"))["channel_id"]
        self.assertEqual(self.ok(self.admin("schedule_policy_probe",channel=sid))["body"],"ready")
        rows=json.loads(self.ok(m("schedule_manage_list",schedule_query=dict(limit=1)))["body"])["schedules"]
        self.assertEqual([x["id"] for x in rows],[sid]);self.assertEqual(rows[0]["by"],actor)
        self.assertEqual(m("schedule_manage_update",channel=own_human,path="2m")["error"],"SCHEDULE_NOT_FOUND")
        self.assertEqual(m("schedule_manage_cancel",channel=own_human)["error"],"SCHEDULE_NOT_FOUND")
        self.assertEqual(m("schedule_manage_update",channel=sid,path="2m")["error"],"SCHEDULE_NOT_REPEATING")
        self.assertEqual(m("watch_manage_register",watch_specs=[dict(id="Lane",tail="general")])["error"],"WATCH_FORBIDDEN")
        # Disposable fixture injects a current board can denial; the original
        # token and grant remain valid, but due authorization may not post.
        self.sql("UPDATE board_grant_can SET permissions=0,written=0 WHERE workspace_id=? AND grant_id='default'",(self.ws,))
        self.assertEqual(self.ok(self.admin("schedule_policy_probe",channel=sid))["body"],"revoked")
        self.assertEqual(json.loads(self.ok(m("schedule_manage_list"))["body"])["schedules"],[])
        self.assertEqual(self.sql("SELECT count(*) FROM scheduled_messages"),[(0,)])
    def test_private_watcher_registration_queue_lease_ack_no_producer(self):
        specs=[dict(id="Lane",tail="general"),dict(id="Other",tail="general"),dict(id="Bad",tail="general")]
        self.assertEqual(self.admin("watch_manage_register",watch_specs=specs,wake_path="/callback")["error"],"NO_WAKE_BY_PATH")
        self.assertEqual(self.admin("watch_manage_register",watch_specs=specs,wake_url="https://example.invalid")["error"],"NO_WAKE_BY_URL")
        self.assertEqual(self.admin("watch_manage_register",watch_specs=specs,has_sync=True)["error"],"NO_SYNC")
        self.assertEqual(self.admin("watch_manage_register",watch_specs=specs,narrowed=True)["error"],"WATCH_FORBIDDEN")
        register=json.loads(self.ok(self.admin("watch_manage_register",watch_specs=specs))["body"])
        expected=hashlib.sha256(json.dumps(sorted((r["id"],r["tail"]) for r in specs),separators=(",",":")).encode()).hexdigest()[:32]
        self.assertEqual(register["hash"],expected)
        reread=json.loads(self.ok(self.admin("watch_manage_register",watch_specs=list(reversed(specs))))["body"])
        self.assertEqual(reread,register)
        self.assertEqual(json.loads(self.ok(self.admin("watch_manage_list"))["body"])["watchers"],[register])
        # Distinct actual DCR registrant; manage-everywhere can list it while
        # a narrowed/current-private-ACL caller must see only its own record.
        actor,q,v=self.enrollment();f=self.enrollment_form(q);f.update(channels="e0:1")
        code=self.code(self.form("/oauth/authorize",f,origin=ORIGIN),q)["code"][0]
        token=self.json_response(self.exchange(q,code,v))["access_token"]
        def m(action,**kw):return self.call(action,workspace=self.ws,access="Bearer "+token,**kw)
        remote=json.loads(self.ok(m("watch_manage_register",watch_specs=[dict(id="Remote",tail="general")]))["body"])
        self.assertEqual(remote["owner"],actor)
        self.assertEqual(json.loads(self.ok(m("watch_manage_list"))["body"])["watchers"],[remote])
        self.assertEqual({x["owner"] for x in json.loads(self.ok(self.admin("watch_manage_list"))["body"])["watchers"]},{register["owner"],actor})
        self.assertEqual(json.loads(self.ok(self.admin("watch_manage_list",narrowed=True))["body"])["watchers"],[register])
        path="/workspaces/"+self.ws+"/messages"
        first=self.json_response(self.post_json(path,{"channel":"general","text":"fixture first"}))["message"]["id"]
        second=self.json_response(self.post_json(path,{"re":first,"text":"fixture second"}))["message"]["id"]
        self.assertTrue(self.ok(self.admin("watch_manage_seed",channel=first,path=second))["changed"])
        self.ok(self.admin("rename_channel",path="general",new_path="renamed"))
        self.assertEqual(self.admin("watch_manage_pull",narrowed=True)["error"],"WATCH_FORBIDDEN")
        def pull(limit=1):return json.loads(self.ok(self.admin("watch_manage_pull",limit=limit))["body"])["matches"]
        offered=pull(1);self.assertEqual([x["id"] for x in offered],["match-first"])
        a=offered[0];self.assertEqual(a["event"]["message"]["channel"],"renamed");self.assertEqual(a["event"]["message"]["text"],"Synthetic queued fixture body")
        self.assertNotIn(a["lease"],str(self.sql("SELECT lease_digest FROM watch_matches")))
        other=pull(1)[0];self.assertEqual(other["id"],"match-other")
        self.assertEqual(self.admin("watch_manage_ack",channel=a["id"],proof=a["lease"],narrowed=True)["error"],"WATCH_FORBIDDEN")
        self.assertEqual(self.admin("watch_manage_ack",channel=a["id"],proof=secrets.token_urlsafe(32))["error"],"STALE_LEASE")
        sentinel="synthetic acknowledgment secret-like text must not be logged"
        self.assertTrue(self.ok(self.admin("watch_manage_ack",channel=a["id"],proof=a["lease"],ack_error=sentinel))["changed"])
        self.assertNotIn(sentinel,self.last_stderr)
        self.assertEqual(self.sql("SELECT attempts,lease_digest,retry_at_ms IS NOT NULL FROM watch_matches WHERE match_id='match-first'"),[(1,None,True)])
        self.sql("UPDATE watch_matches SET retry_at_ms=9007199254740000 WHERE match_id='match-first'")
        self.assertEqual(pull(),[])  # retrying lane blocks its younger item
        # Simulate the passage of time in disposable queue storage only; no
        # event delivery worker, clock loop, subscription, or restart runs.
        self.sql("UPDATE watch_matches SET retry_at_ms=0 WHERE match_id='match-first'")
        retry=pull()[0];self.assertEqual((retry["id"],retry["attempt"]),(a["id"],1));self.assertNotEqual(retry["lease"],a["lease"])
        self.assertEqual(self.admin("watch_manage_ack",channel=a["id"],proof=a["lease"])["error"],"STALE_LEASE")
        self.sql("UPDATE watch_matches SET lease_until_ms=0 WHERE match_id='match-first'")
        replaced=pull()[0];self.assertEqual((replaced["id"],replaced["attempt"]),(a["id"],2))
        self.assertEqual(self.admin("watch_manage_ack",channel=a["id"],proof=retry["lease"])["error"],"STALE_LEASE")
        self.assertTrue(self.ok(self.admin("watch_manage_ack",channel=a["id"],proof=replaced["lease"]))["changed"])
        self.assertEqual(self.admin("watch_manage_ack",channel=a["id"],proof=replaced["lease"])["error"],"NO_MATCH")
        # Lose current private-channel read after a match was queued. The
        # next item is scrubbed, not returned; another already-held lease can
        # still be explicitly acknowledged by this exact registrant.
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(self.ws,self.channel))
        self.assertEqual(json.loads(self.ok(self.admin("watch_manage_list"))["body"])["watchers"],[register])
        self.assertEqual(pull(),[])
        self.assertTrue(self.ok(self.admin("watch_manage_ack",channel=other["id"],proof=other["lease"],skip=True))["changed"])
        self.assertEqual(pull(),[])
        self.assertEqual(self.sql("SELECT match_id,terminal_reason,event_view_json FROM watch_matches WHERE match_id IN ('match-bad','match-second') ORDER BY match_id"),[("match-bad","skipped",None),("match-second","skipped",None)])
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
