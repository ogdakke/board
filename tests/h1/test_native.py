"""Actual H1/H2 routes, SQLite, A3/C2, signed fixture (not Google live)."""
import base64, json, os, sqlite3, subprocess, sys, tempfile, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit, quote
BIN, HELPER, PYTHON = map(os.path.abspath, sys.argv[1:4])
sys.argv=[sys.argv[0]]
ORIGIN="https://board.example.invalid"
CONFIG={"clientId":"a2-fixture.apps.googleusercontent.com","clientSecret":"fixture-only-client-secret","publicOrigin":ORIGIN,"localDevelopment":False,"sessionKey":base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")}
class H1(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.db=Path(self.temp.name)/"board.sqlite"
        self.cookies={};self.csrf=None
        self.assertEqual(self.call("init")["status"],200)
        self.proof=self.call("seed")["body"]
        session=self.req("/api/session", auth=False)
        self.csrf=session["csrf"]
        login=self.req("/auth/google/start",{"enrollment":"bootstrap","token":self.proof})
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        callback=self.raw("/auth/google/callback?"+urlencode({"state":state,"code":"owner"}),origin=None)
        self.assertEqual(callback["status"],303)
        me=self.req("/api/session")
        self.assertEqual(me["state"],"signedIn")
        self.csrf=me["csrf"];self.ws=me["workspaces"][0]["id"];self.base=me["workspaces"][0]["apiBase"]
    def call(self,action="http",**kwargs):
        p=subprocess.run([BIN,str(self.db),PYTHON,HELPER],input=json.dumps({"config":CONFIG,"cursor_key":base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode().rstrip("="),"action":action,**kwargs}),capture_output=True,text=True,timeout=70)
        self.assertEqual(p.returncode,0,"native process failed: "+str(p.returncode))
        self.assertNotIn(CONFIG["clientSecret"],p.stdout+p.stderr)
        self.assertNotIn(CONFIG["sessionKey"],p.stdout+p.stderr)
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
        if target.startswith("/workspaces/"):
            self.assertIn("Cache-Control: private, no-store",r["headers"])
            self.assertNotIn("Access-Control-Allow-Origin",r["headers"])
        return r
    def req(self,target,body=None,status=None,**kwargs):
        if status is None:
            # Pinned Board CREATED includes post and createChannel: message and
            # new-channel writes answer 201; reads and other actions answer 200.
            status=201 if body is not None and (target.endswith("/messages") or target.endswith("/channels")) else 200
        r=self.raw(target,body,**kwargs);self.assertEqual(r["status"],status,r["body"][:250]);return json.loads(r["body"])
    def error(self,target,status,code,body=None,**kwargs):
        r=self.raw(target,body,**kwargs);self.assertEqual(r["status"],status,r["body"][:250]);self.assertEqual(json.loads(r["body"])["error"]["code"],code)
    def route(self,path):return self.base+path
    def sql(self,statement,params=()):
        with sqlite3.connect(self.db) as db:return db.execute(statement,params).fetchall()
    def test_native_first_post_and_replay(self):
        ch=self.route("/channels");posts=self.route("/messages")
        self.req(ch,{"path":"work/design"})
        first=self.req(posts,{"channel":"work/design","text":"hello","id":"client-root"})["message"]
        self.assertEqual(first["re"],None);self.assertEqual(first["replyTo"],None)
        self.assertEqual(first["author"]["kind"],"person")
        self.assertEqual(self.req(posts,{"text":"hello","channel":"work/design"},extra="Idempotency-Key: client-root\r\n")["message"]["id"],first["id"])
        changed=self.req(posts,{"channel":"work/design","text":"changed","id":"client-root"})["message"]
        self.assertEqual((changed["id"],changed["text"]),(first["id"],"hello"))
        self.error(posts,400,"invalid_request",{"channel":"work/design","text":"hello","id":"client-root"},extra="Idempotency-Key: different\r\n")
        self.assertEqual(self.req(self.route("/posts/client-root"))["message"]["id"],first["id"])
        self.error(self.route("/posts/absent"),404,"post_not_found")
        # Calls are separate processes: persistence and actual native response across reopen.
        self.assertEqual(self.req(posts+"?channel=work%2Fdesign")["messages"][0]["id"],first["id"])
        root_id=first["id"]
        def race(text):return self.raw(posts,{"re":root_id,"after":root_id,"text":text})
        with ThreadPoolExecutor(max_workers=2) as pool:rs=list(pool.map(race,["one","two"]))
        self.assertEqual(sorted(r["status"] for r in rs),[201,409])
        self.assertEqual(json.loads(next(r for r in rs if r["status"]==409)["body"])["error"]["code"],"newer_message")
        child=json.loads(next(r for r in rs if r["status"]==201)["body"])["message"]
        nested=self.req(posts,{"re":child["id"],"text":"nested"})["message"]
        self.assertEqual(nested["re"],root_id);self.assertEqual(nested["replyTo"],child["id"])
        read=self.req(posts+"/"+nested["id"]);self.assertEqual(read["message"]["id"],root_id)
        self.assertEqual(len(read["replies"]),2)
        last_page=self.req(posts+"/"+root_id+"?limit=1")
        self.assertEqual([r["id"] for r in last_page["replies"]],[nested["id"]])
        self.assertEqual(self.req(posts+"/"+root_id+"?after="+quote(last_page["cursor"]))["replies"],[])
        summaries=self.req(self.route("/threads?channel=work%2Fdesign"))["threads"]
        self.assertEqual(len(summaries),1);self.assertEqual(summaries[0]["replies"],2);self.assertEqual(summaries[0]["message"]["id"],root_id)
        self.req(posts+"/"+root_id+"/edit",{"text":"edited","revision":first["revision"]})
        self.error(posts+"/"+root_id+"/edit",409,"revision_conflict",{"text":"stale","revision":first["revision"]})
        gone=self.req(posts+"/"+nested["id"]+"/delete",{})["message"];self.assertTrue(gone["deleted"]);self.assertEqual(gone["text"],"")
        self.assertEqual(self.req(self.route("/threads?channel=work%2Fdesign"))["threads"][0]["replies"],1)
        another=self.req(posts,{"channel":"work/design","text":"new thread"})["message"]
        threads=self.route("/threads?channel=work%2Fdesign&limit=1")
        newest=self.req(threads)
        self.assertEqual(newest["threads"][0]["message"]["id"],another["id"])
        older=self.req(threads+"&before="+quote(newest["older"]))
        self.assertEqual(older["threads"][0]["message"]["id"],root_id)
        self.error(self.route("/threads?channel=other&before="+quote(newest["older"])),400,"invalid_cursor")
    def test_membership_visibility_and_actor_bound_cursor(self):
        ch=self.route("/channels");posts=self.route("/messages")
        self.req(ch,{"path":"alpha"});self.req(ch,{"path":"beta"});self.req(ch,{"path":"secret"})
        hidden=self.req(posts,{"channel":"secret","text":"must not disclose","id":"owner-key"})["message"]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND path='secret'",(self.ws,))
        cursor=self.req(ch+"?limit=1")["next"]
        r=self.raw("/api/invitations/issue",{"workspaceId":self.ws,"email":"member@example.invalid","role":"member"})
        self.assertEqual(r["status"],201)
        invite=json.loads(r["body"])["token"]
        self.cookies={};self.csrf=None
        self.csrf=self.req("/api/session")["csrf"]
        login=self.req("/auth/google/start",{"enrollment":"invite","token":invite,"workspaceId":self.ws})
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        cb=self.raw("/auth/google/callback?"+urlencode({"state":state,"code":"member"}),origin=None)
        self.assertEqual(cb["status"],303)
        me=self.req("/api/session");self.assertEqual(me["state"],"signedIn");self.csrf=me["csrf"]
        self.assertEqual([x["path"] for x in self.req(ch)["channels"]],["alpha","beta"])
        self.error(ch+"?after="+quote(cursor),400,"invalid_cursor")
        self.assertEqual(self.req(ch,{"path":"not-admin"})["channel"]["path"],"not-admin")
        self.error(posts+"/"+hidden["id"],404,"message_not_found")
        self.error(posts+"/missing",404,"message_not_found")
        hidden_page=self.req(posts+"?channel=secret");self.assertEqual(hidden_page["messages"],[]);self.assertIsInstance(hidden_page["cursor"],str);self.assertTrue(hidden_page["cursor"])
        missing_page=self.req(posts+"?channel=missing");self.assertEqual(missing_page["messages"],[]);self.assertIsInstance(missing_page["cursor"],str);self.assertTrue(missing_page["cursor"])
        self.error(self.route("/posts/owner-key"),404,"post_not_found")
        self.req(posts,{"channel":"alpha","text":"member post","id":"owner-key"})
        self.assertEqual(self.req(self.route("/posts/owner-key"))["message"]["text"],"member post")
    def test_actor_autocomplete_reactions_and_mentions(self):
        channels=self.route("/channels");posts=self.route("/messages");actors=self.route("/actors")
        self.req(channels,{"path":"general"});self.req(channels,{"path":"private"})
        owner=self.req("/api/session");owner_id=owner["actor"]["id"]
        self.assertIn("actors",owner["workspaces"][0]["operations"])
        self.assertIn("react",owner["workspaces"][0]["operations"])
        owner_cookies=self.cookies.copy();owner_csrf=self.csrf
        invitation=self.raw("/api/invitations/issue",{"workspaceId":self.ws,"email":"member@example.invalid","role":"member"})
        self.assertEqual(invitation["status"],201)
        invite=json.loads(invitation["body"])["token"]
        self.cookies={};self.csrf=None
        self.csrf=self.req("/api/session")["csrf"]
        login=self.req("/auth/google/start",{"enrollment":"invite","token":invite,"workspaceId":self.ws})
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        cb=self.raw("/auth/google/callback?"+urlencode({"state":state,"code":"member"}),origin=None)
        self.assertEqual(cb["status"],303)
        member=self.req("/api/session");member_id=member["actor"]["id"];self.csrf=member["csrf"]
        member_cookies=self.cookies.copy();member_csrf=self.csrf
        self.sql("UPDATE actors SET handle='alice' WHERE actor_id=?",(owner_id,))
        self.sql("UPDATE actors SET handle='bob' WHERE actor_id=?",(member_id,))
        self.cookies=owner_cookies.copy();self.csrf=owner_csrf
        query=actors+"?channel=general&limit=1"
        first=self.req(query)
        self.assertEqual([x["handle"] for x in first["actors"]],["alice"])
        self.assertEqual(set(first["actors"][0]),{"id","name","handle","kind","avatar","verified"})
        self.assertTrue(first["actors"][0]["verified"]);self.assertTrue(first["next"])
        cursor=quote(first["next"])
        second=self.req(query+"&after="+cursor)
        self.assertEqual([x["id"] for x in second["actors"]],[member_id]);self.assertIsNone(second["next"])
        self.assertEqual([x["id"] for x in self.req(actors+"?channel=general&prefix=MEM")["actors"]],[member_id])
        self.assertEqual([x["id"] for x in self.req(actors+"?channel=general&id="+quote(member_id))["actors"]],[member_id])
        self.assertEqual(self.req(actors+"?channel=general&id=absent")["actors"],[])
        self.error(actors+"?channel=general&prefix=b&after="+cursor,400,"invalid_cursor")
        self.error(actors+"?channel=private&after="+cursor,400,"invalid_cursor")
        self.error(actors+"?channel=general&after=not-a-cursor",400,"invalid_cursor")
        self.error(actors+"?channel=general&id="+quote(member_id)+"&prefix=b",400,"invalid_request")
        self.error(actors,400,"invalid_request")
        self.error(actors+"?channel=general&handle=bob",501,"unsupported_feature")
        self.error(actors+"?channel=general",401,"unauthorized",auth=False)
        self.error(actors+"?channel=general",403,"forbidden",extra="Authorization: Bearer fake-agent\r\n")
        # Browser-H1 exposes no delegated actor through a human directory.
        self.sql("INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES(?,?,?,?,?,?,?)",('agent-only','agent',None,'a-agent','Fake agent',None,True))
        self.assertEqual(len(self.req(actors+"?channel=general")["actors"]),2)
        self.assertEqual(self.req(actors+"?channel=general&id=agent-only")["actors"],[])
        # Restrict channel to owner. Actual missing/hidden IDs are identical
        # and member cannot list it or react on its messages.
        private=self.req(posts,{"channel":"private","text":"secret"})["message"]
        private_ch=self.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path='private'",(self.ws,))[0][0]
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(self.ws,private_ch))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(self.ws,private_ch,owner_id))
        self.assertEqual(self.req(actors+"?channel=private&id="+quote(member_id))["actors"],[])
        self.assertEqual([x["id"] for x in self.req(actors+"?channel=private")["actors"]],[owner_id])
        hidden_mention=self.req(posts,{"channel":"private","text":"Hidden @bob"})["message"]
        self.assertEqual(hidden_mention["text"],"Hidden @bob")
        self.assertEqual(self.sql("SELECT count(*) FROM mentions"),[(0,)])
        self.cookies=member_cookies.copy();self.csrf=member_csrf
        self.error(query+"&after="+cursor,400,"invalid_cursor")
        self.error(actors+"?channel=private",404,"channel_not_found")
        self.error(posts+"/"+private["id"]+"/reactions",404,"message_not_found",{"emoji":"eyes"})
        self.error(posts+"/absent/reactions",404,"message_not_found",{"emoji":"eyes"})
        self.sql("INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES(?,?,?,?)",('foreign','foreign','Foreign',0))
        self.sql("INSERT INTO stream_heads(workspace_id) VALUES('foreign')")
        self.sql("INSERT INTO channels(workspace_id,channel_id,path,created_ms,visibility) VALUES(?,?,?,?,?)",('foreign','foreign-channel','general',0,'workspace'))
        self.error("/workspaces/foreign/actors?channel=general",404,"channel_not_found")
        self.error("/workspaces/nonexistent/actors?channel=general",404,"channel_not_found")
        # Owner public post resolves recipient and selected atom once, preserves
        # code and unresolvable text; real message/inbox events same commit.
        self.cookies=owner_cookies.copy();self.csrf=owner_csrf
        atom=f"@[{member_id}]"
        body={"channel":"general","text":f"Hey @BOB {atom} @missing `@bob`","id":"mention-h1"}
        root=self.req(posts,body)["message"];mid=root["id"]
        self.assertEqual(root["text"],f"Hey {atom} {atom} @missing `@bob`")
        self.assertEqual(root["reactions"],{})
        self.assertEqual(self.req(posts,body)["message"]["id"],mid)
        self.assertEqual(self.sql("SELECT message_id,actor_id FROM mentions"),[(mid,member_id)])
        self.assertEqual(self.sql("SELECT actor_id,root_id,unread_count FROM inbox"),[(member_id,mid,1)])
        self.assertEqual(self.sql("SELECT kind,policy_ref FROM events WHERE subject_id=? ORDER BY seq",(mid,)),
                         [("message.created",self.sql("SELECT channel_id FROM messages WHERE message_id=?",(mid,))[0][0]),("inbox.changed",member_id)])
        react=posts+"/"+mid+"/reactions"
        self.assertEqual(self.req(react,{"emoji":"+1"}),{"ok":True})
        self.assertEqual(self.req(react,{"emoji":"thumbsup"}),{"ok":True})
        self.error(react,400,"invalid_request",{"emoji":"eyes","actor":member_id})
        self.error(react,400,"invalid_request",{"emoji":"eyes","remove":"false"})
        self.error(react,400,"invalid_request",{"emoji":"__proto__"})
        self.error(react,403,"forbidden",{"emoji":"eyes"},origin="https://attacker.invalid")
        self.assertIn(self.raw(react,{"emoji":"eyes"},csrf=False)["status"],[400,403])
        self.cookies=member_cookies.copy();self.csrf=member_csrf
        self.assertEqual(self.req(react,{"emoji":"thumbs_up"}),{"ok":True})
        current=self.req(posts+"/"+mid)["message"]
        self.assertEqual(current["reactions"],{"thumbs_up":sorted([owner_id,member_id])})
        self.assertEqual((current["version"],current["revision"]),(3,1))
        self.assertEqual(self.req(react,{"emoji":"+1","remove":True}),{"ok":True})
        self.assertEqual(self.req(react,{"emoji":"thumbsup","remove":True}),{"ok":True})
        current=self.req(posts+"/"+mid)["message"]
        self.assertEqual(current["reactions"],{"thumbs_up":[owner_id]})
        self.assertEqual((current["version"],current["revision"]),(4,1))
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE kind='message.reaction.changed' AND subject_id=?",(mid,)),[(3,)])
        # Actual message text/reactions in list and thread summaries, not
        # compatibility placeholders. Existing deletion removes projection.
        listed=self.req(posts+"?channel=general")["messages"]
        self.assertEqual(listed[-1]["reactions"],{"thumbs_up":[owner_id]})
        summary=self.req(self.route("/threads?channel=general"))["threads"][0]["message"]
        self.assertEqual(summary["text"],root["text"])
        self.assertEqual(summary["reactions"],{"thumbs_up":[owner_id]})
        self.cookies=owner_cookies.copy();self.csrf=owner_csrf
        self.req(posts+"/"+mid+"/delete",{})
        self.error(react,400,"message_deleted",{"emoji":"eyes"})
        self.assertEqual(self.req(posts+"/"+mid)["message"]["reactions"],{})
        self.sql("UPDATE credentials SET revoked_ms=1 WHERE kind='browser-session'")
        self.error(actors+"?channel=general",401,"unauthorized")
    def test_native_task_routes_projection_and_fencing(self):
        channels=self.route("/channels");tasks=self.route("/tasks");posts=self.route("/messages")
        self.req(channels,{"path":"general"})
        first=self.req(tasks,{"channel":"general","text":"first task","id":"task-key","claim":True,"lease":3600})
        task=first["task"];id=task["id"];proof=first["claim"]
        self.assertEqual(task["task"]["state"],"claimed")
        self.assertGreater(proof["epoch"],0)
        self.assertNotIn(proof["token"],json.dumps(task))
        replay=self.req(tasks,{"channel":"general","text":"first task","id":"task-key","claim":True,"lease":3600})
        self.assertEqual(replay["task"]["id"],id)
        self.assertNotIn("claim",replay)
        self.error(posts,409,"duplicate_id",{"channel":"general","text":"first task","id":"task-key"})
        self.assertEqual(self.req(self.route("/posts/task-key"))["message"]["task"]["state"],"claimed")
        self.assertEqual(self.req(posts+"/"+id)["message"]["labels"]["board.task"],"claimed")
        ep={"epoch":proof["epoch"],"token":proof["token"]}
        renewed=self.req(tasks+"/"+id+"/renew",{**ep,"lease":30})
        self.assertEqual(renewed["until"],proof["until"])
        self.assertEqual(renewed["message"]["task"]["epoch"],proof["epoch"])
        self.assertNotIn(proof["token"],json.dumps(renewed))
        second=self.req(tasks,{"channel":"general","text":"second task","needs":[id]})["task"]
        self.assertEqual(second["task"]["state"],"waiting")
        # Task filters operate on actual root labels, not synthetic task labels.
        self.req(posts+"/"+id+"/labels",{"set":{"area":"ci","priority":"low"}})
        self.req(posts+"/"+second["id"]+"/labels",{"set":{"area":"ci","priority":"high"}})
        def task_ids(query):
            return [row["message"]["id"] for row in self.req(tasks+query)["tasks"]]
        self.assertEqual(task_ids("?state=all&label=area"),[id,second["id"]])
        self.assertEqual(task_ids("?state=all&label=area%3Dci&label=priority%3Dhigh"),[second["id"]])
        self.assertEqual(task_ids("?state=all&label=priority%3Dhigh%7Clow"),[id,second["id"]])
        self.assertEqual(task_ids("?state=all&label=priority%3Dnone"),[])
        self.assertEqual(task_ids("?needs="+quote(id)),[second["id"]])
        self.assertEqual(task_ids("?needs=missing"),[])
        self.assertEqual(task_ids("?state=all&latest=true&limit=1"),[second["id"]])
        self.error(tasks+"?label=bad%20key",400,"invalid_request")
        self.error(tasks+"?label=area&"+"&".join(["label=area"]*32),400,"invalid_request")
        self.error(tasks+"/"+second["id"]+"/claim",409,"task_waiting",{})
        self.error(tasks+"/"+id+"/complete",409,"claim_lost",{"epoch":proof["epoch"],"token":"x"*43})
        self.error(tasks+"/"+id+"/complete",403,"forbidden",ep,origin="https://attacker.invalid")
        self.req(tasks+"/"+id+"/complete",{**ep,"result":"done"})
        self.assertEqual(self.req(posts+"/"+second["id"])["message"]["task"]["state"],"ready")
        page=self.req(tasks+"?state=all&limit=1")
        self.assertEqual(page["tasks"][0]["message"]["id"],id)
        next_page=self.req(tasks+"?state=all&limit=1&after="+quote(page["cursor"]))
        self.assertEqual(next_page["tasks"][0]["message"]["id"],second["id"])
        self.error(tasks+"?state=open&after="+quote(page["cursor"]),400,"invalid_cursor")
        self.error(tasks+"?state=all&label=area&after="+quote(page["cursor"]),400,"invalid_cursor")
        # A nonmatching queue filter cannot claim this ready root; matching
        # AND filters return the actual claim, and malformed maps fail closed.
        self.assertEqual(self.req(tasks+"/claim",{"channel":"general","label":{"area":"other"}}),{"task":None})
        self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(second["id"],)),[("ready",)])
        self.error(tasks+"/claim",400,"invalid_request",{"channel":"general","label":{"area":3}})
        ready=self.req(tasks+"/claim",{"channel":"general","label":{"area":"ci","priority":"high"}})
        self.assertEqual(ready["task"]["id"],second["id"])
        self.req(posts+"/"+second["id"]+"/delete",{})
        self.error(tasks+"/"+second["id"]+"/release",404,"not_found",{"epoch":ready["claim"]["epoch"],"token":ready["claim"]["token"]})
        self.assertEqual(self.sql("SELECT state,claim_token_digest FROM tasks WHERE root_message_id=?",(second["id"],)),[("canceled",None)])
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE kind='task.ready' AND subject_id=?",(second["id"],)),[(1,)])
        self.assertEqual(self.req(tasks+"?label=x")["tasks"],[])
        self.assertEqual(task_ids("?state=all&label=area%3Dci"),[id])
        self.assertEqual(self.raw(tasks+"?state=all",auth=False)["status"],401)

    def test_inbox_follow_and_snooze_routes(self):
        self.req(self.route("/channels"),{"path":"general"});self.req(self.route("/channels"),{"path":"www/site"});posts=self.route("/messages");inbox=self.route("/me/inbox")
        owner=self.cookies.copy(),self.csrf;owner_id=self.req("/api/session")["actor"]["id"]
        invite=json.loads(self.raw("/api/invitations/issue",{"workspaceId":self.ws,"email":"member@example.invalid","role":"member"})["body"])["token"]
        self.cookies={};self.csrf=None;self.csrf=self.req("/api/session")["csrf"]
        login=self.req("/auth/google/start",{"enrollment":"invite","token":invite,"workspaceId":self.ws})
        self.raw("/auth/google/callback?"+urlencode({"state":parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0],"code":"member"}),origin=None)
        me=self.req("/api/session");self.csrf=me["csrf"];member=self.cookies.copy(),self.csrf
        def as_(who):self.cookies,self.csrf=who[0].copy(),who[1]
        def threads(query=""):return [i["thread"] for i in self.req(inbox+query)["items"]]
        empty=self.req(inbox);self.assertTrue(empty.pop("cursor"));self.assertEqual(empty,{"items":[],"unread":0,"older":None})
        # A subtree is named by its own channel.
        self.error(inbox+"/follow",404,"channel_not_found",{"channel":"www/"})
        as_(owner);self.req(self.route("/channels"),{"path":"www"});as_(member)
        followed=self.req(inbox+"/follow",{"channel":"www/"})["follow"];self.assertTrue(followed.pop("at"));self.assertEqual(followed,{"channel":"www/","by":"asked"})
        self.assertEqual([f.get("channel") for f in self.req(inbox+"/follows")["follows"]],["www/"])
        self.assertEqual(len(self.req(inbox+"/follows?channel=www%2F")["follows"]),1);self.assertEqual(self.req(inbox+"/follows?channel=www%2Fsite")["follows"],[]);self.error(inbox+"/follows?channel=www&limit=1",400,"invalid_request")
        for body in ({},{"channel":"a","thread":"b"}):self.error(inbox+"/follow",400,"invalid_request",body)
        self.error(inbox+"/follow",404,"channel_not_found",{"channel":"absent"})
        as_(owner)
        self.req(posts,{"channel":"general","text":"unseen"})
        root=self.req(posts,{"channel":"www/site","text":"release","labels":{"kind":"news"}})["message"]
        self.assertEqual(root["labels"],{"kind":"news"});self.assertEqual(threads(),[])
        reply=self.req(posts,{"re":root["id"],"text":"more"})["message"]
        as_(member)
        page=self.req(inbox);item=page["items"][0]
        self.assertEqual((page["unread"],len(page["items"]),item["thread"],item["message"],item["unread"],item["unreadFrom"],item["snoozed"]),(1,1,root["id"],None,2,root["id"],None))
        self.assertEqual((item["first"]["id"],item["last"]["id"],item["reasons"]),(root["id"],reply["id"],["channel"]))
        self.assertEqual((threads("?label=kind%3Dnews"),threads("?label=kind%3Dbug")),([root["id"]],[]))
        self.assertEqual(self.req(inbox+"/read",{"id":root["id"]})["item"]["unread"],0)
        self.assertEqual((threads("?unread=true"),threads("?read=true")),([],[root["id"]]))
        self.assertEqual(self.req(inbox+"/read",{"id":reply["id"],"unread":True})["item"]["unreadFrom"],reply["id"])
        self.error(inbox+"/snooze",400,"invalid_request",{"id":root["id"],"until":"soon"});self.error(inbox+"/snooze",400,"invalid_request",{"id":root["id"]})
        until=self.sql("SELECT strftime('%Y-%m-%dT%H:%M:%SZ','now','+1 day')")[0][0]
        self.assertTrue(self.req(inbox+"/snooze",{"id":root["id"],"until":until})["item"]["snoozed"].startswith(until[:19]))
        self.assertEqual((threads(),threads("?snoozed=true"),self.req(inbox)["unread"]),([],[root["id"]],0))
        as_(owner);self.req(posts,{"re":root["id"],"text":"wakes it"});as_(member);self.assertEqual(threads(),[root["id"]])
        self.error(inbox+"?unread=true&read=true",400,"invalid_request");self.error(inbox+"?before=bad",400,"invalid_cursor")
        # Leaving a thread keeps it out although its channel is followed.
        self.assertEqual(self.req(inbox+"/unfollow",{"thread":reply["id"]}),{"unfollowed":True})
        self.assertEqual(self.req(inbox+"/remove",{"id":root["id"]}),{"removed":True});self.assertEqual(self.req(inbox+"/remove",{"id":root["id"]}),{"removed":False})
        self.error(inbox+"/read",404,"not_in_inbox",{"id":root["id"]})
        as_(owner);self.req(posts,{"re":root["id"],"text":"quiet"});as_(member);self.assertEqual(threads(),[])
        self.assertEqual(self.req(inbox,{"id":reply["id"]})["item"]["message"],reply["id"])
        self.assertEqual(self.req(inbox)["items"][0]["last"]["id"],reply["id"])
        # Losing the channel hides what was already in the inbox and stops news.
        ch=self.sql("SELECT channel_id FROM channels WHERE path='www/site'")[0][0]
        self.sql("UPDATE channels SET visibility='restricted' WHERE channel_id=?",(ch,));self.sql("INSERT INTO channel_access VALUES(?,?,?)",(self.ws,ch,owner_id))
        self.assertEqual((threads(),self.req(inbox)["unread"]),([],0));self.error(inbox,404,"message_not_found",{"id":root["id"]})
        as_(owner);self.req(posts,{"channel":"www/site","text":"private now"})
        self.assertEqual(self.sql("SELECT count(*) FROM inbox WHERE actor_id=?",(me["actor"]["id"],))[0][0],2)
        self.assertEqual(self.raw(inbox,auth=False)["status"],401);self.error(inbox+"/read",403,"forbidden",{"id":root["id"]},origin="https://attacker.invalid")

    def test_label_and_batch_routes(self):
        self.req(self.route("/channels"),{"path":"general"});posts=self.route("/messages");tasks=self.route("/tasks")
        a=self.req(posts,{"channel":"general","text":"a","labels":{"status":"new"}})["message"]["id"];b=self.req(posts,{"channel":"general","text":"b"})["message"]["id"]
        label=posts+"/"+a+"/labels"
        self.assertEqual(self.req(label,{"set":{"status":"done"},"if":{"status":"new"}}),{"ok":True})
        self.error(label,409,"label_conflict",{"set":{"status":"x"},"if":{"status":"new"}});self.error(label,400,"reserved_label",{"set":{"board.task":"x"}})
        self.error(label,400,"invalid_request",{"set":{"status":1}});self.error(posts+"/absent/labels",404,"message_not_found",{"set":{"a":"b"}})
        self.assertEqual(self.req(posts+"/"+a)["message"]["labels"],{"status":"done"})
        self.assertEqual([m["id"] for m in self.req(posts+"?channel=general&label=status")["messages"]],[a])
        self.assertEqual([t["message"]["id"] for t in self.req(self.route("/threads?channel=general&label=status%3Ddone"))["threads"]],[a])
        self.assertEqual([t["message"]["id"] for t in self.req(self.route("/threads?channel=general&label=status&text=a"))["threads"]],[a])
        self.assertEqual(self.req(label,{"unset":["status"]}),{"ok":True});self.assertEqual(self.req(posts+"/"+a)["message"]["labels"],{})
        body={"channel":"general","id":"plan","tasks":[{"text":"last","needs":[{"key":"one"},b]},{"key":"one","text":"first","labels":{"area":"ci"}}]}
        # Another task it needs that is not there is a fault of the request.
        self.error(tasks+"/batch",400,"invalid_needs",body)
        body["tasks"][0]["needs"]=[{"key":"one"}]
        before=self.sql("SELECT count(*) FROM messages")
        self.error(tasks+"/batch",400,"invalid_needs",{**body,"tasks":[{"text":"x","needs":[{"key":"nope"}]}]});self.error(tasks+"/batch",400,"batch_too_large",{**body,"tasks":[{"text":"x"}]*101})
        self.assertEqual(self.sql("SELECT count(*) FROM messages"),before)
        made=self.req(tasks+"/batch",body)["tasks"];self.assertEqual([t["task"]["state"] for t in made],["waiting","ready"])
        self.assertEqual((made[0]["task"]["needs"],made[1]["labels"]),([made[1]["id"]],{"area":"ci","board.task":"ready"}))
        self.assertEqual([t["id"] for t in self.req(tasks+"/batch",body)["tasks"]],[t["id"] for t in made])
        self.error(tasks+"/batch",409,"duplicate_id",{**body,"tasks":[{"text":"other"}]})

    def test_strict_scope_and_cursor(self):
        ch=self.route("/channels");posts=self.route("/messages")
        self.error(ch,401,"unauthorized",auth=False)
        self.error(ch,403,"forbidden",origin="https://attacker.invalid")
        self.error(ch,403,"forbidden",{"path":"x"},origin="https://attacker.invalid")
        self.assertIn(self.raw(ch,{"path":"x"},csrf=False)["status"],[400,403])
        self.error(ch,400,"invalid_request",literal='{"path":"a","path":"b"}')
        self.error(ch,400,"invalid_request",{"path":"a","actor":"spoof"})
        # The owner may make channels, so a first post starts one. A post that
        # fails leaves no channel behind.
        self.error(posts,404,"attachment_not_found",{"channel":"y","text":"hey","attachments":["missing-attachment"]})
        self.assertEqual(self.sql("SELECT path FROM channels"),[])
        started=self.req(posts,{"channel":"x","text":"hey","attachments":[]})["message"];self.assertEqual(started["channel"],"x")
        for path in ["abc","def","foo/bar"]:self.req(ch,{"path":path})
        visible=self.req(posts,{"channel":"abc","text":"needle visible","attachments":[]})["message"]
        self.assertEqual(visible["attachments"],[])
        before=self.sql("SELECT count(*) FROM messages")
        self.error(posts,400,"invalid_request",{"channel":"abc","text":"hey","attachments":{}})
        self.error(posts,404,"attachment_not_found",{"channel":"abc","text":"hey","attachments":["missing-attachment"]})
        self.assertEqual(self.sql("SELECT count(*) FROM messages"),before)
        first=self.req(ch+"?limit=1");cursor=first["next"];self.assertTrue(cursor)
        self.assertEqual(first["channels"][0]["path"],"abc")
        self.assertEqual(self.req(ch+"?limit=1&after="+quote(cursor))["channels"][0]["path"],"def")
        self.error(ch+"?prefix=foo%2F&after="+quote(cursor),400,"invalid_cursor")
        self.error(ch+"?limit=1&limit=2",400,"invalid_request")
        self.error(ch+"?after=bad",400,"invalid_cursor")
        search=self.req(self.route("/threads?channel=abc&text=needle"))
        self.assertEqual([row["message"]["id"] for row in search["threads"]],[visible["id"]])
        self.assertIsNone(search["older"])
        empty=self.req(self.route("/threads?channel=def&text=needle"))
        self.assertEqual((empty["threads"],empty["older"]),([],None));self.assertTrue(empty["cursor"])
        self.assertEqual([row["message"]["id"] for row in self.req(self.route("/threads"))["threads"]],[visible["id"],started["id"]])
        # Absent and real foreign workspaces are indistinguishable, including
        # where D1 cannot sample a workspace clock for the absent workspace.
        self.sql("INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES(?,?,?,?)",('foreign','foreign','Foreign',0))
        self.sql("INSERT INTO stream_heads(workspace_id) VALUES('foreign')")
        self.error("/workspaces/foreign/channels",404,"not_found")
        self.error("/workspaces/nonexistent/channels",404,"not_found")
        # logout invalidates previous session; no page replay using old cookie.
        # H2 logout requires no body; revoke directly in this disposable DB instead.
        self.sql("UPDATE credentials SET revoked_ms=1 WHERE kind='browser-session'")
        self.assertEqual(self.raw(ch)["status"],401)
if __name__=="__main__":unittest.main()
