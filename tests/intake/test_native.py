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
        binary=getattr(self,"binary",BIN)
        p=subprocess.run([binary,str(self.db),PYTHON,HELPER],input=json.dumps({"config":CONFIG,"cursor_key":base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode().rstrip("="),"action":action,**kwargs}),capture_output=True,text=True,timeout=70)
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
    def add_app_profile(self,principal,name="Watcher"):
        path=name.lower();actor=principal+"+"+path
        root_handle=self.sql("SELECT handle FROM actors WHERE actor_id=?",(principal,))[0][0]
        self.bulk_execute([
            ("INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES(?,?,?,?,?,?,?)",(actor,"agent",None,root_handle+"/"+path,name,None,True)),
            ("INSERT INTO workspace_profiles(workspace_id,actor_id,principal_id) VALUES(?,?,?)",(self.ws,actor,principal)),
        ])
        return actor
    def pending_count(self,actor):
        return self.sql("SELECT count(*) FROM inbox WHERE workspace_id=? AND actor_id=? AND reasons_json='[]' AND snoozed_until_ms<0 AND item_id LIKE ?",(self.ws,actor,"@pending:%"))[0][0]
    def follow_thread(self,actor,root):
        rows=self.sql("SELECT thread_id FROM messages WHERE workspace_id=? AND message_id=?",(self.ws,root))
        self.assertEqual(len(rows),1)
        self.bulk_execute([("INSERT INTO follows(workspace_id,actor_id,target_type,target_id,followed_ms,excluded,how) VALUES(?,?,?,?,?,?,?)",(self.ws,actor,"thread",rows[0][0],int(time.time()*1000),False,"asked"))])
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
        channels = self.route("/channels"); posts = self.route("/messages"); inbox = self.route("/me/inbox")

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
        channels = self.route("/channels"); posts = self.route("/messages"); inbox = self.route("/me/inbox")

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



    def test_board_inbox_parked_restore_then_other_post(self):
        # A parked hidden reply must not break another writer's later post, and
        # both the hidden reply and the restored post arrive with the item.
        channels = self.route("/channels"); posts = self.route("/messages"); inbox = self.route("/me/inbox")
        self.channel("secret")
        member = self.member(); mid = member[2]; owner = self.owner
        ch = self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?", (self.ws, "secret"))[0][0]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?", (self.ws, ch))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, owner[2]))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, mid))
        self.switch(owner)
        root = self.req(posts, {"channel": "secret", "text": "root"})["message"]["id"]
        self.switch(member)
        self.assertEqual(self.req(inbox + "/follow", {"thread": root})["follow"]["by"], "asked")
        self.sql("DELETE FROM channel_access WHERE workspace_id=? AND channel_id=? AND actor_id=?", (self.ws, ch, mid))
        self.switch(owner)
        hidden = self.req(posts, {"re": root, "text": f"hidden @[{mid}]"})["message"]["id"]
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, mid))
        after = self.req(posts, {"re": root, "text": "after restore"})["message"]["id"]
        # Rollback compatibility: parked rows keep reasons_json valid inactive
        # JSON ('[]'), never a P:-prefixed string old binaries would fail to decode.
        parked = self.sql("SELECT reasons_json FROM inbox WHERE workspace_id=? AND actor_id=? AND root_id=? AND reasons_json='[]'", (self.ws, mid, root))
        self.assertEqual(parked, [("[]",)])
        self.switch(member)
        got = next(i for i in self.req(inbox)["items"] if i["thread"] == root)
        self.assertEqual((got["reasons"], got["unread"], got["unreadFrom"], got["last"]["id"]), (["mention", "thread"], 2, hidden, after))

    def test_board_inbox_parked_restore_then_task_news(self):
        # Task news on the same root after access returns must not fail on a
        # parked row and must preserve the parked arrival and task badge.
        channels = self.route("/channels"); posts = self.route("/messages"); inbox = self.route("/me/inbox"); tasks = self.route("/tasks")
        self.channel("secret")
        member = self.member(); mid = member[2]; owner = self.owner
        ch = self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?", (self.ws, "secret"))[0][0]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?", (self.ws, ch))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, owner[2]))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, mid))
        self.switch(owner)
        root = self.req(posts, {"channel": "secret", "text": "root"})["message"]["id"]
        self.switch(member)
        self.req(inbox + "/follow", {"thread": root})
        self.sql("DELETE FROM channel_access WHERE workspace_id=? AND channel_id=? AND actor_id=?", (self.ws, ch, mid))
        self.switch(owner)
        hidden = self.req(posts, {"re": root, "text": f"hidden @[{mid}]"})["message"]["id"]
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, mid))
        self.req(tasks, {"re": root, "for": mid})
        self.switch(member)
        got = next(i for i in self.req(inbox)["items"] if i["thread"] == root)
        self.assertEqual((got["reasons"], got["unread"], got["unreadFrom"], got["unreadTask"], got["first"]["task"]["state"]), (["mention", "task", "thread"], 1, hidden, "assigned", "ready"))

    def test_board_inbox_parked_restore_then_manual_add(self):
        # Manual add of the same root after access returns must not decode-fail
        # on a parked row; it preserves the pending arrival and adds its reason.
        channels = self.route("/channels"); posts = self.route("/messages"); inbox = self.route("/me/inbox")
        self.channel("secret")
        member = self.member(); mid = member[2]; owner = self.owner
        ch = self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?", (self.ws, "secret"))[0][0]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?", (self.ws, ch))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, owner[2]))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, mid))
        self.switch(owner)
        root = self.req(posts, {"channel": "secret", "text": "root"})["message"]["id"]
        self.switch(member)
        self.req(inbox + "/follow", {"thread": root})
        self.sql("DELETE FROM channel_access WHERE workspace_id=? AND channel_id=? AND actor_id=?", (self.ws, ch, mid))
        self.switch(owner)
        hidden = self.req(posts, {"re": root, "text": f"hidden @[{mid}]"})["message"]["id"]
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, mid))
        self.switch(member)
        added = self.req(inbox, {"id": root})["item"]
        self.assertEqual((added["reasons"], added["unread"], added["unreadFrom"]), (["mention", "thread", "added"], 1, hidden))
        got = next(i for i in self.req(inbox)["items"] if i["thread"] == root)
        self.assertEqual((got["reasons"], got["unread"], got["last"]["id"]), (["mention", "thread", "added"], 1, hidden))

    def test_board_inbox_parked_lost_arrival_on_existing_item(self):
        # A hidden reply to a thread that already has a delivered item is
        # counted when access returns before the reader looks (inbox.test.ts:204).
        channels = self.route("/channels"); posts = self.route("/messages"); inbox = self.route("/me/inbox")
        self.channel("secret")
        member = self.member(); mid = member[2]; owner = self.owner
        ch = self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?", (self.ws, "secret"))[0][0]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?", (self.ws, ch))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, owner[2]))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, mid))
        self.switch(owner)
        root = self.req(posts, {"channel": "secret", "text": f"@[{mid}] root"})["message"]["id"]
        self.switch(member)
        got = next(i for i in self.req(inbox)["items"] if i["thread"] == root)
        self.assertEqual((got["reasons"], got["unread"]), (["mention"], 1))
        self.req(inbox + "/read", {"id": root})
        self.sql("DELETE FROM channel_access WHERE workspace_id=? AND channel_id=? AND actor_id=?", (self.ws, ch, mid))
        self.switch(owner)
        hidden = self.req(posts, {"re": root, "text": "while out"})["message"]["id"]
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, mid))
        self.switch(member)
        got = next(i for i in self.req(inbox)["items"] if i["thread"] == root)
        self.assertEqual((got["reasons"], got["unread"], got["unreadFrom"], got["last"]["id"]), (["mention", "thread"], 1, hidden, hidden))

    def board_glance(self, who=None, query=""):
        if who is not None:
            self.switch(who)
        page = self.req(self.route("/me/inbox") + query)
        return [(i["thread"], i["message"], i["reasons"], i["unread"], i.get("unreadTask")) for i in page["items"]]

    def test_board_inbox_mentions_follows_and_nonarrivals(self):
        # inbox.test.ts:31,41,59,68,79,107,136,441,475,486,529
        channels = self.route("/channels"); posts = self.route("/messages"); inbox = self.route("/me/inbox")
        for path in ["dev", "www", "www/prod", "www-next", "ops"]:
            self.channel(path)
        member = self.member(); mid = member[2]; owner = self.owner
        # A mention adds its thread, with the thread and arriving message.
        self.switch(owner)
        root = self.req(posts, {"channel": "dev", "text": f"@[{mid}] can you look?"})["message"]["id"]
        reply = self.req(posts, {"re": root, "text": "before"})["message"]["id"]
        self.switch(member)
        items = self.req(inbox)["items"]
        self.assertEqual((items[0]["thread"], items[0]["message"], items[0]["reasons"], items[0]["unread"], items[0]["unreadFrom"]), (root, None, ["mention", "thread"], 2, root))
        self.assertEqual([(i["id"], i["text"]) for i in (items[0]["first"], items[0]["last"])], [(root, f"@[{mid}] can you look?"), (reply, "before")])
        self.assertEqual([(f["thread"], f["by"]) for f in self.req(inbox + "/follows")["follows"]], [(root, "mentioned")])
        # Asking to follow what a mention followed keeps how it is; unfollow
        # stops new replies, and a later mention follows it again.
        self.assertEqual(self.req(inbox + "/follow", {"thread": root})["follow"]["by"], "mentioned")
        self.assertEqual(self.req(inbox + "/unfollow", {"thread": root}), {"unfollowed": True})
        self.assertEqual(self.req(inbox + "/unfollow", {"thread": root}), {"unfollowed": False})
        self.switch(owner)
        self.req(posts, {"re": root, "text": "for nobody now"})
        self.switch(member)
        self.assertEqual(self.req(inbox)["items"][0]["unread"], 2)
        self.assertEqual(self.req(inbox + "/follows")["follows"], [])
        self.switch(owner)
        self.req(posts, {"re": root, "text": f"@[{mid}] actually yes"})
        self.req(posts, {"re": root, "text": "thanks"})
        self.switch(member)
        self.assertEqual(self.req(inbox)["items"][0]["unread"], 4)
        # Own post follows thread as posted and reads own item up to it.
        self.req(posts, {"re": root, "text": "on it"})
        self.assertEqual([(f["thread"], f["by"]) for f in self.req(inbox + "/follows")["follows"]], [(root, "posted")])
        self.assertEqual(self.req(inbox)["items"][0]["unread"], 0)
        # Followed channel and subtree: one item per thread, nothing beside;
        # the channel's pre-existing thread replies arrive too.
        self.req(inbox + "/follow", {"channel": "www/"})
        self.switch(owner)
        top = self.req(posts, {"channel": "www", "text": "top"})["message"]["id"]
        self.req(posts, {"re": top, "text": "channel reply"})
        under = self.req(posts, {"channel": "www/prod", "text": "under"})["message"]["id"]
        self.req(posts, {"channel": "www-next", "text": "beside"})
        self.switch(member)
        got = {x[0]: x for x in self.board_glance(member)}
        self.assertIn(top, got); self.assertIn(under, got); self.assertNotIn("www-next", str(got))
        self.assertEqual(got[top][3], 2)
        # Own writes never reach the writer, even in a followed channel or
        # mentioning themselves; a deleted mention/edit/reaction/label adds nothing.
        self.req(inbox + "/follow", {"channel": "ops"})
        mine = self.req(posts, {"channel": "ops", "text": f"mine @[{mid}]"})["message"]["id"]
        self.req(posts, {"re": mine, "text": "reply to myself"})
        self.switch(owner)
        touched = self.req(posts, {"channel": "dev", "text": "the fix is up"})["message"]["id"]
        self.req(posts + "/" + touched + "/reactions", {"emoji": "thumbs_up"})
        self.req(posts + "/" + touched + "/labels", {"set": {"state": "seen"}})
        edited = self.req(posts, {"channel": "dev", "text": "mine"})["message"]["id"]
        self.req(posts + "/" + edited + "/edit", {"text": f"now @[{mid}]"})
        self.req(posts + "/" + edited + "/delete", {})
        self.switch(member)
        self.assertEqual([x[0] for x in self.board_glance(member) if x[0] in (mine, edited)], [])
        # Invalid mention names do not stop later delivery; a note still arrives.
        self.switch(owner)
        self.req(posts, {"channel": "dev", "text": "@[__proto__] @[constructor] @[x" + "x" * 300 + "]"})
        note = self.req(posts, {"channel": "www", "text": f"notes @[{mid}]"})["message"]["id"]
        self.switch(member)
        got = next(i for i in self.req(inbox)["items"] if i["thread"] == note)
        self.assertIn("mention", got["reasons"])

    def test_board_inbox_left_thread_and_subtree(self):
        # inbox.test.ts:107,136
        channels = self.route("/channels"); posts = self.route("/messages"); inbox = self.route("/me/inbox")
        for path in ["www", "www/production", "dev"]:
            self.channel(path)
        member = self.member(); self.switch(member)
        self.req(inbox + "/follow", {"channel": "www/"})
        self.switch(self.owner)
        root = self.req(posts, {"channel": "www/production", "text": "the build is red"})["message"]["id"]
        self.switch(member)
        self.assertEqual(len(self.board_glance(member)), 1)
        self.assertEqual(self.req(inbox + "/unfollow", {"thread": root}), {"unfollowed": True})
        self.switch(self.owner)
        self.req(posts, {"re": root, "text": "green again"})
        self.switch(member)
        self.assertEqual(self.req(inbox)["items"][0]["unread"], 1)
        # Thread left before its channel is followed stays quiet; asking is a way back in.
        self.switch(self.owner)
        early = self.req(posts, {"channel": "dev", "text": "early"})["message"]["id"]
        self.switch(member)
        self.assertEqual(self.req(inbox + "/unfollow", {"thread": early}), {"unfollowed": True})
        self.req(inbox + "/follow", {"channel": "dev"})
        self.switch(self.owner)
        self.req(posts, {"re": early, "text": "anyone?"})
        self.switch(member)
        self.assertEqual([x[0] for x in self.board_glance(member)], [root])
        self.assertEqual(self.req(inbox + "/follow", {"thread": early})["follow"]["by"], "asked")
        self.switch(self.owner)
        self.req(posts, {"re": early, "text": "still nobody?"})
        self.switch(member)
        self.assertEqual(self.board_glance(member)[0][2:4], (["thread", "channel"], 1))

    def test_board_inbox_unreadable_restore_and_pass_over(self):
        # inbox.test.ts:157,178,204,413,538; restricted-channel equivalent of
        # the read-time grant cases, plus no delivery for posts while out.
        channels = self.route("/channels"); posts = self.route("/messages"); inbox = self.route("/me/inbox")
        for path in ["secret", "secret2"]:
            self.channel(path)
        member = self.member(); mid = member[2]; owner = self.owner
        ch = self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?", (self.ws, "secret"))[0][0]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?", (self.ws, ch))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, owner[2]))
        # First inbox read while inaccessible sees nothing and passes over the hidden mention.
        self.switch(member); self.assertEqual(self.req(inbox)["items"], [])
        self.switch(owner)
        hidden = self.req(posts, {"channel": "secret", "text": f"@[{mid}] one"})["message"]["id"]
        self.req(posts, {"re": hidden, "text": "two"})
        self.switch(member)
        self.assertEqual(self.req(inbox)["items"], [])
        self.assertEqual(self.req(inbox + "/follows")["follows"], [])
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch, mid))
        self.assertEqual(self.req(inbox)["items"], [])
        self.assertEqual(self.req(inbox + "/follows")["follows"], [])
        self.switch(owner)
        four = self.req(posts, {"re": hidden, "text": f"@[{mid}] four"})["message"]["id"]
        five = self.req(posts, {"re": hidden, "text": "five"})["message"]["id"]
        self.switch(member)
        items = self.req(inbox)["items"]
        self.assertEqual((items[0]["thread"], items[0]["reasons"], items[0]["unread"], items[0]["last"]["id"]), (hidden, ["mention", "thread"], 2, five))
        self.assertEqual([(f["thread"], f["by"]) for f in self.req(inbox + "/follows")["follows"]], [(hidden, "mentioned")])
        # A followed thread hidden while out: read while out passes the reply
        # over and keeps the follow; restore lets later posts arrive again.
        ch2 = self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?", (self.ws, "secret2"))[0][0]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?", (self.ws, ch2))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch2, owner[2]))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch2, mid))
        self.switch(owner)
        root2 = self.req(posts, {"channel": "secret2", "text": "a thread"})["message"]["id"]
        self.switch(member)
        self.req(inbox + "/follow", {"thread": root2})
        self.sql("DELETE FROM channel_access WHERE workspace_id=? AND channel_id=? AND actor_id=?", (self.ws, ch2, mid))
        self.switch(owner)
        self.req(posts, {"re": root2, "text": "while out"})
        self.switch(member)
        self.assertNotIn(root2, [i["thread"] for i in self.req(inbox)["items"]])
        self.assertNotIn(root2, [f.get("thread") for f in self.req(inbox + "/follows")["follows"]])
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch2, mid))
        self.assertNotIn(root2, [i["thread"] for i in self.req(inbox)["items"]])
        self.assertIn((root2, "asked"), [(f.get("thread"), f["by"]) for f in self.req(inbox + "/follows")["follows"]])
        self.switch(owner)
        self.req(posts, {"re": root2, "text": f"@[{mid}] back"})
        self.switch(member)
        got = next(i for i in self.req(inbox)["items"] if i["thread"] == root2)
        self.assertEqual((got["reasons"], got["unread"]), (["mention", "thread"], 1))
        # Kept out and let back in between two requests misses nothing: a
        # thread followed before access was lost is still followed, and its
        # unseen reply arrives with the next request after access returns.
        self.switch(owner)
        root3 = self.req(posts, {"channel": "secret2", "text": "another thread"})["message"]["id"]
        self.switch(member)
        self.req(inbox + "/follow", {"thread": root3})
        self.sql("DELETE FROM channel_access WHERE workspace_id=? AND channel_id=? AND actor_id=?", (self.ws, ch2, mid))
        self.switch(owner)
        self.req(posts, {"re": root3, "text": "written while out, never looked at"})
        self.sql("INSERT INTO channel_access VALUES(?,?,?)", (self.ws, ch2, mid))
        self.switch(member)
        got = next(i for i in self.req(inbox)["items"] if i["thread"] == root3)
        self.assertEqual((got["reasons"], got["unread"]), (["thread"], 1))

    def test_board_inbox_snooze_read_unread_and_events(self):
        # inbox.test.ts:1074,1096,1108,1124,1187,1209,1255,1280,1318,1336,1461,1478
        channels = self.route("/channels"); posts = self.route("/messages"); inbox = self.route("/me/inbox"); events = inbox + "/events"
        self.channel("dev")
        member = self.member(); mid = member[2]; owner = self.owner
        self.switch(owner)
        root = self.req(posts, {"channel": "dev", "text": f"@[{mid}] one"})["message"]["id"]
        two = self.req(posts, {"re": root, "text": "two"})["message"]["id"]
        three = self.req(posts, {"re": root, "text": f"three @[{mid}]"})["message"]["id"]
        self.switch(member)
        self.assertEqual(self.board_glance(member), [(root, None, ["mention", "thread"], 3, None)])
        self.assertEqual(self.req(inbox)["unread"], 1)
        # Mark whole item read; unread/read filters and contradictory flags.
        marked = self.req(inbox + "/read", {"id": root})["item"]
        self.assertEqual(marked["unread"], 0)
        self.assertEqual(self.board_glance(member, "?unread=true"), [])
        self.assertEqual([x[0] for x in self.board_glance(member, "?read=true")], [root])
        self.error(inbox + "?read=true&unread=true", 400, "invalid_request")
        # Unread from a message on: what others wrote from there; read up to a message.
        marked = self.req(inbox + "/read", {"id": two, "unread": True})["item"]
        self.assertEqual((marked["unread"], marked["unreadFrom"]), (2, two))
        marked = self.req(inbox + "/read", {"id": two})["item"]
        self.assertEqual((marked["unread"], marked["unreadFrom"]), (1, three))
        # A removal is not an unfollow: the next reply brings the item back.
        self.assertEqual(self.req(inbox + "/remove", {"id": root}), {"removed": True})
        self.assertEqual(self.req(inbox + "/remove", {"id": root}), {"removed": False})
        self.switch(owner)
        self.req(posts, {"re": root, "text": "one more thing"})
        self.switch(member)
        self.assertEqual(self.board_glance(member)[0][2:4], (["thread"], 1))
        # Snooze hides out of list and count; arrival wakes; far future accepted; past refused.
        until = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1100)).strftime("%Y-%m-%dT%H:%M:%SZ")
        sn = self.req(inbox + "/snooze", {"id": root, "until": until})["item"]
        self.assertEqual(sn["snoozed"], until[:-1]+".000Z")
        self.assertEqual(self.req(inbox)["items"], [])
        self.assertEqual(self.req(inbox)["unread"], 0)
        self.error(inbox + "/snooze", 400, "invalid_request", {"id": root, "until": "2020-01-01T00:00:00Z"})
        self.switch(owner)
        self.req(posts, {"re": root, "text": f"@[{mid}] wakes it"})
        self.switch(member)
        awake = self.req(inbox)["items"][0]
        self.assertEqual((awake["snoozed"], awake["unread"]), (None, 2))
        # Events: arrival survives a read; removal reported with version; added says added.
        start = self.req(inbox)["cursor"]
        self.switch(owner)
        other = self.req(posts, {"channel": "dev", "text": f"@[{mid}] another"})["message"]["id"]
        self.switch(member)
        arrived = self.req(events + "?after=" + quote(start))
        self.assertEqual(len(arrived["events"]), 1)
        self.assertEqual((arrived["events"][0]["change"], arrived["events"][0]["item"]["thread"], arrived["events"][0]["item"]["unread"]), ("arrived", other, 1))
        self.req(inbox + "/read", {"id": other})
        after_read = self.req(events + "?after=" + quote(start))["events"][0]
        self.assertEqual((after_read["change"], after_read["item"]["thread"], after_read["item"]["unread"]), ("arrived", other, 0))
        after = self.req(events + "?after=" + quote(arrived["cursor"]))
        self.assertEqual((after["events"][0]["change"], after["events"][0]["item"]["version"]), ("read", self.req(inbox)["items"][0]["version"]))
        before_add = self.req(inbox)["cursor"]
        plain = None
        self.switch(owner)
        plain = self.req(posts, {"channel": "dev", "text": "not in inbox"})["message"]["id"]
        self.switch(member)
        added = self.req(inbox, {"id": plain})["item"]
        self.assertEqual((added["reasons"], added["unread"], added["last"]["id"]), (["added"], 1, plain))
        added_events = self.req(events + "?after=" + quote(before_add))["events"]
        self.assertEqual([e["change"] for e in added_events], ["added"])
        removed_cursor = self.req(inbox)["cursor"]
        self.assertEqual(self.req(inbox + "/remove", {"id": plain}), {"removed": True})
        gone = self.req(events + "?after=" + quote(removed_cursor))["events"][0]
        self.assertEqual((gone["type"], gone["thread"]), ("inbox.removed", plain))
        self.assertGreater(gone["version"], added["version"])
        # An explicit add of a reply is its own item, last = that reply; adding
        # the thread is a second item; adding follows nothing.
        self.switch(owner)
        thread = self.req(posts, {"channel": "dev", "text": "manual thread"})["message"]["id"]
        rep = self.req(posts, {"re": thread, "text": "its reply"})["message"]["id"]
        self.switch(member)
        self.assertEqual(self.req(inbox, {"id": thread})["item"]["last"]["id"], rep)
        alone = self.req(inbox, {"id": rep})["item"]
        self.assertEqual((alone["thread"], alone["message"], alone["last"]["id"]), (thread, rep, rep))
        self.assertEqual(len([i for i in self.req(inbox)["items"] if i["thread"] == thread]), 2)
        self.assertNotIn(thread, [f.get("thread") for f in self.req(inbox + "/follows")["follows"]])
        self.req(inbox + "/remove", {"id": rep})
        self.assertEqual([i["message"] for i in self.req(inbox)["items"] if i["thread"] == thread], [None])
        # Label filter on the root and multiple labels AND.
        self.switch(owner)
        a = self.req(posts, {"channel": "dev", "text": f"@[{mid}] labelled", "labels": {"kind": "bug", "area": "ui"}})["message"]["id"]
        b = self.req(posts, {"channel": "dev", "text": f"@[{mid}] other", "labels": {"kind": "bug", "area": "api"}})["message"]["id"]
        self.switch(member)
        self.assertEqual({i["thread"] for i in self.req(inbox + "?label=kind%3Dbug")["items"]}, {a, b})
        self.assertEqual([i["thread"] for i in self.req(inbox + "?label=kind%3Dbug&label=area%3Dui")["items"]], [a])
        # Page order: latest changed first, older cursor steps back.
        first = self.req(inbox + "?limit=2")
        self.assertEqual(len(first["items"]), 2); self.assertTrue(first["older"])
        second = self.req(inbox + "?limit=2&before=" + quote(first["older"]))
        self.assertEqual(len(second["items"]), 2)
        # Naming an item: a reply names its thread's item, absent message 404.
        self.assertEqual(self.req(inbox + "/read", {"id": two})["item"]["thread"], root)
        self.error(inbox + "/read", 404, "not_in_inbox", {"id": plain})
        self.assertEqual(self.req(inbox + "/remove", {"id": plain}), {"removed": False})
        self.error(inbox + "/read", 404, "message_not_found", {"id": "999"})

    def test_board_inbox_follows_and_rename(self):
        # inbox.test.ts:1124,1388,1421,1453,1658,1667,1679,1691
        channels = self.route("/channels"); posts = self.route("/messages"); inbox = self.route("/me/inbox")
        for path in ["dev", "ops", "www", "ada/notes"]:
            self.channel(path)
        member = self.member(); mid = member[2]; self.switch(member)
        for bad in ["*", "Dev"]:
            self.error(inbox + "/follow", 400, "invalid_request", {"channel": bad})
        self.req(inbox + "/follow", {"channel": "www/"})
        self.req(inbox + "/follow", {"channel": "ops"})
        self.switch(self.owner)
        posted = self.req(posts, {"channel": "dev", "text": "posted in"})["message"]["id"]
        asked = self.req(posts, {"channel": "dev", "text": "asked"})["message"]["id"]
        left = self.req(posts, {"channel": "dev", "text": "left"})["message"]["id"]
        self.switch(member)
        self.req(posts, {"re": posted, "text": "here"})
        self.req(inbox + "/follow", {"thread": asked})
        self.req(posts, {"re": left, "text": "here too"})
        self.req(inbox + "/unfollow", {"thread": left})
        self.switch(self.owner)
        named = self.req(posts, {"channel": "dev", "text": f"named @[{mid}]"})["message"]["id"]
        self.req(posts, {"re": asked, "text": "for whoever follows"})
        self.req(posts, {"re": left, "text": "for nobody"})
        self.switch(member)
        self.assertEqual(self.req(inbox + "/follow", {"thread": posted})["follow"]["by"], "posted")
        self.assertEqual(self.req(inbox + "/follow", {"channel": "ops"})["follow"]["by"], "asked")
        follows = self.req(inbox + "/follows")["follows"]
        self.assertEqual([(f.get("channel"), f.get("thread"), f["by"]) for f in follows], [
            ("ops", None, "asked"), ("www/", None, "asked"), (None, named, "mentioned"), (None, asked, "asked"), (None, posted, "posted")])
        self.assertEqual([(f.get("channel"), f.get("thread")) for f in self.req(inbox + "/follows?channel=ops")["follows"]], [("ops", None)])
        got = {x[0]: x for x in self.board_glance(member)}
        self.assertEqual(got[asked][2:4], (["thread"], 1))
        self.assertEqual(got[named][2:4], (["mention"], 1))
        self.assertNotIn(left, got)
        # Unfollowing a channel stops it but leaves threads posted in.
        self.switch(self.owner)
        work = self.req(posts, {"channel": "ops", "text": "work thread"})["message"]["id"]
        self.switch(member)
        self.req(posts, {"re": work, "text": "mine"})
        self.assertEqual(self.req(inbox + "/unfollow", {"channel": "ops"}), {"unfollowed": True})
        self.assertEqual(self.req(inbox + "/unfollow", {"channel": "ops"}), {"unfollowed": False})
        self.switch(self.owner)
        outside = self.req(posts, {"channel": "ops", "text": "after channel unfollow"})["message"]["id"]
        self.req(posts, {"re": work, "text": "thread still followed"})
        self.switch(member)
        got = {x[0]: x for x in self.board_glance(member)}
        self.assertIn(work, got); self.assertNotIn(outside, got)
        # Renaming a channel keeps items under its new path; a mention written
        # before the rename reads under the new path; channel follow stays on
        # the path name, not the renamed channel.
        self.req(inbox + "/follow", {"channel": "ada/notes"})
        self.switch(self.owner)
        before = self.req(posts, {"channel": "ada/notes", "text": f"@[{mid}] the plan"})["message"]["id"]
        self.req(channels + "/rename", {"from": "ada/notes", "to": "channels/notes"})
        self.req(posts, {"channel": "channels/notes", "text": "in renamed"})
        new_at_old = self.req(posts, {"channel": "ada/notes", "text": "new at old path"})["message"]["id"]
        self.switch(member)
        item = next(i for i in self.req(inbox)["items"] if i["thread"] == before)
        self.assertEqual((item["first"]["channel"], item["last"]["channel"]), ("channels/notes", "channels/notes"))
        threads = [i["thread"] for i in self.req(inbox)["items"]]
        self.assertIn(new_at_old, threads)
        self.assertIn("ada/notes", [f.get("channel") for f in self.req(inbox + "/follows")["follows"]])

    def test_board_inbox_task_news_adapted_recipient(self):
        # inbox.test.ts:590,604,622,648,656,681,697,727,762,783,795 (recipient
        # actor is the invited member instead of a profile, and assignment uses /tasks).
        channels = self.route("/channels"); posts = self.route("/messages"); inbox = self.route("/me/inbox"); tasks = self.route("/tasks")
        self.channel("work")
        member = self.member(); mid = member[2]; owner = self.owner
        self.switch(owner)
        made = self.req(tasks, {"channel": "work", "text": "fix CVE-123", "for": mid})
        tid = made["task"]["id"]
        self.switch(member)
        page = self.req(inbox)
        self.assertEqual(page["unread"], 1)
        item = page["items"][0]
        self.assertEqual((item["thread"], item["reasons"], item["unread"], item["unreadFrom"], item["unreadTask"]), (tid, ["task"], 0, None, "assigned"))
        self.assertEqual(item["first"]["task"]["for"], mid)
        self.assertEqual([i["thread"] for i in self.req(inbox + "?unread=true")["items"]], [tid])
        self.assertEqual(self.req(inbox + "?read=true")["items"], [])
        self.switch(owner)
        page = self.req(inbox); self.assertEqual(page["items"], [])
        # A thread that was there can be made a task for the recipient, with nothing posted.
        root = self.req(posts, {"channel": "work", "text": "existing thread"})["message"]["id"]
        self.req(tasks, {"re": root, "for": mid})
        self.switch(member)
        item = next(i for i in self.req(inbox)["items"] if i["thread"] == root)
        self.assertEqual((item["reasons"], item["unreadTask"], item["unreadFrom"]), (["task"], "assigned", None))
        self.req(inbox + "/read", {"id": root})
        # Self-assignment is silent.
        self.switch(member)
        own = self.req(tasks, {"channel": "work", "text": "self task", "for": mid})["task"]["id"]
        # member role may not create task? if ok, own task adds no news.
        self.assertNotIn(own, [i["thread"] for i in self.req(inbox)["items"] if i["unreadTask"]])
        # A second task assigned later arrives; back to pool keeps unread news.
        self.switch(owner)
        later = self.req(tasks, {"channel": "work", "text": "later task"})["task"]["id"]
        self.req(tasks + "/" + later + "/assign", {"for": mid})
        self.switch(member)
        self.assertIn(later, [i["thread"] for i in self.req(inbox)["items"] if i["unreadTask"] == "assigned"])
        self.switch(owner)
        self.req(tasks + "/" + later + "/assign", {"for": None})
        self.switch(member)
        self.assertIn(later, [i["thread"] for i in self.req(inbox)["items"] if i["unreadTask"] == "assigned"])
        # Waiting task turns ready on another's completion: assignee and maker follower hear ready.
        self.switch(owner)
        fix = self.req(tasks, {"channel": "work", "text": "dependency only"})["task"]["id"]
        review = self.req(tasks, {"channel": "work", "text": "review the fix", "needs": [fix], "for": mid})["task"]["id"]
        self.switch(member)
        self.req(inbox + "/read", {"id": review})
        self.switch(owner)
        claim = self.req(tasks + "/" + fix + "/claim", {"lease": 60})
        self.req(tasks + "/" + fix + "/complete", {"epoch": claim["claim"]["epoch"], "token": claim["claim"]["token"]})
        self.switch(member)
        item = next(i for i in self.req(inbox)["items"] if i["thread"] == review)
        self.assertEqual((item["unreadTask"], item["first"]["task"]["state"]), ("ready", "ready"))
        # Maker follows its posted root and also hears ready.
        self.switch(owner)
        item = next(i for i in self.req(inbox)["items"] if i["thread"] == review)
        self.assertEqual((item["reasons"], item["unreadTask"]), (["thread"], "ready"))
        # Read as its item is: mark reply in task thread updates n/read; own reply clears news.
        self.switch(owner)
        rep = self.req(posts, {"re": review, "text": "which branch?"})["message"]["id"]
        self.switch(member)
        self.req(inbox + "/read", {"id": review})
        self.switch(owner)
        self.req(tasks + "/" + review + "/assign", {"for": None})
        self.req(tasks + "/" + review + "/assign", {"for": mid})
        self.switch(member)
        item = self.req(inbox + "/read", {"id": rep})["item"]
        self.assertEqual((item["unread"], item["unreadTask"]), (0, "assigned"))
        item = self.req(inbox + "/read", {"id": review})["item"]
        self.assertEqual(item["unreadTask"], None)
        # Own reply clears the task news with the item.
        self.req(posts, {"re": review, "text": "on it"})
        got = next(i for i in self.req(inbox)["items"] if i["thread"] == review)
        self.assertEqual((got["unread"], got["unreadTask"]), (0, None))
        # Label filters find items by their thread root's board.task label.
        self.switch(owner)
        held_task = self.req(tasks, {"channel": "work", "text": "held task", "for": mid})["task"]
        self.req(tasks + "/" + held_task["id"] + "/block", {"reason": "which branch?"})
        self.switch(member)
        got = [i["thread"] for i in self.req(inbox + "?label=board.task%3Dblocked")["items"]]
        self.assertEqual(got, [held_task["id"]])
        self.req(inbox + "/read", {"id": held_task["id"]})
        self.req(inbox + "/remove", {"id": held_task["id"]})
        # Snoozed and removed task news return when ready arrives.
        self.switch(owner)
        fix2 = self.req(tasks, {"channel": "work", "text": "another dependency"})["task"]["id"]
        review2 = self.req(tasks, {"channel": "work", "text": "review again", "needs": [fix2], "for": mid})["task"]["id"]
        self.switch(member)
        hist = self.req(inbox)["items"]
        self.assertIn(review2, [i["thread"] for i in hist])
        future = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.req(inbox + "/snooze", {"id": review2, "until": future})
        self.assertEqual(self.req(inbox + "/remove", {"id": review2}), {"removed": True})
        self.switch(owner)
        claim2 = self.req(tasks + "/" + fix2 + "/claim", {"lease": 60})
        self.req(tasks + "/" + fix2 + "/complete", {"epoch": claim2["claim"]["epoch"], "token": claim2["claim"]["token"]})
        self.switch(member)
        item = next(i for i in self.req(inbox)["items"] if i["thread"] == review2)
        self.assertEqual((item["unreadTask"], item["snoozed"]), ("ready", None))
        # Ready news is evaluated for who it was assigned to when it turned
        # ready even if it is back in the pool before the reader looks.
        self.switch(owner)
        fix3 = self.req(tasks, {"channel": "work", "text": "dep 3"})["task"]["id"]
        review3 = self.req(tasks, {"channel": "work", "text": "review 3", "needs": [fix3], "for": mid})["task"]["id"]
        self.switch(member)
        self.req(inbox + "/read", {"id": review3})
        self.switch(owner)
        claim3 = self.req(tasks + "/" + fix3 + "/claim", {"lease": 60})
        self.req(tasks + "/" + fix3 + "/complete", {"epoch": claim3["claim"]["epoch"], "token": claim3["claim"]["token"]})
        self.req(tasks + "/" + review3 + "/assign", {"for": None})
        self.switch(member)
        item = next(i for i in self.req(inbox)["items"] if i["thread"] == review3)
        self.assertEqual(item["unreadTask"], "ready")
        self.req(inbox + "/read", {"id": review3})
        # A thread its reader left stays quiet when ready, though its channel is followed.
        self.switch(member)
        self.req(inbox + "/follow", {"channel": "work"})
        self.switch(owner)
        fix4 = self.req(tasks, {"channel": "work", "text": "dep 4"})["task"]["id"]
        review4 = self.req(tasks, {"channel": "work", "text": "review 4", "needs": [fix4]})["task"]["id"]
        self.switch(member)
        self.assertIn(review4, [i["thread"] for i in self.req(inbox)["items"]])
        self.req(inbox + "/read", {"id": review4})
        self.assertEqual(self.req(inbox + "/unfollow", {"thread": review4}), {"unfollowed": True})
        self.switch(owner)
        claim4 = self.req(tasks + "/" + fix4 + "/claim", {"lease": 60})
        self.req(tasks + "/" + fix4 + "/complete", {"epoch": claim4["claim"]["epoch"], "token": claim4["claim"]["token"]})
        self.switch(member)
        item = next(i for i in self.req(inbox)["items"] if i["thread"] == review4)
        self.assertIsNone(item["unreadTask"])
        # A task that is already ready in the write that made it tells its maker nothing.
        self.switch(owner)
        done = self.req(tasks, {"channel": "work", "text": "already done"})["task"]["id"]
        close = self.req(tasks + "/" + done + "/claim", {"lease": 60})
        self.req(tasks + "/" + done + "/complete", {"epoch": close["claim"]["epoch"], "token": close["claim"]["token"]})
        made_ready = self.req(tasks, {"channel": "work", "text": "made ready", "needs": [done]})["task"]["id"]
        self.assertNotIn(made_ready, [i["thread"] for i in self.req(inbox)["items"]])


    def test_intake2b_human_profile_parked_and_not_inactive(self):
        # Human profiles are the person's own actor+path; a hidden arrival is
        # parked for an active member's profile (the 315f27c regression
        # rejected human principals), but not when the user, membership or
        # human actor is inactive.
        posts=self.route("/messages");inbox=self.route("/me/inbox")
        owner=self.owner
        self.channel("secret")
        ch=self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?",(self.ws,"secret"))[0][0]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(self.ws,ch))
        member=self.member();mid=member[2]
        uid=self.sql("SELECT users.user_id FROM users JOIN actors ON actors.user_id=users.user_id WHERE actors.actor_id=?",(mid,))[0][0]
        self.bulk_execute([
            ("INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)",(self.ws,ch,owner[2])),
            ("INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)",(self.ws,ch,mid)),
        ])
        hdr="x-board-profile: Watcher\r\n";prof=mid+"+watcher"
        self.switch(owner)
        root=self.req(posts,{"channel":"secret","text":"profile root"})["message"]["id"]
        self.switch(member)
        self.req(inbox+"/follow",{"thread":root},extra=hdr)
        self.assertEqual(len(self.sql("SELECT 1 FROM workspace_profiles WHERE workspace_id=? AND actor_id=?",(self.ws,prof))),1)
        self.sql("DELETE FROM channel_access WHERE workspace_id=? AND channel_id=? AND actor_id=?",(self.ws,ch,mid))
        self.switch(owner)
        hidden_reply=self.req(posts,{"re":root,"text":"hidden profile reply"})["message"]["id"]
        hidden_mention=self.req(posts,{"channel":"secret","text":f"@[{prof}] hidden profile mention"})
        self.assertGreaterEqual(self.pending_count(prof),1)
        self.sql("INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)",(self.ws,ch,mid))
        self.switch(member)
        page=self.req(inbox,extra=hdr)
        roots=[i["thread"] for i in page["items"]]
        self.assertIn(root,roots)
        self.assertIn(hidden_mention["message"]["id"],roots)
        # Same profile, but inactive user/membership/human actor must not park.
        for cond in ("user","membership","human"):
            cpath=f"sec-{cond}"
            self.switch(owner);self.channel(cpath)
            cid=self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?",(self.ws,cpath))[0][0]
            self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(self.ws,cid))
            self.bulk_execute([
                ("INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)",(self.ws,cid,owner[2])),
                ("INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)",(self.ws,cid,mid)),
            ])
            self.switch(owner)
            r=self.req(posts,{"channel":cpath,"text":f"root {cond}"})["message"]["id"]
            self.switch(member)
            self.req(inbox+"/follow",{"thread":r},extra=hdr)
            self.sql("DELETE FROM channel_access WHERE workspace_id=? AND channel_id=? AND actor_id=?",(self.ws,cid,mid))
            if cond=="user": self.sql("UPDATE users SET active=? WHERE user_id=?",(False,uid))
            elif cond=="membership": self.sql("UPDATE memberships SET active=? WHERE workspace_id=? AND user_id=?",(False,self.ws,uid))
            else: self.sql("UPDATE actors SET active=? WHERE actor_id=?",(False,mid))
            self.switch(owner)
            mroot=self.req(posts,{"channel":cpath,"text":f"@[{prof}] hidden {cond}"})["message"]["id"]
            self.req(posts,{"re":r,"text":f"hidden reply {cond}"})
            self.assertEqual(self.pending_count(prof),0,(cond,self.pending_count(prof)))
            if cond=="user": self.sql("UPDATE users SET active=? WHERE user_id=?",(True,uid))
            elif cond=="membership": self.sql("UPDATE memberships SET active=? WHERE workspace_id=? AND user_id=?",(True,self.ws,uid))
            else: self.sql("UPDATE actors SET active=? WHERE actor_id=?",(True,mid))
            self.sql("INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)",(self.ws,cid,mid))
            self.switch(member)
            after=self.req(inbox,extra=hdr)
            seen={i["thread"] for i in after["items"]}
            self.assertNotIn(r,seen,cond);self.assertNotIn(mroot,seen,cond)

    def test_intake2b_app_actor_and_profile_parked_on_revoked_or_expired_delegation(self):
        # Board 4909290067f3c647939959e795be4f6fce93d401
        # test/inbox.test.ts:204-225 and :265-291: the reader's future grant
        # is checked when they ask; while no grant is active the principal
        # still exists, so hidden thread/mention arrivals are kept and found
        # again after a grant is restored. All delegation rows of an app are
        # revoked or expired here, and parking still occurs because the
        # active actor/client/owner workspace binding remains.
        posts=self.route("/messages");inbox=self.route("/me/inbox")
        owner=self.owner
        self.channel("secret")
        for mode in ("revoked","expired"):
            reader=self.make_reader("agent");prof=self.add_app_profile(reader["actor"])
            self.switch(owner)
            root_a=self.req(posts,{"channel":"secret","text":f"{mode} app root"})["message"]["id"]
            root_p=self.req(posts,{"channel":"secret","text":f"{mode} profile root"})["message"]["id"]
            self.follow_thread(reader["actor"],root_a);self.follow_thread(prof,root_p)
            if mode=="revoked":
                self.sql("UPDATE delegations SET revoked_ms=? WHERE workspace_id=? AND grant_id=?",(int(time.time()*1000),self.ws,reader["grant"]))
            else:
                self.sql("UPDATE delegations SET expires_ms=? WHERE workspace_id=? AND grant_id=?",(1,self.ws,reader["grant"]))
            self.switch(owner)
            self.req(posts,{"re":root_a,"text":"hidden app reply"})
            mention_a=self.req(posts,{"channel":"secret","text":f"@[{reader['actor']}] hidden app mention"})["message"]["id"]
            self.req(posts,{"re":root_p,"text":"hidden profile reply"})
            mention_p=self.req(posts,{"channel":"secret","text":f"@[{prof}] hidden profile mention"})["message"]["id"]
            self.assertGreaterEqual(self.pending_count(reader["actor"]),2,(mode,self.pending_count(reader["actor"])))
            self.assertGreaterEqual(self.pending_count(prof),2,(mode,self.pending_count(prof)))
            if mode=="revoked":
                self.sql("UPDATE delegations SET revoked_ms=NULL WHERE workspace_id=? AND grant_id=?",(self.ws,reader["grant"]))
            else:
                self.sql("UPDATE delegations SET expires_ms=? WHERE workspace_id=? AND grant_id=?",(int(time.time()*1000)+3600000,self.ws,reader["grant"]))
            raw=self.call("inbox_page",workspace=self.ws,token=reader["token"],audience=reader["audience"],limit=50,prepare=True)
            self.assertEqual(raw["status"],200,raw)
            roots={i["root"] for i in json.loads(raw["body"])["items"]}
            self.assertIn(root_a,roots);self.assertIn(mention_a,roots)
            rawp=self.call("inbox_page",workspace=self.ws,token=reader["token"],audience=reader["audience"],limit=50,profile="Watcher",prepare=True)
            self.assertEqual(rawp["status"],200,rawp)
            roots_p={i["root"] for i in json.loads(rawp["body"])["items"]}
            self.assertIn(root_p,roots_p);self.assertIn(mention_p,roots_p)
            self.assertNotIn(root_a,roots_p);self.assertNotIn(mention_p,roots)

    def test_intake2b_app_actor_and_profile_not_parked_when_inactive(self):
        posts=self.route("/messages")
        owner=self.owner
        self.channel("inactive")
        owner_uid=self.sql("SELECT user_id FROM users LIMIT 1")[0][0]
        human_owner=self.sql("SELECT actor_id FROM actors WHERE user_id=? AND kind='human'",(owner_uid,))[0][0]
        for cond in ("actor","client","owner","service"):
            reader=self.make_reader("service") if cond=="service" else self.make_reader("agent",owner_user=owner_uid)
            prof=self.add_app_profile(reader["actor"])
            self.switch(owner)
            root_a=self.req(posts,{"channel":"inactive","text":f"{cond} app root"})["message"]["id"]
            root_p=self.req(posts,{"channel":"inactive","text":f"{cond} profile root"})["message"]["id"]
            self.follow_thread(reader["actor"],root_a);self.follow_thread(prof,root_p)
            poster=owner
            if cond=="actor":
                self.sql("UPDATE actors SET active=? WHERE actor_id=?",(False,reader["actor"]))
            elif cond=="client":
                self.bulk_execute([("INSERT INTO mcp_oauth_clients(client_id,actor_id,display_name,redirect_uris_json,scopes_json,active) VALUES(?,?,?,?,?,?)",("client_"+secrets.token_hex(8),reader["actor"],"Disabled","[]","[]",False))])
            elif cond=="owner":
                poster=self.member()
                self.sql("UPDATE actors SET active=? WHERE actor_id=?",(False,human_owner))
            else:
                self.sql("UPDATE service_identities SET active=? WHERE workspace_id=? AND actor_id=?",(False,self.ws,reader["actor"]))
            self.switch(poster)
            self.req(posts,{"re":root_a,"text":f"hidden {cond} app reply"})
            self.req(posts,{"channel":"inactive","text":f"@[{reader['actor']}] hidden {cond} app mention"})
            self.req(posts,{"re":root_p,"text":f"hidden {cond} profile reply"})
            self.req(posts,{"channel":"inactive","text":f"@[{prof}] hidden {cond} profile mention"})
            self.assertEqual(self.pending_count(reader["actor"]),0,(cond,"actor",self.pending_count(reader["actor"])))
            self.assertEqual(self.pending_count(prof),0,(cond,"profile",self.pending_count(prof)))
            if cond=="actor": self.sql("UPDATE actors SET active=? WHERE actor_id=?",(True,reader["actor"]))
            elif cond=="client": self.sql("DELETE FROM mcp_oauth_clients WHERE actor_id=?",(reader["actor"],))
            elif cond=="owner": self.sql("UPDATE actors SET active=? WHERE actor_id=?",(True,human_owner))
            else: self.sql("UPDATE service_identities SET active=? WHERE workspace_id=? AND actor_id=?",(True,self.ws,reader["actor"]))

    def test_intake2b_hidden_visibility_rechecked_on_read(self):
        # While a restricted channel is unreadable, hidden arrivals are not
        # shown and a read passes them over (no leak, no later resurrection);
        # after access returns, only newly written news arrives.
        posts=self.route("/messages")
        owner=self.owner
        self.channel("secret")
        ch=self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?",(self.ws,"secret"))[0][0]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(self.ws,ch))
        self.sql("INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)",(self.ws,ch,owner[2]))
        member=self.member();mid=member[2]
        member_uid=self.sql("SELECT user_id FROM actors WHERE actor_id=? AND kind='human'",(mid,))[0][0]
        self.switch(owner)
        reader=self.make_reader("agent",owner_user=member_uid)
        # Agent-owned-by-member: the member has no ACL on the restricted channel,
        # so the agent is hidden even though the workspace owner can post.
        root=self.req(posts,{"channel":"secret","text":"restricted root"})["message"]["id"]
        self.follow_thread(reader["actor"],root)
        hidden_reply=self.req(posts,{"re":root,"text":"restricted hidden reply"})
        hidden_mention=self.req(posts,{"channel":"secret","text":f"@[{reader['actor']}] restricted hidden mention"})["message"]["id"]
        self.assertEqual(set(hidden_reply),{"message"})
        self.assertGreaterEqual(self.pending_count(reader["actor"]),2)
        raw=self.call("inbox_page",workspace=self.ws,token=reader["token"],audience=reader["audience"],limit=50,prepare=True)
        self.assertEqual(raw["status"],200,raw)
        body=json.loads(raw["body"])
        self.assertEqual(body["items"],[]);self.assertEqual(body["unread"],0)
        self.assertEqual(self.pending_count(reader["actor"]),0)
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE kind='inbox.item' AND subject_id=?",(hidden_mention,))[0][0],0)
        # Add the ACL for the agent's owner human; old hidden arrivals remain passed over.
        self.sql("INSERT INTO channel_access(workspace_id,channel_id,actor_id) VALUES(?,?,?)",(self.ws,ch,mid))
        raw2=self.call("inbox_page",workspace=self.ws,token=reader["token"],audience=reader["audience"],limit=50,prepare=True)
        self.assertEqual(raw2["status"],200,raw2)
        body2=json.loads(raw2["body"])
        self.assertEqual(body2["items"],[]);self.assertEqual(body2["unread"],0)
        # A new reply after access returns arrives normally.
        self.switch(owner);new_reply=self.req(posts,{"re":root,"text":"after access"})
        raw3=self.call("inbox_page",workspace=self.ws,token=reader["token"],audience=reader["audience"],limit=50,prepare=True)
        self.assertEqual(raw3["status"],200,raw3)
        body3=json.loads(raw3["body"])
        self.assertEqual({i["root"] for i in body3["items"]},{root})
        self.assertNotIn(hidden_mention,{i["root"] for i in body3["items"]})
        self.assertGreaterEqual(body3["unread"],1)

if __name__=="__main__":unittest.main(verbosity=2)
