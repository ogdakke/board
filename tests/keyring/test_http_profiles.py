#!/usr/bin/env python3
"""Actual native workspace HTTP profile identity: browser cookie and PAT bearer
headers, RFC 8941 avatar parsing, inheritance, invalid headers, and mixed-auth
rejection. Disposable SQLite fixture only."""
import datetime,importlib.util,json,os,sys,unittest
from pathlib import Path
from urllib.parse import parse_qs,quote,urlencode,urlsplit

argv=sys.argv.copy()
root=Path(__file__).resolve().parents[2]
os.environ.setdefault("A5_HELPER",str(root/"src/auth/mcp/helper.py"))
_spec=importlib.util.spec_from_file_location("a5_http_fixture",root/"tests/a5/http/test_native.py")
a5=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(a5)
ORIGIN=a5.ORIGIN;CURSOR=a5.CURSOR

class ProfileHttp(a5.HttpOAuth):
    def browser_post(self,path,body,extra=""):
        headers=extra+f"X-Board-CSRF: {self.csrf}\r\n"
        return self.request(path,method="POST",body=json.dumps(body),origin=ORIGIN,ctype="application/json",extra=headers)
    def browser_get(self,path,extra=""):
        return self.request(path,method="GET",origin=ORIGIN,extra=extra)
    def raw_http(self,method,target,headers="",body=""):
        return self.call("http",method=method,target=target,headers=headers,body=body)
    def add_member(self,email,code="member"):
        before=[row[0] for row in self.sql("SELECT user_id FROM users")]
        invite=self.ok(self.admin("invite",role="member",email=email))["token"]
        saved=(self.cookies.copy(),self.csrf)
        self.cookies={};self.csrf=self.json_response(self.get("/api/session",origin=ORIGIN))["csrf"]
        login=self.json_response(self.post_json("/auth/google/start",dict(enrollment="invite",workspaceId=self.ws,token=invite)))
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        cb=self.get("/auth/google/callback?"+urlencode(dict(state=state,code=code)))
        self.assertEqual(cb["status"],303)
        me=self.json_response(self.get("/api/session",origin=ORIGIN));self.assertEqual(me["state"],"signedIn")
        session=(self.cookies.copy(),me["csrf"])
        uid=next(row[0] for row in self.sql("SELECT user_id FROM users") if row[0] not in before)
        actor=self.sql("SELECT actor_id FROM actors WHERE user_id=?",(uid,))[0][0]
        self.cookies,self.csrf=saved
        return uid,actor,session
    def bearer(self,token,method,target,body=None,extra=""):
        headers=f"Authorization: Bearer {token}\r\n"
        payload=""
        if body is not None:
            headers+="Content-Type: application/json\r\n"
            payload=json.dumps(body)
        return self.raw_http(method,target,headers+extra,payload)
    def profile_rows(self):
        return self.sql("SELECT actor_id,principal_id FROM workspace_profiles WHERE workspace_id=? ORDER BY actor_id",(self.ws,))
    def actor(self,actor):
        rows=self.sql("SELECT handle,display_name,avatar,kind,active FROM actors WHERE actor_id=?",(actor,))
        return rows[0] if rows else None

    def test_browser_header_avatar_inheritance_and_errors(self):
        root_actor,root_handle=self.sql("SELECT actor_id,handle FROM actors WHERE user_id=?",(self.uid,))[0]
        base="/workspaces/"+self.ws
        av="https://example.com/reviewer.png"
        hdr=f'x-board-profile: Reviewer;avatar="{av}"\r\n'
        # A read names the profile but does not introduce an actor row.
        self.assertEqual(self.browser_get(base+"/channels",hdr)["status"],200)
        self.assertEqual(self.profile_rows(),[])
        # First browser write introduces the actor and attributes message views.
        r=self.browser_post(base+"/messages",{"channel":"general","text":"reviewer post"},hdr)
        self.assertIn(r["status"],(200,201),r["body"][:200])
        message=self.json_response(r,r["status"])["message"]
        alpha=root_actor+"+reviewer"
        self.assertEqual(message["by"]["actor"],alpha)
        self.assertEqual(message["by"]["profile"],"reviewer")
        self.assertEqual(message["author"]["id"],alpha)
        self.assertEqual(message["author"]["kind"],"agent")
        self.assertEqual(message["author"]["handle"],root_handle+"/reviewer")
        self.assertEqual(message["author"]["name"],"Reviewer")
        self.assertEqual(message["author"]["avatar"],av)
        self.assertEqual(self.profile_rows(),[(alpha,root_actor)])
        self.assertEqual(self.actor(alpha),(root_handle+"/reviewer","Reviewer",av,"agent",True))
        # Reading back the stored message keeps the same profile projection.
        got=self.json_response(self.browser_get(base+"/messages/"+message["id"]),200)["message"]
        self.assertEqual(got["by"],message["by"])
        self.assertEqual(got["author"]["avatar"],av)
        # Nested profile inherits nearest ancestor avatar and meets parent row.
        child=root_actor+"+reviewer/session-1"
        r=self.browser_post(base+"/messages",{"channel":"general","text":"child post"},'x-board-profile: Reviewer/session-1\r\n')
        self.assertIn(r["status"],(200,201),r["body"][:200])
        cm=self.json_response(r,r["status"])["message"]
        self.assertEqual(cm["author"]["id"],child)
        self.assertEqual(cm["author"]["handle"],root_handle+"/reviewer/session-1")
        self.assertEqual(cm["author"]["name"],"Reviewer")
        self.assertEqual(cm["author"]["avatar"],av)
        self.assertEqual(self.actor(child),(root_handle+"/reviewer/session-1","Reviewer",av,"agent",True))
        self.assertEqual(self.actor(alpha),(root_handle+"/reviewer","Reviewer",av,"agent",True))
        self.assertEqual(sorted(x[0] for x in self.profile_rows()),sorted([alpha,child]))
        # Case-insensitive spelling is the same actor; no duplicate row.
        r=self.browser_post(base+"/messages",{"channel":"general","text":"upper spelling"},'x-board-profile: REVIEWER\r\n')
        self.assertIn(r["status"],(200,201),r["body"][:200])
        up=self.json_response(r,r["status"])["message"]
        self.assertEqual(up["by"]["actor"],alpha)
        self.assertEqual(up["by"]["profile"],"reviewer")
        self.assertEqual(self.sql("SELECT count(*) FROM actors WHERE actor_id LIKE ?",(root_actor+"+%",)),[(2,)])
        # Localhost HTTP avatars are allowed by the shared header parser.
        r=self.browser_get(base+"/channels",'x-board-profile: Reviewer;avatar="http://localhost:3000/a.png"\r\n')
        self.assertEqual(r["status"],200,r["body"][:120])
        # Invalid profile/scope headers fail before dispatch with stable codes.
        for bad in ['bad name','Reviewer;avatar="http://evil.example/a.png"','Reviewer;avatar=yes','Reviewer extra','1bad','Reviewer/','_bad']:
            r=self.browser_get(base+"/channels",f"x-board-profile: {bad}\r\n")
            self.assertEqual(r["status"],400,(bad,r["status"],r["body"][:120]))
            self.assertEqual(json.loads(r["body"])["error"]["code"],"invalid_profile",bad)
        # Duplicate x-board-profile is refused, not first/last wins.
        cookie="Cookie: "+"; ".join(k+"="+v for k,v in self.cookies.items())+"\r\n"
        dup=self.raw_http("GET",base+"/channels",cookie+"x-board-profile: one\r\nx-board-profile: two\r\n")
        self.assertEqual(dup["status"],400,dup["body"][:120])
        r=self.browser_get(base+"/channels","x-board-scope: * = read\r\n")
        self.assertEqual(r["status"],400);self.assertEqual(json.loads(r["body"])["error"]["code"],"invalid_scope")
        r=self.browser_get(base+"/channels","x-board-can: not a can\r\n")
        self.assertEqual(r["status"],400);self.assertEqual(json.loads(r["body"])["error"]["code"],"invalid_scope")

    def test_missing_workspace_manage_scope_refuses_before_grant_lookup(self):
        base="/workspaces/"+self.ws
        def issue(name,access):
            made=self.json_response(self.post_json("/api/tokens/issue",{"workspaceId":self.ws,"name":name,"access":access,"days":1}),201)
            return made["token"]
        read_token=issue("grant-scope-read","read")
        full_token=issue("grant-scope-full","full")
        def token_grant(token,method,path,body=None):
            raw=json.dumps(body) if body is not None else ""
            r=self.call("http_token_grant",access=token,method=method,target=path,
                        headers="Content-Type: application/json\r\n",body=raw)
            return r["status"],json.loads(r["body"]) if r["body"] else None
        existing={"kind":"app","app":self.client}
        missing={"kind":"app","app":"uninstalled"}
        def create(principal):
            return {"principals":[principal],"can":{"general":["read"]}}
        before=self.sql("SELECT grant_id,updated_ms FROM board_grants ORDER BY grant_id",( ))
        existing_grant=self.sql("SELECT grant_id FROM board_grants WHERE workspace_id=? ORDER BY grant_id LIMIT 1",(self.ws,))[0][0]
        denied=[{"error":{"code":"forbidden","message":"forbidden"}}]
        for label,path,body in [
            ("create existing principal",base+"/grants",create(existing)),
            ("create missing principal",base+"/grants",create(missing)),
            ("update existing grant",base+"/grants/"+existing_grant+"/update",{"can":{"general":["read"]}}),
            ("update missing grant",base+"/grants/missing/update",{"can":{"general":["read"]}}),
            ("revoke existing grant",base+"/grants/"+existing_grant+"/revoke",{}),
            ("revoke missing grant",base+"/grants/missing/revoke",{}),
            ("batch existing principal",base+"/grants/batch",{"grants":[create(existing)]}),
            ("batch missing principal",base+"/grants/batch",{"grants":[create(missing)]}),
        ]:
            status,answer=token_grant(read_token,"POST",path,body)
            self.assertEqual(status,403,(label,status,answer))
            self.assertEqual(answer,denied[0],(label,status,answer))
        self.assertEqual(self.sql("SELECT grant_id,updated_ms FROM board_grants ORDER BY grant_id",()),before)
        # The same fixture path with a full token (workspace:manage) succeeds,
        # so the refusal is the missing credential scope, not token transport.
        status,answer=token_grant(full_token,"POST",base+"/grants",create(existing))
        self.assertEqual(status,200,(status,answer))
        self.assertEqual(answer["grant"]["can"],{"general":["read"]})

    def test_profile_via_me_and_actors_list(self):
        base="/workspaces/"+self.ws
        root=self.json_response(self.browser_get(base+"/me"),200)
        self.assertEqual(root["profile"],None)
        self.assertNotIn("via",root)
        root_actor=root["actor"]
        expected_via={"name":root["name"],"environment":None}
        def post_profile(path,text,profile):
            hdr=f'x-board-profile: {profile}\r\n'
            r=self.browser_post(base+"/messages",{"channel":path,"text":text},hdr)
            self.assertEqual(r["status"],201,(profile,r["body"][:200]))
            return self.json_response(r,201)["message"]
        hdr_direct='x-board-profile: Reviewer;avatar="https://example.com/reviewer.png"\r\n'
        r=self.browser_post(base+"/messages",{"channel":"general","text":"direct via"},hdr_direct)
        self.assertEqual(r["status"],201,r["body"][:200])
        direct_post=self.json_response(r,201)["message"]
        direct=self.json_response(self.browser_get(base+"/me",hdr_direct),200)
        self.assertEqual(direct["profile"],"reviewer")
        self.assertEqual(direct["via"],expected_via)
        self.assertEqual(set(direct["via"]),{"name","environment"})
        self.assertEqual(direct_post["author"]["via"],expected_via)
        hdr_nested='x-board-profile: Reviewer/session-1\r\n'
        r=self.browser_post(base+"/messages",{"channel":"general","text":"nested via"},hdr_nested)
        self.assertEqual(r["status"],201,r["body"][:200])
        nested_post=self.json_response(r,201)["message"]
        nested=self.json_response(self.browser_get(base+"/me",hdr_nested),200)
        self.assertEqual(nested["profile"],"reviewer/session-1")
        self.assertEqual(nested["via"],expected_via)
        self.assertEqual(nested_post["author"]["via"],expected_via)
        self.assertEqual(direct_post["author"]["via"],nested_post["author"]["via"])
        rows=self.json_response(self.browser_get(base+"/actors"),200)["actors"]
        by_id={a["id"]:a for a in rows}
        self.assertIn(root_actor,by_id)
        self.assertNotIn("via",by_id[root_actor])
        self.assertEqual(by_id[direct["actor"]]["via"],expected_via)
        # A nested profile is listed only by a prefix past its parent.
        self.assertNotIn(nested["actor"],by_id)
        nested_prefix=nested["handle"].lower().rsplit("/",1)[0]+"/"
        nrows=self.json_response(self.browser_get(base+"/actors?prefix="+quote(nested_prefix,safe="")),200)["actors"]
        nby={a["id"]:a for a in nrows}
        self.assertEqual(nby[nested["actor"]]["via"],expected_via)
        self.assertEqual(nby[nested["actor"]]["via"],by_id[direct["actor"]]["via"])
        # Narrowing keeps its visibility boundary: actors seen only outside the
        # reachable channel are absent, and profile via adds no hidden row.
        r=self.browser_post(base+"/channels",{"path":"other"})
        self.assertIn(r["status"],(200,201),r["body"][:200])
        hidden_post=post_profile("other","hidden profile post","ZzzHidden/Child")
        self.assertEqual(hidden_post["author"]["via"],expected_via)
        narrow="x-board-can: general=read\r\n"
        narrowed=self.json_response(self.browser_get(base+"/actors",narrow),200)["actors"]
        ids={a["id"] for a in narrowed}
        self.assertIn(root_actor,ids)
        self.assertIn(direct["actor"],ids)
        self.assertNotIn(hidden_post["by"]["actor"],ids)
        self.assertNotIn(hidden_post["author"]["id"],ids)
        self.assertNotIn("ZzzHidden",str(narrowed))
        self.assertEqual(next(a for a in narrowed if a["id"]==direct["actor"])["via"],expected_via)
        r=self.browser_get(base+"/actors?channel=other",narrow)
        self.assertEqual(r["status"],404,r["body"][:200])
        self.assertEqual(self.json_response(r,404)["error"]["code"],"channel_not_found")
        r=self.browser_get(base+"/actors?channel=general","x-board-can: not a can\r\n")
        self.assertEqual(r["status"],400,r["body"][:200])
        self.assertEqual(self.json_response(r,400)["error"]["code"],"invalid_scope")
        # Board's via.name is the root principal's readable handle when it
        # has one; the local display-name fallback above does not replace it.
        self.assertNotEqual(root["name"],"julian")
        self.sql("UPDATE actors SET handle='julian' WHERE actor_id=?",(root_actor,))
        readable_hdr='x-board-profile: Readable\r\n'
        r=self.browser_post(base+"/messages",{"channel":"general","text":"readable root handle"},readable_hdr)
        self.assertEqual(r["status"],201,r["body"][:200])
        readable_post=self.json_response(r,201)["message"]
        readable_me=self.json_response(self.browser_get(base+"/me",readable_hdr),200)
        expected_readable_via={"name":"julian","environment":None}
        self.assertEqual(readable_me["via"],expected_readable_via)
        self.assertEqual(readable_post["author"]["via"],expected_readable_via)
        rrows=self.json_response(self.browser_get(base+"/actors"),200)["actors"]
        rrow=next(a for a in rrows if a["id"]==readable_me["actor"])
        self.assertEqual(rrow["via"],expected_readable_via)

    def test_actors_channel_mode_directory(self):
        base="/workspaces/"+self.ws
        root=self.json_response(self.browser_get(base+"/me"),200)
        root_actor=root["actor"]
        self.assertNotEqual(root["handle"],root["name"])
        # Channel mode keeps the human directory: display-name prefix matches
        # even when the handle is opaque, and rows have no profile via.
        prefix=root["name"][:max(1,min(4,len(root["name"])))]
        rows=self.json_response(self.browser_get(base+"/actors?channel=general&prefix="+quote(prefix,safe="")),200)["actors"]
        person=next(a for a in rows if a["id"]==root_actor)
        self.assertEqual(set(person),{"id","name","handle","kind","avatar","verified"})
        self.assertNotIn("via",person)
        # Profiles and agents are outside the channel mention directory.
        r=self.browser_post(base+"/messages",{"channel":"general","text":"picker seed"},'x-board-profile: Picker\r\n')
        self.assertEqual(r["status"],201,r["body"][:200])
        posted=self.json_response(r,201)["message"]
        p_actor=posted["author"]["id"];p_handle=posted["author"]["handle"]
        self.assertEqual(self.json_response(self.browser_get(base+"/actors?channel=general&id="+quote(p_actor,safe="")),200)["actors"],[])
        rows=self.json_response(self.browser_get(base+"/actors?channel=general&prefix="+quote(p_handle.lower(),safe="")),200)["actors"]
        self.assertNotIn(p_actor,{a["id"] for a in rows})
        for suffix,status,code in [
            ("&handle="+quote(p_handle,safe=""),501,"unsupported_feature"),
            ("&bare=picker",501,"unsupported_feature"),
            ("&id="+quote(root_actor,safe="")+"&prefix=x",400,"invalid_request"),
        ]:
            rr=self.browser_get(base+"/actors?channel=general"+suffix)
            self.assertEqual(rr["status"],status,rr["body"][:200])
            self.assertEqual(self.json_response(rr,status)["error"]["code"],code)
        # Many agents/profiles sorted before a person do not consume the
        # limit-20 mention page; non-humans are filtered before the limit.
        for i in range(25):
            aid="mention-probe-%02d"%i
            self.sql("INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES(?,?,?,?,?,?,?)",(aid,"agent",None,"!p%02d"%i,"Probe %02d"%i,None,True))
            self.sql("INSERT INTO workspace_profiles(workspace_id,actor_id,principal_id) VALUES(?,?,?)",(self.ws,aid,root_actor))
        rows=self.json_response(self.browser_get(base+"/actors?channel=general&limit=20"),200)["actors"]
        self.assertIn(root_actor,{a["id"] for a in rows})
        self.assertTrue(all(a["kind"]=="person" for a in rows))
        self.assertNotIn("via",self.browser_get(base+"/actors?channel=general&limit=20")["body"])

    def test_actors_workspace_private_visibility_and_cursors(self):
        base="/workspaces/"+self.ws
        root=self.json_response(self.browser_get(base+"/me"),200)
        priv_id=self.ok(self.admin("create_channel",path="private"))["channel_id"]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(self.ws,priv_id))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(self.ws,priv_id,root["actor"]))
        _,actor_a,session_a=self.add_member("member@example.invalid","member")
        _,actor_b,session_b=self.add_member("intruder@example.invalid","intruder")
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(self.ws,priv_id,actor_a))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(self.ws,priv_id,actor_b))
        # B writes a profile in the private channel; A also writes an own
        # profile there, then loses access to the channel.
        self.cookies,self.csrf=session_b
        r=self.browser_post(base+"/messages",{"channel":"private","text":"private profile trace"},'x-board-profile: Secret\r\n')
        self.assertEqual(r["status"],201,r["body"][:200])
        secret_post=self.json_response(r,201)["message"]
        secret_id=secret_post["author"]["id"];secret_handle=secret_post["author"]["handle"]
        secret_bare=secret_handle.split("/")[-1]
        self.cookies,self.csrf=session_a
        r=self.browser_post(base+"/messages",{"channel":"private","text":"own private trace"},'x-board-profile: Mine\r\n')
        self.assertEqual(r["status"],201,r["body"][:200])
        own_post=self.json_response(r,201)["message"]
        own_id=own_post["author"]["id"];own_handle=own_post["author"]["handle"]
        self.sql("DELETE FROM channel_access WHERE workspace_id=? AND channel_id=? AND actor_id=?",(self.ws,priv_id,actor_a))
        def listed(query,header=""):
            rr=self.browser_get(base+"/actors"+query,header)
            self.assertEqual(rr["status"],200,rr["body"][:200])
            return self.json_response(rr,200)["actors"],rr["body"]
        def forms(actor,handle):
            return [
                "?prefix="+quote(handle.lower(),safe=""),
                "?id="+quote(actor,safe=""),
                "?handle="+quote(handle,safe=""),
                "?bare="+quote(handle.split("/")[-1],safe=""),
            ]
        # A cannot read the private channel: B's profile is absent from every
        # lookup form. A's own profile still appears.
        self.cookies,self.csrf=session_a
        for q in forms(secret_id,secret_handle):
            rows,raw=listed(q)
            self.assertNotIn(secret_id,{a["id"] for a in rows},q)
            self.assertNotIn(secret_id,raw)
        rows,_=listed("?id="+quote(own_id,safe=""))
        self.assertEqual([a["id"] for a in rows],[own_id])
        self.assertEqual(rows[0]["via"],{"name":self.json_response(self.browser_get(base+"/me"),200)["name"],"environment":None})
        # B is a private-channel member: it sees the profile in all four
        # forms, and with x-board-can read on the private channel only.
        self.cookies,self.csrf=session_b
        for q in forms(secret_id,secret_handle):
            rows,_=listed(q)
            self.assertIn(secret_id,{a["id"] for a in rows},q)
        rows,_=listed("?id="+quote(secret_id,safe=""),"x-board-can: private=read\r\n")
        self.assertEqual([a["id"] for a in rows],[secret_id])
        rows,_=listed("?id="+quote(secret_id,safe=""),"x-board-can: general=read\r\n")
        self.assertEqual(rows,[])
        # Channel mode preserves private ACL: B lists only channel members
        # (no A), and A without access gets the hidden-channel refusal.
        rows,_=listed("?channel=private")
        ids={a["id"] for a in rows}
        self.assertIn(actor_b,ids);self.assertIn(root["actor"],ids);self.assertNotIn(actor_a,ids)
        rr=self.browser_get(base+"/actors?channel=private")
        self.assertEqual(rr["status"],200)
        global_next=self.json_response(self.browser_get(base+"/actors?limit=1"),200)["next"]
        channel_next=self.json_response(self.browser_get(base+"/actors?channel=general&limit=1"),200)["next"]
        self.assertTrue(global_next);self.assertTrue(channel_next)
        rr=self.browser_get(base+"/actors?channel=general&limit=1&after="+quote(global_next,safe=""))
        self.assertEqual(rr["status"],400,rr["body"][:200]);self.assertEqual(self.json_response(rr,400)["error"]["code"],"invalid_cursor")
        rr=self.browser_get(base+"/actors?limit=1&after="+quote(channel_next,safe=""))
        self.assertEqual(rr["status"],400,rr["body"][:200]);self.assertEqual(self.json_response(rr,400)["error"]["code"],"invalid_cursor")
        self.cookies,self.csrf=session_a
        rr=self.browser_get(base+"/actors?channel=private")
        self.assertEqual(rr["status"],404,rr["body"][:200]);self.assertEqual(self.json_response(rr,404)["error"]["code"],"channel_not_found")

    def test_pat_bearer_refused_without_profile_or_mixed_auth(self):
        root_actor,root_handle=self.sql("SELECT actor_id,handle FROM actors WHERE user_id=?",(self.uid,))[0]
        base="/workspaces/"+self.ws
        made=self.json_response(self.post_json("/api/tokens/issue",{"workspaceId":self.ws,"name":"profile-pat","access":"full","days":1}),201)
        token=made["token"]
        self.assertTrue(token.startswith("pbt_"))
        # The workspace cookie routes refuse any bearer credential, even a
        # valid full-scope PAT, before profile or caller handling.
        av="https://example.com/pat.png"
        for method,path,body in [
            ("GET",base+"/channels",None),
            ("POST",base+"/messages",{"channel":"general","text":"pat post"}),
        ]:
            for extra in ["", f'x-board-profile: Pat;avatar="{av}"\r\n']:
                r=self.bearer(token,method,path,body,extra)
                self.assertEqual(r["status"],403,r["body"][:120])
                self.assertEqual(json.loads(r["body"])["error"]["code"],"forbidden")
        self.assertEqual(self.profile_rows(),[])
        self.assertIsNone(self.actor(root_actor+"+pat"))
        # Invalid bearer tokens and headers do not bypass the refusal either.
        self.assertEqual(self.bearer("pbt_"+"A"*43,"GET",base+"/channels")["status"],403)
        r=self.bearer(token,"GET",base+"/channels",extra="x-board-profile: not a name\r\n")
        self.assertEqual(r["status"],403);self.assertEqual(json.loads(r["body"])["error"]["code"],"forbidden")
        r=self.bearer(token,"GET",base+"/channels",extra="x-board-scope: whatever\r\n")
        self.assertEqual(r["status"],403);self.assertEqual(json.loads(r["body"])["error"]["code"],"forbidden")
        # Bearer beside a browser cookie is rejected before any authority use.
        cookie="Cookie: "+"; ".join(k+"="+v for k,v in self.cookies.items())+"\r\n"
        r=self.raw_http("GET",base+"/channels",f"Authorization: Bearer {token}\r\n"+cookie)
        self.assertEqual(r["status"],403)
        # Cookie-only requests remain unchanged.
        self.assertEqual(self.browser_get(base+"/channels")["status"],200)

    def test_narrowed_profile_events_never_show_other_channels(self):
        base="/workspaces/"+self.ws
        r=self.post_json(base+"/channels",{"path":"hidden"})
        self.json_response(r,r["status"]) if r["status"] in (200,201) else self.fail(r["body"][:200])
        self.assertEqual(r["status"],201)
        # A second member follows both channels as a profile identity.
        invite=self.ok(self.admin("invite",role="member",email="member@example.invalid"))["token"]
        owner=(self.cookies.copy(),self.csrf)
        self.cookies={};self.csrf=self.json_response(self.get("/api/session",origin=ORIGIN))["csrf"]
        login=self.json_response(self.post_json("/auth/google/start",dict(enrollment="invite",workspaceId=self.ws,token=invite)))
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        self.assertEqual(self.get("/auth/google/callback?"+urlencode(dict(state=state,code="member")))["status"],303)
        me=self.json_response(self.get("/api/session",origin=ORIGIN));self.csrf=me["csrf"]
        member=(self.cookies.copy(),self.csrf)
        profile_hdr="x-board-profile: Watcher\r\n"
        for path in ("general","hidden"):
            r=self.browser_post(base+"/me/inbox/follow",{"channel":path},profile_hdr)
            self.assertIn(r["status"],(200,201),r["body"][:200])
        start=self.json_response(self.browser_get(base+"/me/inbox/events",profile_hdr),200)["cursor"]
        # A cursor sealed for the profile inbox is refused without the profile header.
        r=self.browser_get(base+"/me/inbox/events?after="+quote(start))
        self.assertEqual(r["status"],400,r["body"][:200])
        self.assertEqual(json.loads(r["body"])["error"]["code"],"invalid_cursor")
        # Owner writes in both channels.
        self.cookies,self.csrf=owner
        r=self.browser_post(base+"/messages",{"channel":"general","text":"general event"})
        self.assertEqual(r["status"],201,r["body"][:200])
        general_msg=self.json_response(r,201)["message"]["id"]
        r=self.browser_post(base+"/messages",{"channel":"hidden","text":"hidden event"})
        self.assertEqual(r["status"],201,r["body"][:200])
        hidden_msg=self.json_response(r,201)["message"]["id"]
        narrow="x-board-profile: Watcher\r\nx-board-can: general=read\r\n"
        # /events: the profile read with narrowing sees general, never hidden.
        r=self.browser_get(base+"/events?last=100",narrow)
        self.assertEqual(r["status"],200,r["body"][:200])
        events=self.json_response(r,200)["events"]
        channels=[e["message"]["channel"] for e in events]
        self.assertIn("general",channels)
        self.assertNotIn("hidden",channels)
        # /me/inbox/events: the profile has items in both channels unfiltered...
        self.cookies,self.csrf=member
        def inbox_channels():
            r=self.browser_get(base+"/me/inbox/events?after="+quote(start),profile_hdr)
            self.assertEqual(r["status"],200,r["body"][:200])
            out=set()
            for e in self.json_response(r,200)["events"]:
                if e.get("item"):
                    out.add(e["item"]["first"]["channel"])
                    out.add(e["item"]["last"]["channel"])
            return r,out
        r,all_channels=inbox_channels()
        self.assertEqual(all_channels,{"general","hidden"})
        # ...but with the header profile and x-board-can narrowing, never hidden.
        r=self.browser_get(base+"/me/inbox/events?after="+quote(start),narrow)
        self.assertEqual(r["status"],200,r["body"][:200])
        narrowed=self.json_response(r,200)["events"]
        channels=set()
        for e in narrowed:
            if e.get("item"):
                channels.add(e["item"]["first"]["channel"])
                channels.add(e["item"]["last"]["channel"])
        self.assertEqual(channels,{"general"})
        self.assertNotIn("hidden event",r["body"])
        # The full profile inbox has both items; narrowed to general=read it shows only general
        # and its unread count is access-filtered as Board's itemsOf/unread rule requires.
        r=self.browser_get(base+"/me/inbox",profile_hdr)
        self.assertEqual(r["status"],200,r["body"][:200])
        all_inbox=self.json_response(r,200)
        self.assertEqual({i["thread"] for i in all_inbox["items"]},{general_msg,hidden_msg})
        self.assertEqual(all_inbox["unread"],2)
        def narrow_inbox(query=""):
            rr=self.browser_get(base+"/me/inbox"+query,narrow)
            self.assertEqual(rr["status"],200,rr["body"][:200])
            return self.json_response(rr,200)
        page=narrow_inbox()
        self.assertEqual({i["thread"] for i in page["items"]},{general_msg})
        self.assertEqual(page["unread"],1)
        # Read, snooze and remove hide a hidden item exactly as a missing one: 404 message_not_found.
        future=(datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        missing="missing-item-id"
        for suffix,payload in [
            ("/read",{"id":hidden_msg}),
            ("/snooze",{"id":hidden_msg,"until":future}),
            ("/remove",{"id":hidden_msg}),
        ]:
            hidden_r=self.browser_post(base+"/me/inbox"+suffix,payload,narrow)
            missing_r=self.browser_post(base+"/me/inbox"+suffix,dict(payload,id=missing),narrow)
            self.assertEqual(hidden_r["status"],404,hidden_r["body"][:200])
            self.assertEqual(missing_r["status"],404,missing_r["body"][:200])
            self.assertEqual(json.loads(hidden_r["body"]),json.loads(missing_r["body"]))
        # Those refused writes left the hidden item present and unread in the profile's full inbox.
        r=self.browser_get(base+"/me/inbox",profile_hdr)
        self.assertEqual(r["status"],200,r["body"][:200])
        hidden_rows=[i for i in self.json_response(r,200)["items"] if i["thread"]==hidden_msg]
        self.assertEqual(len(hidden_rows),1)
        self.assertEqual((hidden_rows[0]["unread"],hidden_rows[0]["snoozed"]),(1,None))
        # On the readable general item, read/unread, snooze and remove follow Board's rules.
        r=self.browser_post(base+"/me/inbox/read",{"id":general_msg},narrow)
        item=self.json_response(r,200)["item"]
        self.assertEqual((item["thread"],item["unread"],item["unreadFrom"]),(general_msg,0,None))
        page=narrow_inbox()
        self.assertEqual({i["thread"] for i in page["items"]},{general_msg})
        self.assertEqual(page["unread"],0)
        r=self.browser_post(base+"/me/inbox/read",{"id":general_msg,"unread":True},narrow)
        item=self.json_response(r,200)["item"]
        self.assertEqual((item["unread"],item["unreadFrom"]),(1,general_msg))
        self.assertEqual(narrow_inbox()["unread"],1)
        r=self.browser_post(base+"/me/inbox/snooze",{"id":general_msg,"until":future},narrow)
        item=self.json_response(r,200)["item"]
        self.assertEqual((item["thread"],item["snoozed"] is not None,item["unread"]),(general_msg,True,1))
        page=narrow_inbox()
        self.assertEqual(page["items"],[])
        self.assertEqual(page["unread"],0)
        page=narrow_inbox("?snoozed=true")
        self.assertEqual({i["thread"] for i in page["items"]},{general_msg})
        self.assertEqual(page["unread"],0)
        r=self.browser_post(base+"/me/inbox/snooze",{"id":general_msg,"until":None},narrow)
        item=self.json_response(r,200)["item"]
        self.assertEqual((item["thread"],item["snoozed"],item["unread"]),(general_msg,None,1))
        page=narrow_inbox()
        self.assertEqual({i["thread"] for i in page["items"]},{general_msg})
        self.assertEqual(page["unread"],1)
        r=self.browser_post(base+"/me/inbox/remove",{"id":general_msg},narrow)
        self.assertEqual(self.json_response(r,200),{"removed":True})
        page=narrow_inbox()
        self.assertEqual(page["items"],[])
        self.assertEqual(page["unread"],0)

    def test_narrowed_task_list_filters_rows_and_hidden_channel(self):
        base="/workspaces/"+self.ws
        r=self.post_json(base+"/channels",{"path":"hidden"})
        self.assertEqual(r["status"],201,r["body"][:200])
        def create_task(channel,text):
            rr=self.post_json(base+"/tasks",{"channel":channel,"text":text})
            self.assertEqual(rr["status"],200,rr["body"][:200])
            return self.json_response(rr,200)["task"]["id"]
        general_task=create_task("general","general task")
        hidden_task=create_task("hidden","hidden task")
        # Without narrowing both tasks are visible.
        r=self.browser_get(base+"/tasks")
        self.assertEqual(r["status"],200,r["body"][:200])
        self.assertEqual({t["message"]["id"] for t in self.json_response(r,200)["tasks"]},{general_task,hidden_task})
        narrow="x-board-can: general=read\r\n"
        # Narrowed read on general lists exactly its task, never the hidden channel's.
        r=self.browser_get(base+"/tasks",narrow)
        self.assertEqual(r["status"],200,r["body"][:200])
        self.assertEqual({t["message"]["id"] for t in self.json_response(r,200)["tasks"]},{general_task})
        # Naming the hidden channel is the same 404 as a channel that does not exist.
        r=self.browser_get(base+"/tasks?channel=hidden",narrow)
        self.assertEqual(r["status"],404,r["body"][:200])
        missing=self.browser_get(base+"/tasks?channel=missing-channel",narrow)
        self.assertEqual(missing["status"],404,missing["body"][:200])
        self.assertEqual(json.loads(r["body"]),json.loads(missing["body"]))

    def test_narrowed_typing_requires_read_and_post(self):
        base="/workspaces/"+self.ws
        r=self.post_json(base+"/messages",{"channel":"general","text":"typing target"})
        self.assertEqual(r["status"],201,r["body"][:200])
        mid=self.json_response(r,201)["message"]["id"]
        def typing(can):
            return self.browser_post(base+"/messages/"+mid+"/typing",{"status":"typing"},f"x-board-can: {can}\r\n")
        self.assertEqual(typing("general=read,post")["status"],200)
        r=typing("general=read")
        self.assertEqual(r["status"],403,r["body"][:200])
        self.assertEqual(json.loads(r["body"])["error"]["code"],"forbidden")
        r=typing("general=post")
        self.assertEqual(r["status"],404,r["body"][:200])
        self.assertEqual(json.loads(r["body"])["error"]["code"],"message_not_found")
        r=typing("other=read")
        self.assertEqual(r["status"],404,r["body"][:200])
        self.assertEqual(json.loads(r["body"])["error"]["code"],"message_not_found")

    def test_narrowed_schema_read_allowed(self):
        base="/workspaces/"+self.ws
        narrow="x-board-can: general=read\r\n"
        r=self.browser_get(base+"/schemas",narrow)
        self.assertEqual(r["status"],200,r["body"][:200])
        self.assertEqual([x["id"] for x in self.json_response(r,200)["schemas"]],["git-commit@1","vercel-deployment@1"])
        r=self.browser_get(base+"/schemas/git-commit@1",narrow)
        self.assertEqual(r["status"],200,r["body"][:200])
        self.assertEqual(self.json_response(r,200)["schema"]["id"],"git-commit@1")
        # Registration still needs workspace manage everywhere.
        r=self.browser_post(base+"/schemas",{"name":"narrowed","version":1,"schema":{"type":"object"}},narrow)
        self.assertEqual(r["status"],403,r["body"][:200])

    def test_denied_and_invalid_writes_leave_no_profile(self):
        root_actor,root_handle=self.sql("SELECT actor_id,handle FROM actors WHERE user_id=?",(self.uid,))[0]
        base="/workspaces/"+self.ws
        # Failing channel authorization happens inside the write transaction.
        r=self.browser_post(base+"/messages",{"channel":"../bad","text":"no"},'x-board-profile: Denied/Child\r\n')
        self.assertEqual(r["status"],400,r["body"][:120])
        self.assertEqual(self.profile_rows(),[])
        for actor in [root_actor+"+denied",root_actor+"+denied/child"]:
            self.assertIsNone(self.actor(actor))
        # A read-only PAT denial also rolls the profile and ancestors back.
        made=self.json_response(self.post_json("/api/tokens/issue",{"workspaceId":self.ws,"name":"profile-ro","access":"read","days":1}),201)
        r=self.bearer(made["token"],"POST",base+"/messages",{"channel":"general","text":"no"},'x-board-profile: Denied2/Run\r\n')
        self.assertEqual(r["status"],403,r["body"][:120])
        self.assertEqual(self.profile_rows(),[])
        for actor in [root_actor+"+denied2",root_actor+"+denied2/run"]:
            self.assertIsNone(self.actor(actor))
        # Missing CSRF never reaches profile handling or writes.
        r=self.request(base+"/messages",method="POST",body=json.dumps({"channel":"general","text":"no"}),origin=ORIGIN,ctype="application/json",extra="x-board-profile: Denied3\r\n")
        self.assertIn(r["status"],(400,403))
        self.assertEqual(self.profile_rows(),[])
        self.assertIsNone(self.actor(root_actor+"+denied3"))
        self.assertEqual(self.sql("SELECT count(*) FROM messages")[0][0],0)

if __name__=="__main__":
    names=[n for n in ProfileHttp.__dict__ if n.startswith("test_")]
    tests=unittest.TestSuite(ProfileHttp(n) for n in sorted(names))
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
