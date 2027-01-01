"""Intake inbox parity: follows/subtrees, filters, provenance and event coalescing (non-profile candidate)."""
import base64, datetime, hashlib, json, os, secrets, sqlite3, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit, quote
BIN, HELPER, PYTHON = map(os.path.abspath, sys.argv[1:4])
sys.argv=[sys.argv[0]]
ORIGIN="https://board.example.invalid"
CONFIG={"clientId":"a2-fixture.apps.googleusercontent.com","clientSecret":"fixture-only-client-secret","publicOrigin":ORIGIN,"localDevelopment":False,"sessionKey":base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")}

class Intake(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)/"board.sqlite"
        self.cookies={};self.csrf=None
        self.assertEqual(self.call("init")["status"],200)
        self.proof=self.call("seed")["body"]
        session=self.req("/api/session",auth=False)
        self.csrf=session["csrf"]
        login=self.req("/auth/google/start",{"enrollment":"bootstrap","token":self.proof})
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        self.assertEqual(self.raw("/auth/google/callback?"+urlencode({"state":state,"code":"owner"}),origin=None)["status"],303)
        me=self.req("/api/session")
        self.csrf=me["csrf"];self.ws=me["workspaces"][0]["id"];self.base=me["workspaces"][0]["apiBase"]
        self.owner=(self.cookies.copy(),self.csrf,me["actor"]["id"])
    def call(self,action="http",**kwargs):
        p=subprocess.run([BIN,str(self.db),PYTHON,HELPER],input=json.dumps({"config":CONFIG,"cursor_key":base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode().rstrip("="),"action":action,**kwargs}),capture_output=True,text=True,timeout=70)
        self.assertEqual(p.returncode,0,"native process failed: "+str(p.returncode))
        self.assertNotIn(CONFIG["clientSecret"],p.stdout+p.stderr)
        return json.loads(p.stdout)
    def raw(self,target,body=None,origin=ORIGIN,auth=True,csrf=True,extra="",literal=None):
        headers=""
        if origin is not None:headers+=f"Origin: {origin}\r\n"
        if self.cookies and auth:headers+="Cookie: "+"; ".join(k+"="+v for k,v in self.cookies.items())+"\r\n"
        if body is not None or literal is not None:
            headers+="Content-Type: application/json\r\n"
            if csrf and self.csrf:headers+=f"X-Board-CSRF: {self.csrf}\r\n"
        r=self.call(method="POST" if body is not None or literal is not None else "GET",target=target,headers=headers+extra,body=literal if literal is not None else json.dumps(body) if body is not None else "")
        for line in r["headers"].splitlines():
            if line.startswith("Set-Cookie: "):
                name,value=line[12:].split("; ")[0].split("=",1)
                if value:self.cookies[name]=value
                else:self.cookies.pop(name,None)
        return r
    def req(self,target,body=None,status=None,**kwargs):
        if status is None:
            # Board CREATED set includes post: serve.ts:96,1250; post-id.test.ts:21.
            status=201 if body is not None and target.endswith("/messages") else 200
        r=self.raw(target,body,**kwargs);self.assertEqual(r["status"],status,r["body"][:300]);return json.loads(r["body"])
    def channel(self,path,created=True):
        # Pinned Board serve.ts:1249-1250 returns 201 only when createChannel
        # says created=true, else 200; writes.ts:913-915 sets created; channels
        # test channels.test.ts:15,42 checks [200,false] vs [201,true].
        r=self.raw(self.route("/channels"),{"path":path})
        self.assertEqual(r["status"],201 if created else 200,r["body"][:300])
        body=json.loads(r["body"])
        self.assertEqual(body.get("created"),created,r["body"][:300])
        self.assertEqual(body["channel"]["path"],path)
        return body
    def error(self,target,status,code,body=None,**kwargs):
        r=self.raw(target,body,**kwargs);self.assertEqual(r["status"],status,r["body"][:300]);self.assertEqual(json.loads(r["body"])["error"]["code"],code)
    def route(self,path):return self.base+path
    def sql(self,statement,params=()):
        with sqlite3.connect(self.db) as db:return db.execute(statement,params).fetchall()
    def bulk_execute(self, statements):
        with sqlite3.connect(self.db) as db:
            for statement, params in statements:
                db.execute(statement, params)
    def make_reader(self,kind,owner_user=None,scopes=None):
        if scopes is None:
            scopes=["board:read","inbox:read","inbox:write","actor:read","message:write","interaction:write","task:read","task:work","task:manage","attachment:write","events:read"]
        now_ms=int(time.time()*1000)
        if kind=="agent":
            actor="agent_"+secrets.token_urlsafe(24)
            if owner_user is None: owner_user=self.sql("SELECT user_id FROM users LIMIT 1")[0][0]
            service=None
            pre=[("INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES(?,?,?,?,?,?,?)",(actor,"agent",None,"ag_"+actor[-10:],"Test Agent",None,True))]
        else:
            actor="svc_"+secrets.token_urlsafe(24)
            owner_user=None;service=actor
            pre=[("INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES(?,?,?,?,?,?,?)",(actor,"service",None,"sv_"+actor[-10:],"Test Service",None,True)),
                 ("INSERT INTO service_identities(workspace_id,actor_id,role,active) VALUES(?,?,?,?)",(self.ws,actor,"member",True))]
        grant="grant_"+secrets.token_urlsafe(24);cid="cred_"+secrets.token_urlsafe(24)
        token=secrets.token_urlsafe(32);digest=hashlib.sha256(token.encode()).hexdigest();audience="urn:plasma:cli"
        stmts=pre+[
            ("INSERT INTO delegations(workspace_id,grant_id,actor_id,owner_user_id,service_actor_id,scopes_json,expires_ms,revoked_ms,persistent) VALUES(?,?,?,?,?,?,?,?,?)",(self.ws,grant,actor,owner_user,service,json.dumps(scopes),now_ms+3600000,None,False)),
            ("INSERT INTO grant_can_rules(workspace_id,grant_id,basis,pattern,anchor_id,permissions,level) VALUES(?,?,?,?,?,?,?)",(self.ws,grant,"path","*",None,63,3)),
            ("INSERT INTO credentials(credential_id,actor_id,kind,audience,scopes_json,expires_ms,revoked_ms,digest_or_issuer_ref,workspace_id,grant_id) VALUES(?,?,?,?,?,?,?,?,?,?)",(cid,actor,"local-cli",audience,json.dumps(scopes),now_ms+3600000,None,digest,self.ws,grant)),
        ]
        self.bulk_execute(stmts)
        return {"actor":actor,"grant":grant,"token":token,"owner":owner_user,"service":service,"audience":audience}
    def seed_reader_item(self,actor,channel_id,author,credential,at_ms,text="item",reply_to=None):
        root=secrets.token_urlsafe(32);reply=secrets.token_urlsafe(32)
        msg_sql="INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,root_id,reply_to_id,actor_id,credential_id,grant_id,on_behalf_of_user_id,text,created_ms,edited_ms,deleted,version,revision) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
        ibx_sql="INSERT INTO inbox(workspace_id,actor_id,item_id,root_id,reply_id,reasons_json,unread_from,unread_count,unread_task,snoozed_until_ms,at_ms,version) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)"
        self.bulk_execute([
            (msg_sql,(self.ws,root,channel_id,root,None,None,author,credential,None,None,text,at_ms-1,None,False,1,1)),
            (msg_sql,(self.ws,reply,channel_id,root,root,None,author,credential,None,None,f"reply {text}",at_ms,None,False,1,1)),
            (ibx_sql,(self.ws,actor,reply,root,reply,'["mention"]',reply,1,None,None,at_ms,1)),
        ])
        return root,reply
    def switch(self,who):
        self.cookies,self.csrf,_=who
    def member(self):
        self.switch(self.owner)
        invite=json.loads(self.raw("/api/invitations/issue",{"workspaceId":self.ws,"email":"member@example.invalid","role":"member"})["body"])["token"]
        self.cookies={};self.csrf=None;self.csrf=self.req("/api/session")["csrf"]
        login=self.req("/auth/google/start",{"enrollment":"invite","token":invite,"workspaceId":self.ws})
        self.raw("/auth/google/callback?"+urlencode({"state":parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0],"code":"member"}),origin=None)
        me=self.req("/api/session");self.csrf=me["csrf"]
        return (self.cookies.copy(),self.csrf,me["actor"]["id"])

    def seed_follow(self,actor,kind,target,how="asked",ts=1700000000000):
        self.sql("INSERT INTO follows(workspace_id,actor_id,target_type,target_id,followed_ms,excluded,how) VALUES(?,?,?,?,?,false,?)",(self.ws,actor,kind,target,ts,how))
    def follow_rows(self,actor):
        return self.sql("SELECT target_type,target_id,how FROM follows WHERE workspace_id=? AND actor_id=? AND target_type IN ('channel','subtree') ORDER BY target_type,target_id",(self.ws,actor))

    def test_follow_provenance_post_mention_and_paths(self):
        channels=self.route("/channels");posts=self.route("/messages");inbox=self.route("/me/inbox")
        owner=self.owner
        for path in ["general","other","tree","tree/sub","www","www/site"]:self.channel(path)
        member=self.member();mid=member[2]
        # A repeated asked follow keeps the follow and its how.
        self.switch(member)
        first=self.req(inbox+"/follow",{"channel":"general"})["follow"]
        self.assertEqual((first["channel"],first["by"]),("general","asked"))
        self.assertEqual(self.req(inbox+"/follow",{"channel":"general"})["follow"]["by"],"asked")
        # Owner writes in the followed channel: channel provenance.
        self.switch(owner);root=self.req(posts,{"channel":"general","text":"root"})["message"]["id"]
        self.switch(member);item=self.req(inbox)["items"][0]
        self.assertEqual((item["thread"],item["reader"],item["reasons"],item["unread"]),(root,mid,["channel"],1))
        # Replying follows the thread as posted and reads the writer's item up to the post.
        mine=self.req(posts,{"re":root,"text":"member reply"})["message"]["id"]
        follows=self.req(inbox+"/follows?thread="+quote(root))["follows"]
        self.assertEqual([(f["thread"],f["by"]) for f in follows],[(root,"posted")])
        item=self.req(inbox)["items"][0];self.assertEqual((item["unread"],item["unreadFrom"]),(0,None))
        # Another own post updates the followed order (how stays posted, timestamp moves).
        posted_ms=follows[0]["at"]
        self.req(posts,{"re":root,"text":"member reply again"})["message"]["id"]
        follows2=self.req(inbox+"/follows?thread="+quote(root))["follows"]
        self.assertEqual(follows2[0]["by"],"posted");self.assertGreaterEqual(follows2[0]["at"],posted_ms)
        # Mention starts a thread follow with by=mentioned; asking preserves it; posting upgrades to posted.
        self.switch(owner);other=self.req(posts,{"channel":"other","text":"someone?"})["message"]["id"]
        named=self.req(posts,{"re":other,"text":f"look @[{mid}]"})["message"]["id"]
        self.switch(member);item=next(i for i in self.req(inbox)["items"] if i["thread"]==other)
        self.assertEqual((item["reasons"],item["unread"]),(["mention"],1))
        f=self.req(inbox+"/follows?thread="+quote(other))["follows"][0];self.assertEqual(f["by"],"mentioned")
        self.assertEqual(self.req(inbox+"/follow",{"thread":other})["follow"]["by"],"mentioned")
        self.req(posts,{"re":other,"text":"member here"})
        f=self.req(inbox+"/follows?thread="+quote(other))["follows"][0];self.assertEqual(f["by"],"posted")
        # Leaving a never-followed thread is remembered, suppresses a channel follow, and mention/posting rejoin.
        self.switch(owner);quiet=self.req(posts,{"channel":"other","text":"quiet thread"})["message"]["id"]
        self.switch(member)
        self.assertEqual(self.req(inbox+"/unfollow",{"thread":quiet}),{"unfollowed":True})
        self.assertEqual(self.req(inbox+"/unfollow",{"thread":quiet}),{"unfollowed":False})
        self.assertNotIn(quiet,[f.get("thread") for f in self.req(inbox+"/follows")["follows"]])
        self.switch(owner);self.req(posts,{"re":quiet,"text":"after leave"})
        self.switch(member)
        self.assertNotIn(quiet,[i["thread"] for i in self.req(inbox)["items"]])
        self.switch(owner);self.req(posts,{"re":quiet,"text":f"back @[{mid}]"})
        self.switch(member);item=next(i for i in self.req(inbox)["items"] if i["thread"]==quiet)
        self.assertEqual((item["reasons"],item["unread"]),(["mention"],1))
        # Subtree follows cover every path under the named path after rename.
        self.req(inbox+"/follow",{"channel":"tree/"})
        self.req(inbox+"/follow",{"channel":"www/site"})
        self.switch(owner)
        self.req(channels+"/rename",{"from":"tree/sub","to":"tree/prod"})
        self.req(channels+"/rename",{"from":"www/site","to":"www/prod"})
        under=self.req(posts,{"channel":"tree/prod","text":"under tree"})["message"]["id"]
        moved=self.req(posts,{"channel":"www/prod","text":"moved exact"})["message"]["id"]
        self.switch(member)
        threads=[i["thread"] for i in self.req(inbox)["items"]]
        self.assertIn(under,threads)
        self.assertNotIn(moved,threads)
        # The old exact path is no longer followed, and the renamed path isn't in follows.
        follow_paths=[f.get("channel") for f in self.req(inbox+"/follows")["follows"]]
        self.assertIn("tree/",follow_paths)
        self.assertNotIn("www/site",follow_paths)

    def test_legacy_channel_id_follows_convert_and_unfollow(self):
        # Existing rows keyed by channel_id stay usable: status/list/delivery
        # read both forms; touching a row converts/removes only that row.
        channels=self.route("/channels");posts=self.route("/messages");inbox=self.route("/me/inbox")
        owner=self.owner
        for path in ["legacy","tree","tree/child"]:self.channel(path)
        member=self.member();mid=member[2];self.switch(member)
        legacy_id=self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?",(self.ws,"legacy"))[0][0]
        tree_id=self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?",(self.ws,"tree"))[0][0]
        self.seed_follow(mid,"channel",legacy_id)
        self.seed_follow(mid,"subtree",tree_id)
        # Status checks both legacy and path forms.
        self.assertEqual([(f["channel"],f["by"]) for f in self.req(inbox+"/follows?channel=legacy")["follows"]],[("legacy","asked")])
        self.assertEqual([(f["channel"],f["by"]) for f in self.req(inbox+"/follows?channel=tree%2F")["follows"]],[("tree/","asked")])
        self.assertEqual([(f["channel"],f["by"]) for f in self.req(inbox+"/follows")["follows"]],[("legacy","asked"),("tree/","asked")])
        # Delivery works from both legacy forms.
        self.switch(owner)
        legacy_root=self.req(posts,{"channel":"legacy","text":"legacy channel"})["message"]["id"]
        tree_root=self.req(posts,{"channel":"tree/child","text":"legacy subtree"})["message"]["id"]
        self.switch(member)
        by_root={i["thread"]:i for i in self.req(inbox)["items"]}
        self.assertEqual((by_root[legacy_root]["reasons"],by_root[legacy_root]["unread"]),(["channel"],1))
        self.assertEqual((by_root[tree_root]["reasons"],by_root[tree_root]["unread"]),(["channel"],1))
        # Re-follow replaces the legacy row with the path row, preserving its
        # follow time/how and creating no duplicate. (HTTP omits `changed`;
        # the DB transition is idempotent and the follow result stays upstream.)
        before=self.req(inbox+"/follows?channel=legacy")["follows"][0]
        followed=self.req(inbox+"/follow",{"channel":"legacy"})["follow"]
        self.assertEqual((followed["channel"],followed["by"],followed["at"]),(before["channel"],before["by"],before["at"]))
        self.assertEqual(self.follow_rows(mid),[("channel","legacy","asked"),("subtree",tree_id,"asked")])
        self.assertEqual([(f["channel"],f["by"]) for f in self.req(inbox+"/follows")["follows"]],[("legacy","asked"),("tree/","asked")])
        # Conversion is idempotent.
        self.req(inbox+"/follow",{"channel":"legacy"})
        self.assertEqual(self.follow_rows(mid),[("channel","legacy","asked"),("subtree",tree_id,"asked")])
        # Subtree follow converts the same way.
        sub=self.req(inbox+"/follow",{"channel":"tree/"})["follow"]
        self.assertEqual((sub["channel"],sub["by"]),("tree/","asked"))
        self.assertEqual(self.follow_rows(mid),[("channel","legacy","asked"),("subtree","tree","asked")])
        # If both forms somehow coexist, list/status report one followed name;
        # unfollow removes both forms in one transaction and stops delivery.
        self.seed_follow(mid,"channel",legacy_id)
        self.seed_follow(mid,"subtree",tree_id)
        self.assertEqual([(f["channel"],f["by"]) for f in self.req(inbox+"/follows")["follows"]],[("legacy","asked"),("tree/","asked")])
        self.assertEqual(len(self.req(inbox+"/follows?channel=legacy")["follows"]),1)
        self.assertEqual(len(self.req(inbox+"/follows?channel=tree%2F")["follows"]),1)
        self.assertEqual(self.req(inbox+"/unfollow",{"channel":"legacy"}),{"unfollowed":True})
        self.assertEqual(self.req(inbox+"/unfollow",{"channel":"legacy"}),{"unfollowed":False})
        self.assertEqual(set(self.follow_rows(mid)),{("subtree",tree_id,"asked"),("subtree","tree","asked")})
        self.assertEqual(self.req(inbox+"/follows?channel=legacy")["follows"],[])
        self.assertEqual([f.get("channel") for f in self.req(inbox+"/follows")["follows"]],["tree/"])
        self.switch(owner);after_unfollow=self.req(posts,{"channel":"legacy","text":"after legacy unfollow"})["message"]["id"]
        self.switch(member)
        self.assertNotIn(after_unfollow,{i["thread"] for i in self.req(inbox)["items"]})
        self.assertEqual(self.req(inbox+"/unfollow",{"channel":"tree/"}),{"unfollowed":True})
        self.assertEqual(self.follow_rows(mid),[])
        self.assertEqual(self.req(inbox+"/follows?channel=tree%2F")["follows"],[])
        self.assertEqual(self.req(inbox+"/follows")["follows"],[])
        self.switch(owner);after_tree=self.req(posts,{"channel":"tree/child","text":"after subtree unfollow"})["message"]["id"]
        self.switch(member)
        self.assertNotIn(after_tree,{i["thread"] for i in self.req(inbox)["items"]})
        # Following after unfollow creates one canonical path row again.
        self.req(inbox+"/follow",{"channel":"legacy"})
        self.assertEqual(self.follow_rows(mid),[("channel","legacy","asked")])

    def test_rename_with_legacy_and_path_follow_rows(self):
        # Pinned Board follows are keyed by path name: inbox.ts:56-60,852-857,
        # 874-878 and inbox.test.ts:1691-1702 (rename leaves the follow on the
        # name, not the channel identity). A legacy channel_id row follows its
        # channel identity until the actor touches it; the path row follows
        # the old name. Lists dedupe one row per followed name and never drop
        # the untouched path row.
        channels=self.route("/channels");posts=self.route("/messages");inbox=self.route("/me/inbox")
        owner=self.owner
        for path in ["legacy","legacysub"]:self.channel(path)
        member=self.member();mid=member[2];self.switch(member)
        legacy_id=self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?",(self.ws,"legacy"))[0][0]
        sub_id=self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?",(self.ws,"legacysub"))[0][0]
        self.req(inbox+"/follow",{"channel":"legacy"})
        self.req(inbox+"/follow",{"channel":"legacysub/"})
        self.seed_follow(mid,"channel",legacy_id)
        self.seed_follow(mid,"subtree",sub_id)
        # Same followed names before rename: one row each, one delivery.
        self.assertEqual([f.get("channel") for f in self.req(inbox+"/follows")["follows"]],["legacy","legacysub/"])
        self.switch(owner)
        pre=self.req(posts,{"channel":"legacy","text":"before rename"})["message"]["id"]
        self.switch(member)
        item=next(i for i in self.req(inbox)["items"] if i["thread"]==pre)
        self.assertEqual((item["reasons"],item["unread"]),(["channel"],1))
        # Rename both roots. The legacy row follows its channel_id to the new
        # path; the path row stays on the old name with no channel there.
        self.switch(owner)
        self.req(channels+"/rename",{"from":"legacy","to":"moved"})
        self.req(channels+"/rename",{"from":"legacysub","to":"movedroot"})
        self.switch(member)
        self.assertEqual([f.get("channel") for f in self.req(inbox+"/follows")["follows"]],["moved","movedroot/"])
        self.assertEqual([(f["channel"],f["by"]) for f in self.req(inbox+"/follows?channel=moved")["follows"]],[("moved","asked")])
        self.assertEqual([(f["channel"],f["by"]) for f in self.req(inbox+"/follows?channel=movedroot%2F")["follows"]],[("movedroot/","asked")])
        self.switch(owner)
        moved_post=self.req(posts,{"channel":"moved","text":"moved channel"})["message"]["id"]
        moved_root_post=self.req(posts,{"channel":"movedroot","text":"moved subtree root"})["message"]["id"]
        self.switch(member)
        roots={i["thread"] for i in self.req(inbox)["items"]}
        self.assertIn(moved_post,roots);self.assertIn(moved_root_post,roots)
        # New channels at the old paths activate the preserved path rows; the
        # legacy rows continue to cover the moved channels. Each name appears
        # once and each writes to its own path/channel.
        self.switch(owner)
        self.channel("legacy")
        self.channel("legacysub")
        old_post=self.req(posts,{"channel":"legacy","text":"new channel old name"})["message"]["id"]
        old_sub=self.req(posts,{"channel":"legacysub","text":"new subtree old name"})["message"]["id"]
        self.switch(member)
        self.assertEqual([f.get("channel") for f in self.req(inbox+"/follows")["follows"]],["legacy","legacysub/","moved","movedroot/"])
        self.assertEqual([(f["channel"],f["by"]) for f in self.req(inbox+"/follows?channel=legacy")["follows"]],[("legacy","asked")])
        self.assertEqual([(f["channel"],f["by"]) for f in self.req(inbox+"/follows?channel=legacysub%2F")["follows"]],[("legacysub/","asked")])
        roots={i["thread"] for i in self.req(inbox)["items"]}
        self.assertIn(old_post,roots);self.assertIn(old_sub,roots)

    def test_follows_page_channels_first_then_threads(self):
        channels=self.route("/channels");posts=self.route("/messages");inbox=self.route("/me/inbox")
        owner=self.owner
        for path in ["alpha","beta","beta/child"]:self.channel(path)
        member=self.member();self.switch(member)
        self.req(inbox+"/follow",{"channel":"beta/"})
        self.req(inbox+"/follow",{"channel":"alpha"})
        threads=[]
        for n in ["one","two","three"]:
            self.switch(owner);threads.append(self.req(posts,{"channel":"alpha","text":n})["message"]["id"])
            self.switch(member);self.req(inbox+"/follow",{"thread":threads[-1]})
        first=self.req(inbox+"/follows?limit=2")
        self.assertEqual([f.get("channel") for f in first["follows"][:2]],["alpha","beta/"])
        self.assertEqual([f.get("thread") for f in first["follows"][2:]],threads[::-1][:2])
        self.assertTrue(first["older"])
        second=self.req(inbox+"/follows?limit=2&before="+quote(first["older"]))
        self.assertEqual([f.get("channel") for f in second["follows"]],[None])
        self.assertEqual([f.get("thread") for f in second["follows"]],[threads[0]])
        self.assertIsNone(second["older"])

    def test_channel_create_status_new_and_existing(self):
        first=self.channel("status-check")
        again=self.channel("status-check",created=False)
        self.assertEqual(first["channel"]["id"],again["channel"]["id"])

    def test_filters_combinations_and_event_coalescing(self):
        channels=self.route("/channels");posts=self.route("/messages");inbox=self.route("/me/inbox");events=inbox+"/events"
        owner=self.owner
        self.channel("general")
        member=self.member();self.switch(member);self.req(inbox+"/follow",{"channel":"general"})
        self.switch(owner);one=self.req(posts,{"channel":"general","text":"one","labels":{"kind":"bug","area":"ui"}})["message"]["id"]
        two=self.req(posts,{"channel":"general","text":"two","labels":{"kind":"bug","area":"api"}})["message"]["id"]
        self.switch(member)
        both=self.req(inbox+"?label=kind%3Dbug")["items"];self.assertEqual({i["thread"] for i in both},{one,two})
        only=self.req(inbox+"?label=kind%3Dbug&label=area%3Dui")["items"];self.assertEqual([i["thread"] for i in only],[one])
        until=(datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.req(inbox+"/snooze",{"id":one,"until":until})
        self.assertEqual([i["thread"] for i in self.req(inbox)["items"]],[two])
        self.assertEqual([i["thread"] for i in self.req(inbox+"?snoozed=true")["items"]],[one])
        self.assertEqual([i["thread"] for i in self.req(inbox+"?snoozed=true&unread=true")["items"]],[one])
        self.assertEqual(self.req(inbox+"?snoozed=true&read=true")["items"],[])
        self.error(inbox+"?unread=true&read=true",400,"invalid_request")
        self.req(inbox+"/read",{"id":one})
        self.assertEqual([i["thread"] for i in self.req(inbox+"?snoozed=true&read=true")["items"]],[one])
        # Coalesced events: arrival survives a later read and reports the item as it is now.
        self.req(inbox+"/snooze",{"id":one,"until":None});self.req(inbox+"/read",{"id":two})
        cursor=self.req(inbox)["cursor"]
        self.switch(owner);three=self.req(posts,{"channel":"general","text":"three"})["message"]["id"]
        self.switch(member);read=self.req(inbox+"/read",{"id":three})["item"]
        page=self.req(events+"?after="+quote(cursor));self.assertEqual(len(page["events"]),1,page)
        ev=page["events"][0]
        self.assertEqual((ev["type"],ev["change"],ev["item"]["thread"],ev["item"]["unread"],ev["item"]["version"]),("inbox.item","arrived",three,0,read["version"]))
        self.assertEqual(self.req(events+"?after="+quote(page["cursor"]))["events"],[])
        # A removal is reported with a version above the item's last, once.
        before_remove=self.req(inbox)["cursor"]
        self.assertEqual(self.req(inbox+"/remove",{"id":three}),{"removed":True})
        gone=self.req(events+"?after="+quote(before_remove))["events"]
        self.assertEqual(len(gone),1,gone)
        self.assertEqual((gone[0]["type"],gone[0]["thread"],gone[0]["message"]),("inbox.removed",three,None))
        self.assertGreater(gone[0]["version"],read["version"])
        # Snooze then unsnooze in one window is told once as woke, with the item awake.
        c2=self.req(inbox)["cursor"]
        self.req(inbox+"/snooze",{"id":two,"until":until})
        woke=self.req(inbox+"/snooze",{"id":two,"until":None})["item"]
        page=self.req(events+"?after="+quote(c2));self.assertEqual(len(page["events"]),1,page)
        self.assertEqual((page["events"][0]["change"],page["events"][0]["item"]["thread"],page["events"][0]["item"]["snoozed"]),("woke",two,None))
        self.assertEqual(page["events"][0]["item"]["version"],woke["version"])


    def test_board_inbox_mcp_page_cost_constant(self):
        # The MCP/CLI page loads root/reply messages, channels and access in
        # bounded batches, so limit 50 and limit 500 issue the same statement
        # count (not one or more queries per notification row).
        self.channel("dev")
        posts=self.route("/messages");owner=self.owner
        template=self.req(posts,{"channel":"dev","text":"seed"})
        tmpl=self.sql("SELECT message_id,channel_id,credential_id,created_ms FROM messages WHERE workspace_id=? AND message_id=?",(self.ws,template["message"]["id"]))[0]
        owner_uid=self.sql("SELECT user_id FROM users LIMIT 1")[0][0]
        base_ms=tmpl[3]-20000
        agent="app_"+secrets.token_urlsafe(24);grant="grant_"+secrets.token_urlsafe(24);cid="cred_"+secrets.token_urlsafe(24)
        token=secrets.token_urlsafe(32);digest=hashlib.sha256(token.encode()).hexdigest()
        scopes=["board:read","inbox:read","actor:read","message:write","interaction:write","task:read","task:work","task:manage","attachment:write","events:read"]
        audience="urn:plasma:cli";now_ms=int(time.time()*1000)
        stmts=[
            ("INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES(?,?,?,?,?,?,?)",(agent,"agent",None,"bench_"+agent[-8:],"Bench App",None,True)),
            ("INSERT INTO delegations(workspace_id,grant_id,actor_id,owner_user_id,service_actor_id,scopes_json,expires_ms,revoked_ms,persistent) VALUES(?,?,?,?,?,?,?,?,?)",(self.ws,grant,agent,owner_uid,None,json.dumps(scopes),0,None,True)),
            ("INSERT INTO grant_can_rules(workspace_id,grant_id,basis,pattern,anchor_id,permissions,level) VALUES(?,?,?,?,?,?,?)",(self.ws,grant,"path","*",None,63,3)),
            ("INSERT INTO credentials(credential_id,actor_id,kind,audience,scopes_json,expires_ms,revoked_ms,digest_or_issuer_ref,workspace_id,grant_id) VALUES(?,?,?,?,?,?,?,?,?,?)",(cid,agent,"local-cli",audience,json.dumps(scopes),now_ms+3600000,None,digest,self.ws,grant)),
        ]
        msg_sql="INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,root_id,reply_to_id,actor_id,credential_id,grant_id,on_behalf_of_user_id,text,created_ms,edited_ms,deleted,version,revision) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
        ibx_sql="INSERT INTO inbox(workspace_id,actor_id,item_id,root_id,reply_id,reasons_json,unread_from,unread_count,unread_task,snoozed_until_ms,at_ms,version) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)"
        msgs=[];ibx=[]
        for i in range(500):
            root=secrets.token_urlsafe(32);reply=secrets.token_urlsafe(32);ms=base_ms+i*2
            msgs.append((self.ws,root,tmpl[1],root,None,None,owner[2],tmpl[2],None,None,f"root {i}",ms,None,False,1,1))
            msgs.append((self.ws,reply,tmpl[1],root,root,None,owner[2],tmpl[2],None,None,f"reply {i}",ms+1,None,False,1,1))
            ibx.append((self.ws,agent,reply,root,reply,'["mention"]',reply,1,None,None,ms+1,1))
        self.bulk_execute(stmts)
        self.bulk_execute([(msg_sql,row) for row in msgs]+[(ibx_sql,row) for row in ibx])
        def page(limit):
            raw=self.call("inbox_page",workspace=self.ws,token=token,audience=audience,limit=limit)
            self.assertEqual(raw["status"],200,raw)
            return raw,json.loads(raw["body"])
        raw50,page50=page(50);raw500,page500=page(500)
        self.assertEqual(len(page50["items"]),50)
        self.assertEqual(len(page500["items"]),500)
        roots=[item["root"] for item in page500["items"]];replies=[item["reply"] for item in page500["items"]]
        self.assertEqual(len(set(roots)),500)
        self.assertEqual(len(set(replies)),500);self.assertNotIn(None,replies)
        self.assertIsNotNone(page50["older"]);self.assertIsNotNone(page500["older"])
        self.assertEqual(raw50["statements"],raw500["statements"],(raw50["statements"],raw500["statements"]))
    def test_board_inbox_delegated_batch_matches_single_on_restricted_acl(self):
        # Batch page_target must make the same restricted-channel ACL decision
        # as the single notification path for an agent's human ACL and a
        # service's own ACL, including a mixed open+restricted page.
        self.channel("general");self.channel("secret")
        general=self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?",(self.ws,"general"))[0][0]
        secret=self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?",(self.ws,"secret"))[0][0]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(self.ws,secret))
        owner=self.owner;cred=self.sql("SELECT credential_id FROM credentials WHERE kind='browser-session' LIMIT 1")[0][0]
        base_ms=int(time.time()*1000)-100000
        for kind in ("agent","service"):
            reader=self.make_reader(kind)
            open_root,open_reply=self.seed_reader_item(reader["actor"],general,owner[2],cred,base_ms+10,f"{kind} open")
            sec_root,sec_reply=self.seed_reader_item(reader["actor"],secret,owner[2],cred,base_ms+20,f"{kind} secret")
            def page():
                raw=self.call("inbox_page",workspace=self.ws,token=reader["token"],audience=reader["audience"],limit=50)
                self.assertEqual(raw["status"],200,raw)
                return {item["root"]:item for item in json.loads(raw["body"])["items"]}
            def single(reply):
                return self.call("inbox_single",workspace=self.ws,token=reader["token"],audience=reader["audience"],item=reply)
            # Without the relevant ACL row: open remains, restricted is absent,
            # and the single-item path refuses the restricted item.
            before=page()
            self.assertEqual(set(before),{open_root})
            denied=single(sec_reply);self.assertNotEqual(denied["status"],200,denied)
            # Add the ACL row: human actor for an agent, service actor for a service.
            acl_actor=reader["actor"]
            if kind=="agent":
                acl_actor=self.sql("SELECT actor_id FROM actors WHERE user_id=?",(reader["owner"],))[0][0]
            self.sql("INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)",(self.ws,secret,acl_actor))
            after=page()
            self.assertEqual(set(after),{open_root,sec_root})
            for reply,root in ((open_reply,open_root),(sec_reply,sec_root)):
                one=single(reply)
                self.assertEqual(one["status"],200,one)
                self.assertEqual(json.loads(one["body"]),after[root],(kind,root))
    def test_board_inbox_delegated_batch_matches_single_on_inactive_or_missing_human(self):
        self.channel("general")
        general=self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?",(self.ws,"general"))[0][0]
        owner=self.owner;owner_uid=self.sql("SELECT user_id FROM users LIMIT 1")[0][0]
        cred=self.sql("SELECT credential_id FROM credentials WHERE kind='browser-session' LIMIT 1")[0][0]
        human=self.sql("SELECT actor_id FROM actors WHERE user_id=? AND kind='human'",(owner_uid,))[0][0]
        active=self.make_reader("agent",owner_user=owner_uid)
        self.seed_reader_item(active["actor"],general,owner[2],cred,int(time.time()*1000)-1000,"active")
        # Deactivated delegating human: both paths fail authentication.
        self.sql("UPDATE actors SET active=? WHERE actor_id=?",(False,human))
        for action,extra in (("inbox_page",{"limit":50}),("inbox_single",{"item":"missing"})):
            raw=self.call(action,workspace=self.ws,token=active["token"],audience=active["audience"],**extra)
            self.assertEqual(raw["status"],401,(action,raw))
        # Missing human actor for an otherwise active member user.
        ghost="ghost_"+secrets.token_urlsafe(16)
        self.bulk_execute([
            ("INSERT INTO users(user_id,active,display_name) VALUES(?,?,?)",(ghost,True,"Ghost")),
            ("INSERT INTO memberships(workspace_id,user_id,membership_id,role,active) VALUES(?,?,?,?,?)",(self.ws,ghost,"mem_"+ghost[-12:],"member",True)),
        ])
        missing=self.make_reader("agent",owner_user=ghost)
        self.seed_reader_item(missing["actor"],general,owner[2],cred,int(time.time()*1000)-500,"missing human")
        for action,extra in (("inbox_page",{"limit":50}),("inbox_single",{"item":"missing"})):
            raw=self.call(action,workspace=self.ws,token=missing["token"],audience=missing["audience"],**extra)
            self.assertEqual(raw["status"],401,(action,raw))
    def test_board_inbox_browser_batch_matches_single_on_narrowed_caller(self):
        posts=self.route("/messages");inbox=self.route("/me/inbox")
        self.channel("general");self.channel("secret")
        owner=self.owner
        member=self.member();mid=member[2]
        self.switch(owner)
        general_root=self.req(posts,{"channel":"general","text":f"@[{mid}] general"})["message"]["id"]
        secret_root=self.req(posts,{"channel":"secret","text":f"@[{mid}] secret"})["message"]["id"]
        self.switch(member)
        general_narrow="x-board-can: general=read\r\n"
        secret_narrow="x-board-can: secret=read\r\n"
        page=self.raw(inbox,extra=general_narrow)
        self.assertEqual(page["status"],200,page["body"][:200])
        self.assertEqual([i["thread"] for i in json.loads(page["body"])["items"]],[general_root])
        page_secret=self.raw(inbox,extra=secret_narrow)
        self.assertEqual(page_secret["status"],200,page_secret["body"][:200])
        self.assertEqual([i["thread"] for i in json.loads(page_secret["body"])["items"]],[secret_root])
        # Single-item path hides the narrowed-out channel exactly like a missing item.
        hidden=self.raw(inbox+"/read",{"id":secret_root},extra=general_narrow)
        missing=self.raw(inbox+"/read",{"id":"missing-item-id"},extra=general_narrow)
        self.assertEqual(hidden["status"],404,hidden["body"][:200])
        self.assertEqual(hidden["status"],missing["status"])
        self.assertEqual(hidden["body"],missing["body"])
        visible=self.raw(inbox+"/read",{"id":general_root},extra=general_narrow)
        self.assertEqual(visible["status"],200,visible["body"][:200])
        self.assertEqual(json.loads(visible["body"])["item"]["thread"],general_root)
    # ---- Pinned Board 4909290067f3c647939959e795be4f6fce93d401
    # packages/board/test/inbox.test.ts non-parking slice coverage (page
    # window and snooze limit). Upstream lines are cited per case and in
    # docs/intake/handoff.md.

    def test_board_inbox_page_window_and_lookahead(self):
        # inbox.test.ts:1169: a page looks at 500 raw items, filters labels
        # within that window, and still hands back older cursor positions.
        import secrets
        posts = self.route("/messages"); inbox = self.route("/me/inbox")
        self.channel("dev")
        member = self.member(); mid = member[2]; owner = self.owner
        self.switch(owner)
        template = self.req(posts, {"channel": "dev", "text": f"@[{mid}] seed"})
        tmpl = self.sql("SELECT message_id,channel_id,credential_id,created_ms FROM messages WHERE workspace_id=? AND message_id=?", (self.ws, template["message"]["id"]))[0]
        base_ms = tmpl[3] - 2000
        statements = []
        # 500 newer noise threads plus one oldest labelled thread = 502 with template.
        for i in range(501):
            is_bug = i == 0
            mid_msg = secrets.token_urlsafe(32)
            ms = base_ms + i
            text = f"@[{mid}] {'bug' if is_bug else 'noise ' + str(i)}"
            statements.append(("INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,root_id,reply_to_id,actor_id,credential_id,grant_id,on_behalf_of_user_id,text,created_ms,edited_ms,deleted,version,revision) VALUES(?,?,?,?,NULL,NULL,?,?,NULL,NULL,?,?,NULL,?,1,1)", (self.ws, mid_msg, tmpl[1], mid_msg, owner[2], tmpl[2], text, ms, False)))
            statements.append(("INSERT INTO inbox(workspace_id,actor_id,item_id,root_id,reply_id,reasons_json,unread_from,unread_count,unread_task,snoozed_until_ms,at_ms,version) VALUES(?,?,?,?,NULL,'[\"mention\"]',?,1,NULL,NULL,?,1)", (self.ws, mid, mid_msg, mid_msg, mid_msg, ms)))
            if is_bug:
                statements.append(("INSERT INTO labels(workspace_id,message_id,key,value) VALUES(?,?,?,?)", (self.ws, mid_msg, "kind", "bug")))
                bug = mid_msg
        # Move template inbox row to newest at_ms.
        statements.append(("UPDATE inbox SET at_ms=? WHERE workspace_id=? AND actor_id=? AND item_id=?", (base_ms + 1000, self.ws, mid, tmpl[0])))
        self.bulk_execute(statements)
        self.switch(member)
        first = self.req(inbox + "?label=kind%3Dbug")
        self.assertEqual(first["items"], [])
        self.assertIsNotNone(first["older"])
        second = self.req(inbox + "?label=kind%3Dbug&before=" + quote(first["older"]))
        self.assertEqual([i["thread"] for i in second["items"]], [bug])
        self.assertIsNone(second["older"])
        full = self.req(inbox + "?limit=500")
        self.assertEqual(len(full["items"]), 500)
        self.assertIsNotNone(full["older"])
        rest = self.req(inbox + "?limit=500&before=" + quote(full["older"]))
        self.assertEqual([i["thread"] for i in rest["items"]][-1], bug)
        self.assertIsNone(rest["older"])

    def test_board_inbox_snooze_beyond_two_years(self):
        # inbox.test.ts:1280: upstream snooze has no upper maximum; 1100 days
        # exceeds the old 730-day (two-year) cap, while past times stay invalid.
        posts = self.route("/messages"); inbox = self.route("/me/inbox")
        self.channel("dev")
        member = self.member(); mid = member[2]; owner = self.owner
        self.switch(owner)
        root = self.req(posts, {"channel": "dev", "text": f"@[{mid}] snooze me"})["message"]["id"]
        self.switch(member)
        self.error(inbox + "/snooze", 400, "invalid_request", {"id": root, "until": "2020-01-01T00:00:00Z"})
        until_dt = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1100)).replace(microsecond=123000)
        until = until_dt.strftime("%Y-%m-%dT%H:%M:%S.123Z")
        sn = self.req(inbox + "/snooze", {"id": root, "until": until})["item"]
        self.assertEqual(sn["snoozed"], until)
        whole = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1101)).strftime("%Y-%m-%dT%H:%M:%SZ")
        whole_sn = self.req(inbox + "/snooze", {"id": root, "until": whole})["item"]
        self.assertEqual(whole_sn["snoozed"], whole[:-1] + ".000Z")

        self.assertEqual(self.req(inbox)["items"], [])
        self.assertEqual(self.req(inbox)["unread"], 0)
        self.assertIsNone(self.req(inbox + "/snooze", {"id": root, "until": None})["item"]["snoozed"])



if __name__=="__main__":unittest.main(verbosity=2)
