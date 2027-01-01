"""Intake inbox parity: follows/subtrees, filters, provenance and event coalescing."""
import base64, datetime, json, os, sqlite3, subprocess, sys, tempfile, unittest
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
    def req(self,target,body=None,**kwargs):
        r=self.raw(target,body,**kwargs);self.assertEqual(r["status"],200,r["body"][:300]);return json.loads(r["body"])
    def error(self,target,status,code,body=None,**kwargs):
        r=self.raw(target,body,**kwargs);self.assertEqual(r["status"],status,r["body"][:300]);self.assertEqual(json.loads(r["body"])["error"]["code"],code)
    def route(self,path):return self.base+path
    def sql(self,statement,params=()):
        with sqlite3.connect(self.db) as db:return db.execute(statement,params).fetchall()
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

    def test_follow_provenance_post_mention_and_paths(self):
        channels=self.route("/channels");posts=self.route("/messages");inbox=self.route("/me/inbox")
        owner=self.owner
        for path in ["general","other","tree","tree/sub","www","www/site"]:self.req(channels,{"path":path})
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

    def test_follows_page_channels_first_then_threads(self):
        channels=self.route("/channels");posts=self.route("/messages");inbox=self.route("/me/inbox")
        owner=self.owner
        for path in ["alpha","beta","beta/child"]:self.req(channels,{"path":path})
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

    def test_met_profile_and_ancestor_mentions_without_unseen_materialization(self):
        channels=self.route("/channels");posts=self.route("/messages");inbox=self.route("/me/inbox")
        owner_actor=self.owner[2]
        self.req(channels,{"path":"general"})
        # A profile's own first write introduces it and its ancestors, matching Board.
        self.sql("UPDATE actors SET handle='owner' WHERE actor_id=?",(owner_actor,))
        written=self.req(posts,{"channel":"general","text":"session started"},extra="x-board-profile: conformance/run\r\n")["message"]["id"]
        ancestor=owner_actor+"+conformance";nested=ancestor+"/run"
        self.assertEqual(self.sql("SELECT kind,handle,display_name,active FROM actors WHERE actor_id=?",(ancestor,)),
                         [("agent","owner/conformance","conformance",1)])
        self.assertEqual(self.sql("SELECT kind,handle,display_name,active FROM actors WHERE actor_id=?",(nested,)),
                         [("agent","owner/conformance/run","conformance",1)])
        self.assertEqual(sorted(r[0] for r in self.sql("SELECT actor_id FROM workspace_profiles WHERE workspace_id=?",(self.ws,))),
                         sorted([ancestor,nested]))
        # The ancestor was never written as, but its handle and exact ID settle now.
        both=self.req(posts,{"channel":"general",
            "text":f"hello @owner; ping @owner/conformance, @owner/conformance/run, @[{ancestor}] and @[{nested}]"})
        # The human and both met profile handles canonicalize, as do exact IDs.
        text=self.sql("SELECT text FROM messages WHERE message_id=?",(both["message"]["id"],))[0][0]
        self.assertEqual(text,f"hello @[{owner_actor}]; ping @[{ancestor}], @[{nested}], @[{ancestor}] and @[{nested}]")
        mention_thread=self.sql("SELECT thread_id FROM messages WHERE message_id=?",(both["message"]["id"],))[0][0]
        for actor in (ancestor,nested):
            rows=self.sql("SELECT reasons_json,unread_count,unread_from FROM inbox WHERE workspace_id=? AND actor_id=? AND item_id=?",(self.ws,actor,both["message"]["id"]))
            self.assertEqual(rows,[('["mention"]',1,both["message"]["id"])])
            follows=self.sql("SELECT how,excluded FROM follows WHERE workspace_id=? AND actor_id=? AND target_type='thread' AND target_id=?",(self.ws,actor,mention_thread))
            self.assertEqual(follows,[("mentioned",0)])
        # Naming the nested profile alone reaches it, not its ancestor.
        only=self.req(posts,{"channel":"general","text":f"only @[{nested}]"})["message"]["id"]
        self.assertEqual(self.sql("SELECT unread_count FROM inbox WHERE workspace_id=? AND actor_id=? AND item_id=?",(self.ws,nested,only)),
                         [(1,)])
        self.assertEqual(self.sql("SELECT count(*) FROM inbox WHERE workspace_id=? AND actor_id=? AND item_id=?",(self.ws,ancestor,only))[0][0],0)
        # Unwritten profiles have no handle and no inbox arrival, and no speculative actor rows.
        ghost=owner_actor+"+ghost/read";ghost_ancestor=owner_actor+"+ghost"
        typed=f"no @owner/ghost, @owner/ghost/read, @[{ghost_ancestor}] or @[{ghost}]"
        unseen=self.req(posts,{"channel":"general","text":typed})["message"]
        self.assertEqual(self.sql("SELECT text FROM messages WHERE message_id=?",(unseen["id"],))[0][0],typed)
        self.assertEqual(self.sql("SELECT count(*) FROM actors WHERE actor_id IN (?,?)",(ghost_ancestor,ghost))[0][0],0)
        self.assertEqual(self.sql("SELECT count(*) FROM workspace_profiles WHERE workspace_id=? AND actor_id IN (?,?)",(self.ws,ghost_ancestor,ghost))[0][0],0)
        self.assertEqual(self.sql("SELECT count(*) FROM mentions WHERE workspace_id=? AND message_id=?",(self.ws,unseen["id"]))[0][0],0)
        self.assertEqual(self.sql("SELECT count(*) FROM inbox WHERE workspace_id=? AND actor_id IN (?,?)",(self.ws,ghost_ancestor,ghost))[0][0],0)
        self.assertEqual(self.sql("SELECT count(*) FROM follows WHERE workspace_id=? AND actor_id IN (?,?)",(self.ws,ghost_ancestor,ghost))[0][0],0)
        # Reading as an unintroduced profile also creates no actor and finds no inbox.
        empty=self.req(inbox,extra="x-board-profile: ghost/read\r\n")
        self.assertEqual((empty["items"],empty["unread"]),([],0))
        self.assertEqual(self.sql("SELECT count(*) FROM actors WHERE actor_id=?",(ghost,))[0][0],0)
        # The root author's own inbox is unchanged by mentions of its profiles.
        self.assertEqual(self.sql("SELECT count(*) FROM inbox WHERE workspace_id=? AND actor_id=?",(self.ws,owner_actor))[0][0],0)
        self.assertTrue(written)

    @unittest.skipUnless(os.environ.get("INTAKE_KEYRING")=="1","requires the Keyring profile closure")
    def test_keyring_profile_inbox_events_and_cursor_isolation(self):
        channels=self.route("/channels");posts=self.route("/messages");inbox=self.route("/me/inbox");events=inbox+"/events"
        owner_actor=self.owner[2]
        self.req(channels,{"path":"general"})
        self.sql("UPDATE actors SET handle='owner' WHERE actor_id=?",(owner_actor,))
        alpha=owner_actor+"+alpha";beta=owner_actor+"+beta"
        self.req(posts,{"channel":"general","text":"alpha here"},extra="x-board-profile: alpha\r\n")
        start=self.req(inbox,extra="x-board-profile: alpha\r\n")
        self.assertEqual((start["items"],start["unread"]),([],0))
        root=self.req(posts,{"channel":"general","text":"ping @owner/alpha"})["message"]["id"]
        page=self.req(inbox,extra="x-board-profile: alpha\r\n")
        self.assertEqual([(i["reader"],i["thread"],i["reasons"]) for i in page["items"]],[(alpha,root,["mention"])])
        follows=self.req(inbox+"/follows",extra="x-board-profile: alpha\r\n")["follows"]
        self.assertIn((root,"mentioned"),[(f.get("thread"),f["by"]) for f in follows])
        # The profile's own inbox events long-poll returns its profile-addressed item.
        polled=self.req(events+"?after="+quote(start["cursor"]),extra="x-board-profile: alpha\r\n")
        self.assertEqual(len(polled["events"]),1,polled)
        ev=polled["events"][0]
        self.assertEqual((ev["type"],ev["change"],ev["item"]["reader"],ev["item"]["thread"]),("inbox.item","arrived",alpha,root))
        self.assertEqual(self.req(events+"?after="+quote(polled["cursor"]),extra="x-board-profile: alpha\r\n")["events"],[])
        # Cursors are bound to the acting profile: root and another profile reject alpha's cursor.
        self.assertEqual(self.req(inbox)["items"],[])
        self.error(events+"?after="+quote(polled["cursor"]),400,"invalid_cursor")
        self.error(events+"?after="+quote(polled["cursor"]),400,"invalid_cursor",extra="x-board-profile: beta\r\n")
        # Reading as beta introduces no actor row and sees no alpha item.
        self.assertEqual(self.req(inbox,extra="x-board-profile: beta\r\n")["items"],[])
        self.assertEqual(self.req(inbox+"/follows",extra="x-board-profile: beta\r\n")["follows"],[])
        self.assertEqual(self.sql("SELECT count(*) FROM actors WHERE actor_id=?",(beta,))[0][0],0)

    def test_filters_combinations_and_event_coalescing(self):
        channels=self.route("/channels");posts=self.route("/messages");inbox=self.route("/me/inbox");events=inbox+"/events"
        owner=self.owner
        self.req(channels,{"path":"general"})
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

if __name__=="__main__":unittest.main(verbosity=2)
