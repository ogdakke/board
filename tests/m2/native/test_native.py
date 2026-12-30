"""A5 durable signed OAuth and M4 real domain over native M2 TCP WorkerPool.

No production data, fake tool provider, seeded access token, or reactor DB call.
This fixture source was reconstructed after the executor reset; its own results
must be established by rerunning it on the recovered product tree.
"""
import hashlib, http.client, importlib.util, json, os, signal, socket, subprocess, sys, time, unittest
from pathlib import Path
from urllib.parse import urlencode

argv=sys.argv.copy()
root=Path(__file__).resolve().parents[3]
def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    result=importlib.util.module_from_spec(spec);spec.loader.exec_module(result);return result
m4=module("m4_native_signed_fixture",root/"tests/m4/test_native.py")
a5=m4.a5
META=m4.META
ORIGIN=a5.ORIGIN
SCOPES=m4.SCOPES
NAMES=("test_literal_search_filters","test_discovery_and_post_provenance","test_explicit_scopes_without_board_read","test_exact_domain_scope_checks","test_inbox_explicit_actions_and_scope","test_revoked_token_and_claim","test_transport_fail_closed","test_profiles_and_blind_authorization","test_profile_workspace_metadata")

class NativeMcp(m4.NativeTools):
    def listener(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0)); self.port=sock.getsockname()[1]
        f=a5.fixture
        args=dict(config=f.CONFIG,action="listen",port=self.port,cursor_key=m4.CURSOR,mcp_helper=a5.HELPER)
        if hasattr(self,"pg"):args["pg"]=self.pg
        self.proc=subprocess.Popen([f.BIN,str(self.db),f.PYTHON,f.HELPER],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        self.addCleanup(self.stop_listener)
        self.proc.stdin.write(json.dumps(args).encode());self.proc.stdin.close()
        self.proc.stdin=None
        until=time.monotonic()+8
        while time.monotonic()<until:
            if self.proc.poll() is not None:self.fail("native MCP listener exited")
            try:
                with socket.create_connection(("127.0.0.1",self.port),timeout=.1):return
            except OSError:time.sleep(.03)
        self.fail("native listener did not become ready")
    def stop_listener(self):
        if self.proc.poll() is None:self.proc.send_signal(signal.SIGTERM)
        try:out,err=self.proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill();self.proc.communicate();self.fail("native worker pool did not drain")
        self.assertEqual(self.proc.returncode,0,"native worker pool exited")
        secrets=[a5.fixture.CONFIG["clientSecret"],a5.fixture.CONFIG["sessionKey"],m4.CURSOR]
        if hasattr(self,"pg"):secrets.append(self.pg["password"])
        secrets+=getattr(self,"tokens",[])
        for sec in secrets:
            self.assertNotIn(sec.encode(),out+err)
        if hasattr(self,"pg"):self.assertFalse(self.db.exists(),"no SQLite fallback")
    def request(self,token=None,method="ping",params=None,raw=None,http_method="POST",target="/mcp",extra=None,omit=()):
        msg={"jsonrpc":"2.0","id":9,"method":method,"params":{"_meta":META,**(params or {})}}
        h={"Content-Type":"application/json","Accept":"application/json, text/event-stream","MCP-Protocol-Version":"2026-07-28","Mcp-Method":method}
        if token is not None:h["Authorization"]="Bearer "+token
        name=msg["params"].get("name")
        if method=="tools/call" and name is not None:h["Mcp-Name"]=name
        h.update(extra or {})
        for key in omit:h.pop(key,None)
        payload=(json.dumps(msg).encode() if raw is None else raw) if http_method=="POST" else b""
        conn=http.client.HTTPConnection("127.0.0.1",self.port,timeout=35)
        try:
            conn.request(http_method,target,payload,h)
            res=conn.getresponse();data=res.read();headers={k.lower():v for k,v in res.getheaders()}
            self.assertNotIn("mcp-session-id",headers)
            if token is not None:self.assertNotIn(token.encode(),data)
            return res.status,headers,(json.loads(data) if data and headers.get("content-type","").startswith("application/json") else data)
        finally:conn.close()
    def rpc(self,token,method,**params):
        status,headers,wire=self.request(token,method,params)
        self.assertIsInstance(wire,dict, "expected MCP JSON result")
        self.assertEqual(wire["id"],9)
        self.assertIn(status,(200,400,404,403))
        if "result" in wire:
            schema={"server/discover":"DiscoverResultResponse","tools/list":"ListToolsResultResponse","tools/call":"CallToolResultResponse"}.get(method)
            if schema:self.wire.append((schema,wire,params.get("name")))
        return wire
    def setup_live(self):
        h,ws,g,ch,other=self.setup_m4()
        self.tokens=[]
        self.listener()
        return h,ws,g,ch,other
    def issue_scope(self,h,ws,g,scopes):
        token=super().issue_scope(h,ws,g,scopes);self.tokens.append(token);return token
    def test_literal_search_filters(self):
        h,ws,g,ch,hidden=self.setup_live()
        full=self.issue_scope(h,ws,g,SCOPES)
        handle=self.sql("SELECT handle FROM actors WHERE actor_id=?",(self.agent,))[0][0]
        first=self.ok(full,"post",{"channel":"general","text":f"Crème Brûlée 100%_MATCH @[never-known/sub] @[{self.agent}/ghost] @unresolved `@code`","labels":{"phase":"open"}})["message_id"]
        reply=self.ok(full,"reply",{"parent":first,"text":"more match","labels":{"kind":"review"}})["message_id"]
        other=self.ok(full,"post",{"channel":"general","text":"100%_MATCH","labels":{"phase":"open","kind":"review"}})["message_id"]
        ids=lambda args:[m["id"] for m in self.ok(full,"search",args)["messages"]]
        self.assertEqual(ids({"query":"RÈME BRÛ"}),[first])
        self.assertEqual(set(ids({"query":"%_match","channel":"general/","by":"me"})),{first,other})
        self.assertEqual(ids({"query":"100%_match","labels":["phase=open","kind=review"]}),[other])
        self.assertEqual(ids({"query":"more match","labels":["phase=open","kind=review"]}),[reply])
        self.assertEqual(ids({"query":"100%_match","mentions":"never-known/"}),[first])
        self.assertEqual(ids({"mentions":"unresolved"}),[first])
        self.assertEqual(ids({"mentions":handle+"/"}),[first])
        self.assertEqual(ids({"mentions":handle}),[])
        # A previously unresolved typed handle is now the caller's own
        # exact handle. Search by own opaque actor ID must also match it.
        self.sql("UPDATE actors SET handle='unresolved' WHERE actor_id=?",(self.agent,))
        self.assertEqual(ids({"mentions":self.agent}),[first])
        self.assertEqual(ids({"mentions":"code"}),[])
        self.assertEqual(ids({"query":"more match","re":first,"from":"board"}),[reply])
        self.assertEqual(ids({"query":"more match","from":"elsewhere"}),[])
        self.assertEqual(ids({"channel":"hidden/"}),[])
        self.denied(full,"search",{"channel":"hidden","query":"match"},"not_found")
        # Deterministic matched-message order even on a coarse fixture clock.
        for n,mid in enumerate((first,reply,other),1):
            self.sql("UPDATE messages SET created_ms=? WHERE message_id=?",(n*10,mid))
        page=self.ok(full,"search",{"query":"match","limit":1})
        self.assertEqual([x["id"] for x in page["messages"]],[other])
        self.assertTrue(page["nextCursor"])
        self.denied(full,"search",{"query":"match","cursor":page["nextCursor"],"by":"me"},"invalid_request")
        tail=self.ok(full,"search",{"query":"match","cursor":page["nextCursor"],"limit":1})
        self.assertEqual([x["id"] for x in tail["messages"]],[reply])
        self.assertIsNone(tail["nextCursor"])
    def test_discovery_and_post_provenance(self):
        h,ws,g,ch,hidden=self.setup_live()
        read=self.issue_scope(h,ws,g,["board:read"])
        self.assertEqual(self.rpc(read,"server/discover")["result"]["capabilities"],{"tools":{}})
        tools=self.rpc(read,"tools/list")["result"]
        self.assertEqual((tools["cacheScope"],tools["ttlMs"],tools["resultType"]),("private",0,"complete"))
        self.assertEqual({t["name"] for t in tools["tools"]},{"board_guide","board_workspace_get","board_channels_list","board_channel_messages","board_search","board_thread_get"})
        self.denied(read,"post",{"channel":"general","text":"read token"},"forbidden")
        full=self.issue_scope(h,ws,g,SCOPES)
        self.assertEqual(len(self.rpc(full,"tools/list")["result"]["tools"]),41) # same catalog as tests/m4, which has no file storage either
        self.denied(full,"post",{"channel":"hidden","text":"no access"},"not_found")
        self.assertEqual(self.ok(full,"workspace_get")["workspace"]["id"],ws)
        self.assertEqual([x["path"] for x in self.ok(full,"channels_list")["channels"]],["general"])
        args={"channel":"general","text":"actual worker post","idempotencyKey":"same-request"}
        p=self.ok(full,"post",args);self.assertFalse(p["replayed"])
        self.assertEqual(self.ok(full,"post",args),{"message_id":p["message_id"],"replayed":True})
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE kind='message.created'"),[(1,)])
        digest=hashlib.sha256(b"board-mcp:access\0"+full.encode()).hexdigest()
        cid=self.sql("SELECT credential_id FROM credentials WHERE digest_or_issuer_ref=?",(digest,))[0][0]
        self.assertEqual(self.sql("SELECT actor_id,credential_id,grant_id,on_behalf_of_user_id FROM messages WHERE message_id=?",(p["message_id"],)),[(self.agent,cid,g,h["user"])])
        self.assertNotIn(cid,json.dumps(self.ok(full,"thread_get",{"id":p["message_id"]})))
    def test_explicit_scopes_without_board_read(self):
        h,ws,g,ch,hidden=self.setup_live()
        writer=self.issue_scope(h,ws,g,["message:write"])
        self.assertEqual(self.rpc(writer,"server/discover")["result"]["capabilities"],{"tools":{}})
        tools=self.rpc(writer,"tools/list")["result"]
        self.assertEqual((tools["cacheScope"],tools["ttlMs"]),("private",0))
        self.assertEqual({t["name"] for t in tools["tools"]},{"board_post","board_reply","board_message_edit","board_message_delete"})
        self.denied(writer,"workspace_get",{},"forbidden")
        self.denied(writer,"post",{"channel":"hidden","text":"not allowed"},"not_found")
        created=self.ok(writer,"post",{"channel":"general","text":"write only","idempotencyKey":"write-only"})
        self.denied(writer,"thread_get",{"id":created["message_id"]},"forbidden")
        self.denied(writer,"reply",{"parent":created["message_id"],"text":"cannot read thread"},"forbidden")
        reader=self.issue_scope(h,ws,g,["task:read"])
        self.assertEqual(self.rpc(reader,"server/discover")["result"]["capabilities"],{"tools":{}})
        self.assertEqual({t["name"] for t in self.rpc(reader,"tools/list")["result"]["tools"]},{"board_tasks_list","board_task_get"})
        task=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general"))["message_id"]
        other=self.assert_ok(self.admin("fixture_create_task",h,ws,path="hidden"))["message_id"]
        self.assertEqual(self.ok(reader,"task_get",{"id":task})["task"]["id"],task)
        self.denied(reader,"task_get",{"id":other},"not_found")
        self.denied(reader,"post",{"channel":"general","text":"read only"},"forbidden")
        self.denied(reader,"workspace_get",{},"forbidden")
        self.assertEqual(self.response("mcp_revoke",oauth_input=urlencode(dict(client_id=self.client,token=writer)))["status"],200)
        self.assertEqual(self.request(writer,"tools/list")[0],401)
    def test_exact_domain_scope_checks(self):
        h,ws,g,ch,hidden=self.setup_live()
        own=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general"))["message_id"]
        other=self.assert_ok(self.admin("fixture_create_task",h,ws,path="hidden"))["message_id"]
        reader=self.issue_scope(h,ws,g,["task:read"])
        self.assertEqual([x["id"] for x in self.ok(reader,"tasks_list")["tasks"]],[own])
        self.assertEqual([x["id"] for x in self.ok(reader,"tasks_list",{"channel":"general"})["tasks"]],[own])
        self.denied(reader,"tasks_list",{"channel":"hidden"},"not_found")
        self.denied(reader,"thread_get",{"id":own},"forbidden")
        directory=self.issue_scope(h,ws,g,["actor:read"])
        names={x["name"] for x in self.rpc(directory,"tools/list")["result"]["tools"]}
        self.assertEqual(names,{"board_actors_list"})
        self.assertEqual({x["kind"] for x in self.ok(directory,"actors_list",{"channel":"general"})["actors"]},{"human","agent"})
        self.denied(directory,"actors_list",{"channel":"hidden"},"not_found")
        self.denied(directory,"workspace_get",{},"forbidden")
        follower=self.issue_scope(h,ws,g,["inbox:read","inbox:write"])
        self.assertTrue(self.ok(follower,"follow",{"channel":"general"})["changed"])
        self.assertTrue(self.ok(follower,"follow",{"thread":own})["changed"])
        self.denied(follower,"follow",{"channel":"hidden"},"not_found")
        self.denied(follower,"follow",{"thread":other},"not_found")
        follows={(f["kind"],f["channel"],f["thread"]) for f in self.ok(follower,"follows_list")["follows"]}
        self.assertEqual(follows,{("channel","general",None),("thread","general",own)})
        self.denied(follower,"thread_get",{"id":own},"forbidden")
    def test_inbox_explicit_actions_and_scope(self):
        h,ws,g,ch,hidden=self.setup_live()
        writer=self.issue_scope(h,ws,g,SCOPES)
        first_actor=self.agent
        # Passive own posts are not arrivals; explicit add and mark-unread are.
        own=self.ok(writer,"post",{"channel":"general","text":"Own note","idempotencyKey":"inbox-own"})["message_id"]
        self.assertEqual(self.ok(writer,"inbox_list")["items"],[])
        added=self.ok(writer,"inbox_add",{"id":own})["item"]
        self.assertEqual((added["reasons"],added["unread_count"],added["unread_from"]),(["added"],1,own))
        marked=self.ok(writer,"inbox_mark",{"id":own})["item"]
        self.assertEqual((marked["unread_count"],marked["unread_from"]),(0,None))
        self.assertEqual(self.ok(writer,"inbox_mark",{"id":own})["item"]["version"],marked["version"])
        unread=self.ok(writer,"inbox_mark",{"id":own,"unread":True})["item"]
        self.assertEqual((unread["unread_count"],unread["unread_from"]),(1,own))
        self.denied(writer,"inbox_read",{"id":own,"version":marked["version"]},"revision_conflict")
        self.assertEqual(self.ok(writer,"inbox_read",{"id":own,"version":unread["version"]})["item"]["unread_count"],0)
        reply=self.ok(writer,"reply",{"parent":own,"text":"My reply","idempotencyKey":"inbox-own-reply"})["message_id"]
        solo=self.ok(writer,"inbox_add",{"id":reply})["item"]
        self.assertEqual((solo["root"],solo["reply"],solo["unread_from"],solo["unread_count"]),(own,reply,reply,1))
        self.ok(writer,"inbox_mark",{"id":reply})
        again=self.ok(writer,"inbox_mark",{"id":reply,"unread":True})["item"]
        self.assertEqual((again["unread_count"],again["unread_from"]),(1,reply))
        # A separate actor has an actual inbox-only grant, not merely a narrowed
        # token of a board:read grant. Inboxes and message content stay separate.
        scopes=["inbox:read","inbox:write"]
        c=self.assert_ok(self.call("fixture_dcr",cursor_key=m4.CURSOR,redirect=a5.REDIRECT,scopes=scopes))
        self.client,self.agent=c["token"],c["actor"]
        self.assertNotEqual(first_actor,self.agent)
        grant=self.assert_ok(self.admin("grant",h,ws,agent=self.agent,owner=h["user"],scopes=scopes,channels=[ch]))["grant_id"]
        reader=self.issue_scope(h,ws,grant,scopes)
        self.assertEqual(self.ok(reader,"inbox_list")["items"],[])
        quiet=self.ok(writer,"post",{"channel":"general","text":"No follow yet","idempotencyKey":"inbox-quiet"})["message_id"]
        self.denied(reader,"inbox_mark",{"id":quiet},"not_in_inbox")
        self.assertFalse(self.ok(reader,"inbox_remove",{"id":quiet})["changed"])
        marked_quiet=self.ok(reader,"inbox_add",{"id":quiet})["item"]
        self.assertEqual(marked_quiet["unread_from"],quiet)
        self.assertEqual(self.ok(reader,"follows_list")["follows"],[])
        silent=self.ok(writer,"reply",{"parent":quiet,"text":"Still no follow","idempotencyKey":"inbox-quiet-reply"})["message_id"]
        self.assertEqual(self.ok(reader,"inbox_list")["items"][0]["unread_count"],1)
        separate=self.ok(reader,"inbox_add",{"id":silent})["item"]
        self.assertEqual((separate["root"],separate["reply"],separate["unread_from"]),(quiet,silent,silent))
        self.assertEqual(len(self.ok(reader,"inbox_list")["items"]),2)
        self.assertTrue(self.ok(reader,"inbox_remove",{"id":silent})["changed"])
        self.assertTrue(self.ok(reader,"inbox_remove",{"id":quiet})["changed"])
        self.assertTrue(self.ok(reader,"follow",{"channel":"general"})["changed"])
        post=self.ok(writer,"post",{"channel":"general","text":"For the inbox","idempotencyKey":"inbox-other","labels":{"test":"inbox"}})["message_id"]
        found=self.ok(reader,"inbox_list",{"label":"test=inbox"})["items"]
        self.assertEqual(len(found),1)
        self.assertEqual((found[0]["root"],found[0]["unread_count"],found[0]["reasons"]),(post,1,["channel"]))
        self.denied(reader,"thread_get",{"id":post},"forbidden")
        before=self.ok(reader,"inbox_mark",{"id":post})["item"]
        merged=self.ok(reader,"inbox_add",{"id":post})["item"]
        self.assertEqual((merged["reasons"],merged["unread_count"],merged["at_ms"]),(["channel","added"],0,before["at_ms"]))
        self.assertGreater(merged["version"],before["version"])
        self.assertEqual(self.ok(reader,"inbox_add",{"id":post})["item"],merged)
        hidden_id=self.assert_ok(self.admin("fixture_create_task",h,ws,path="hidden"))["message_id"]
        self.denied(reader,"inbox_add",{"id":hidden_id},"not_found")
        self.denied(reader,"inbox_mark",{"id":hidden_id},"not_found")
        self.assertNotIn(post,{x["root"] for x in self.ok(writer,"inbox_list")["items"]})
        from datetime import datetime,timedelta,timezone
        until=(datetime.now(timezone.utc)+timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertIsNotNone(self.ok(reader,"inbox_snooze",{"id":post,"until":until})["item"]["snoozed_until_ms"])
        self.assertEqual(self.ok(reader,"inbox_list")["items"],[])
        self.assertEqual([x["root"] for x in self.ok(reader,"inbox_list",{"state":"snoozed"})["items"]],[post])
        response=self.ok(writer,"reply",{"parent":post,"text":"An arrival","idempotencyKey":"inbox-other-reply"})["message_id"]
        woke=self.ok(reader,"inbox_list")["items"][0]
        self.assertEqual((woke["root"],woke["unread_count"],woke["unread_from"],woke["snoozed_until_ms"]),(post,1,response,None))
        self.ok(reader,"inbox_snooze",{"id":post,"until":until})
        self.assertIsNone(self.ok(reader,"inbox_unsnooze",{"id":post})["item"]["snoozed_until_ms"])
        self.denied(reader,"inbox_snooze",{"id":post,"until":"2001-01-01T00:00:00Z"},"invalid_request")
        self.assertTrue(self.ok(reader,"inbox_remove",{"id":response})["changed"])
        self.assertFalse(self.ok(reader,"inbox_remove",{"id":post})["changed"])
        self.assertEqual(self.ok(reader,"inbox_list")["items"],[])
        after=self.ok(writer,"reply",{"parent":post,"text":"Another arrival","idempotencyKey":"inbox-other-again"})["message_id"]
        restored=self.ok(reader,"inbox_list")["items"][0]
        self.assertEqual((restored["root"],restored["unread_count"],restored["unread_from"]),(post,1,after))
        # Exclusion is remembered even for a channel-only follow. A mention
        # reopens the thread, and the intervening unsent reply is not news.
        self.ok(reader,"inbox_mark",{"id":post})
        self.assertTrue(self.ok(reader,"unfollow",{"thread":post})["changed"])
        self.assertFalse(self.ok(reader,"unfollow",{"thread":post})["changed"])
        self.ok(writer,"reply",{"parent":post,"text":"Not for them","idempotencyKey":"inbox-left"})
        self.assertEqual(self.ok(reader,"inbox_list")["items"][0]["unread_count"],0)
        named=self.ok(writer,"reply",{"parent":post,"text":f"Please look @[{self.agent}]","idempotencyKey":"inbox-mentioned"})["message_id"]
        mentioned=self.ok(reader,"inbox_list")["items"][0]
        self.assertEqual((mentioned["unread_count"],mentioned["unread_from"]),(1,named))
        self.assertIn("mention",mentioned["reasons"])
        next_id=self.ok(writer,"reply",{"parent":post,"text":"Next for them","idempotencyKey":"inbox-mentioned-next"})["message_id"]
        latest=self.ok(reader,"inbox_list")["items"][0]
        self.assertEqual((latest["unread_count"],latest["unread_from"]),(2,named))
        self.assertIn("thread",latest["reasons"])
        partial=self.ok(reader,"inbox_mark",{"id":named})["item"]
        self.assertEqual((partial["unread_count"],partial["unread_from"]),(1,next_id))
        self.assertEqual(self.ok(reader,"inbox_mark",{"id":post})["item"]["unread_count"],0)
        self.assertEqual(self.ok(reader,"inbox_list",{"state":"unread"})["items"],[])
        self.assertEqual([x["root"] for x in self.ok(reader,"inbox_list",{"state":"read"})["items"]],[post])
        self.assertTrue(self.ok(reader,"unfollow",{"channel":"general"})["changed"])
        mention_root=self.ok(writer,"post",{"channel":"general","text":f"Another for @[{self.agent}]","idempotencyKey":"inbox-named-root","labels":{"test":"inbox"}})["message_id"]
        self.ok(writer,"reply",{"parent":mention_root,"text":f"One more for @[{self.agent}]","idempotencyKey":"inbox-named-root-next"})
        mentioned_items=[x for x in self.ok(reader,"inbox_list")["items"] if x["root"]==mention_root]
        self.assertEqual(len(mentioned_items),1)
        self.assertEqual((mentioned_items[0]["unread_from"],mentioned_items[0]["unread_count"]),(mention_root,2))
        page=self.ok(reader,"inbox_list",{"label":"test=inbox","limit":1})
        self.assertEqual([x["root"] for x in page["items"]],[mention_root])
        self.assertIsNotNone(page["nextCursor"])
        older=self.ok(reader,"inbox_list",{"label":"test=inbox","limit":1,"cursor":page["nextCursor"]})
        self.assertEqual([x["root"] for x in older["items"]],[post])
        self.assertNotIn(mention_root,{x["root"] for x in self.ok(writer,"inbox_list")["items"]})
    def test_revoked_token_and_claim(self):
        h,ws,g,ch,hidden=self.setup_live()
        token=self.issue_scope(h,ws,g,SCOPES)
        task=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general",agent=self.agent))["message_id"]
        wrong=self.assert_ok(self.admin("fixture_create_task",h,ws,path="hidden"))["message_id"]
        self.denied(token,"task_claim",{"id":wrong},"not_found")
        proof=self.ok(token,"task_claim",{"id":task,"lease":3600})
        self.tokens.append(proof["token"])
        self.assertEqual(proof["task"]["claim"]["actor"],self.agent)
        self.assertNotIn(proof["token"],json.dumps(self.ok(token,"task_get",{"id":task})))
        ep={"id":task,"token":proof["token"],"epoch":proof["epoch"]}
        self.assertEqual(self.ok(token,"task_renew",dict(ep,lease=30))["task"]["claim"]["until_ms"],proof["task"]["claim"]["until_ms"])
        self.assertEqual(self.response("mcp_revoke",oauth_input=urlencode(dict(client_id=self.client,token=token)))["status"],200)
        st,head,body=self.request(token,"tools/call",dict(name="board_task_complete",arguments=ep))
        self.assertEqual(st,401)
        self.assertIn("invalid_token",head["www-authenticate"])
        self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(task,)),[("claimed",)])
    def test_profile_workspace_metadata(self):
        # Same actual signed human can own more than one board. Test the
        # shared storage projection directly through an authenticated fixture
        # port, without extending unreviewed browser profile endpoints.
        h,ws=self.bootstrap()
        other="fixture-second-workspace"
        self.assert_ok(self.admin("fixture_profile_workspace",h,other))
        def selected(place,claim):
            return self.assert_ok(self.admin("fixture_profile_select",h,place,prefix=claim))
        a=selected(ws,'Shared;avatar="https://fixture.invalid/a"')
        a_child=selected(ws,"Shared/Run")
        b_child=selected(other,"shared/run")
        self.assertEqual(a_child["actor"],b_child["actor"])
        self.assertEqual((a_child["paths"][1],a_child["binding"]),("Shared","https://fixture.invalid/a"))
        self.assertEqual((b_child["paths"][1],b_child["binding"]),("shared",None))
        # Separate workspace styling doesn't track or overwrite first board.
        selected(other,'SHARED;avatar="https://fixture.invalid/b"')
        b2=selected(other,"SHARED/run")
        self.assertEqual((b2["paths"][1],b2["binding"]),("SHARED","https://fixture.invalid/b"))
        a2=selected(ws,"Shared/run")
        self.assertEqual((a2["paths"][1],a2["binding"]),("Shared","https://fixture.invalid/a"))
        self.assertEqual(self.sql("SELECT avatar,display_name FROM actors WHERE actor_id=?",(a_child["actor"],)),[(None,"shared")])
        self.assertEqual(self.sql("SELECT count(*) FROM actor_profiles WHERE profile_actor_id=?",(a_child["actor"],)),[(1,)])
        self.assertEqual(self.sql("SELECT count(*) FROM workspace_profiles WHERE profile_actor_id=?",(a_child["actor"],)),[(2,)])
    def test_profiles_and_blind_authorization(self):
        h,ws,g,ch,hidden=self.setup_live()
        full=self.issue_scope(h,ws,g,SCOPES)
        blind=self.issue_scope(h,ws,g,["message:write"])
        def prof(token,name,args,profile,code=None):
            header={"X-Board-Profile":profile} if profile is not None else {}
            status,_,body=self.request(token,"tools/call",dict(name="board_"+name,arguments=args),extra=header)
            self.assertEqual(status,200,body)
            result=body["result"]
            if code is not None:
                self.assertTrue(result["isError"],result)
                self.assertEqual(result["content"][0]["text"],code)
                self.assertNotIn("structuredContent",result)
                return None
            self.assertFalse(result["isError"],result)
            return result["structuredContent"]
        def post(profile,token=full,key="same-profile-key",channel="general"):
            return prof(token,"post",dict(channel=channel,text="profile payload",idempotencyKey=key),profile)
        self.assertEqual(self.request(full,"tools/list",extra={"X-Board-Profile":"../invalid"})[0],400)
        self.assertEqual(self.request(full,"tools/list",extra={"X-Board-Profile":'bot;avatar="javascript:alert(1)"'})[0],400)
        # Read-only selection never creates storage, nor does a denied write.
        self.assertEqual(self.request(full,"tools/list",extra={"X-Board-Profile":"Unused/child"})[0],200)
        self.assertEqual(self.sql("SELECT count(*) FROM actor_profiles"),[(0,)])
        prof(full,"post",dict(channel="hidden",text="denied"),"Denied/child","not_found")
        self.assertEqual(self.sql("SELECT count(*) FROM actor_profiles"),[(0,)])
        # Unsupported upstream request attenuation cannot be silently ignored.
        for header in ("X-Board-Can","X-Board-Scope"):
            request=dict(name="board_post",arguments=dict(channel="general",text="must not execute"))
            self.assertEqual(self.request(full,"tools/call",request,extra={header:'{"*":[]}',"X-Board-Profile":"bot"})[0],400)
        self.assertEqual(self.sql("SELECT count(*) FROM messages"),[(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM actor_profiles"),[(0,)])
        root=post(None)["message_id"]
        top=post('Bot;avatar="https://example.invalid/avatar.png"')["message_id"]
        child=post("bOt/One")["message_id"]
        self.assertEqual(post("BOT/one"),dict(message_id=child,replayed=True))
        sibling=post("bot/two",key="sibling")["message_id"]
        self.assertEqual(len({root,top,child,sibling}),4)
        prof(full,"message_edit",dict(id=top,text="parent denied",revision=1),"bot/one","forbidden")
        prof(full,"message_delete",dict(id=sibling,revision=1),"bot/one","forbidden")
        prof(full,"message_edit",dict(id=root,text="root denied",revision=1),"bot","forbidden")
        prof(full,"label",dict(id=sibling,set={"board.author.model":"wrong"}),"bot/one","forbidden")
        self.assertTrue(prof(full,"label",dict(id=child,set={"board.author.model":"ok"}),"bot")["changed"])
        self.assertEqual(prof(full,"message_edit",dict(id=child,text="ancestor allowed",revision=1),"bot")["revision"],2)
        self.assertEqual(prof(full,"message_edit",dict(id=sibling,text="root allowed",revision=1),None)["revision"],2)
        view=self.ok(full,"thread_get",dict(id=child))["root"]
        self.assertEqual((view["actor_id"],view["principal_actor_id"],view["profile"]),(self.agent+"+bot/one",self.agent,"bot/one"))
        self.assertEqual(self.sql("SELECT actor_id FROM events WHERE subject_id=? AND kind='message.created'",(child,)),[(self.agent+"+bot/one",)])
        self.assertEqual(self.sql("SELECT principal_actor_id,profile_path,parent_path FROM actor_profiles ORDER BY profile_path"),[(self.agent,"bot",None),(self.agent,"bot/one","bot"),(self.agent,"bot/two","bot")])
        self.assertEqual(self.sql("SELECT avatar FROM workspace_profiles WHERE workspace_id=? AND profile_actor_id=?",(ws,self.agent+"+bot/one")),[("https://example.invalid/avatar.png",)])
        handle=self.sql("SELECT handle FROM actors WHERE actor_id=?",(self.agent,))[0][0]
        visible=lambda prefix:{a["id"] for a in self.ok(full,"actors_list",dict(channel="general",prefix=prefix))["actors"]}
        self.assertIn(self.agent+"+bot",visible(handle+"/"));self.assertNotIn(self.agent+"+bot/one",visible(handle+"/"))
        self.assertEqual(visible(handle+"/bot/"),{self.agent+"+bot/one",self.agent+"+bot/two"})
        exact=lambda **f:{a["id"] for a in self.ok(full,"actors_list",dict(channel="general",**f))["actors"]}
        self.assertEqual(exact(id=[self.agent+"+bot/one"]),{self.agent+"+bot/one"})
        self.assertEqual(exact(handle=[handle+"/BOT/TWO"],bare=["bot/one"]),{self.agent+"+bot/one",self.agent+"+bot/two"})
        # Name lookup never bypasses visibility. A separately granted actor
        # who wrote only in the hidden channel must not appear even by ID.
        saved=(self.client,self.agent)
        second=self.assert_ok(self.call("fixture_dcr",cursor_key=m4.CURSOR,redirect=a5.REDIRECT,scopes=SCOPES))
        self.client,self.agent=second["token"],second["actor"]
        other_grant=self.assert_ok(self.admin("grant",h,ws,agent=self.agent,owner=h["user"],scopes=SCOPES,channels=[hidden]))["grant_id"]
        hidden_token=self.issue_scope(h,ws,other_grant,SCOPES)
        hidden_actor=self.agent+"+hidden/child"
        prof(hidden_token,"post",dict(channel="hidden",text="private profile"),"Hidden/child")
        self.client,self.agent=saved
        self.assertEqual(exact(id=[hidden_actor]),set())
        self.assertEqual(exact(bare=["hidden/child"]),set())
        # A readable historical post stays unreadable to a post-only token;
        # own originally blind messages can be replayed and edited/deleted.
        prof(blind,"message_edit",dict(id=child,text="not originally blind",revision=2),"bot","not_found")
        blind_post=post("bot/one",blind,key="blind")["message_id"]
        self.assertEqual(self.sql("SELECT blind FROM messages WHERE message_id=?",(blind_post,)),[(True,)])
        self.assertEqual(post("bot/one",blind,key="blind"),dict(message_id=blind_post,replayed=True))
        prof(blind,"message_edit",dict(id=blind_post,text="sibling blocked",revision=1),"bot/two","not_found")
        self.assertEqual(prof(blind,"message_edit",dict(id=blind_post,text="blind own update",revision=1),"bot")["revision"],2)
        self.assertTrue(prof(blind,"message_delete",dict(id=blind_post,revision=2),"bot/one")["changed"])
        self.assertEqual(self.sql("SELECT blind,deleted FROM messages WHERE message_id=?",(blind_post,)),[(True,True)])
        # Same idempotency key/profile cannot grant a credential for the
        # selected actor; profile actor registration is attribution only.
        self.assertEqual(self.sql("SELECT count(*) FROM credentials WHERE actor_id IN (SELECT profile_actor_id FROM actor_profiles)"),[(0,)])
        prof(full,"inbox_list",{},"bot","forbidden")
    def test_transport_fail_closed(self):
        h,ws,g,ch,hidden=self.setup_live()
        token=self.issue_scope(h,ws,g,["board:read"])
        for bad in (None,"bogus",h["token"]):
            st,head,body=self.request(bad,"tools/list")
            self.assertEqual(st,401)
            self.assertIn("resource_metadata",head["www-authenticate"])
            if bad is None:self.assertNotIn("invalid_token",head["www-authenticate"])
            else:self.assertIn("invalid_token",head["www-authenticate"])
        self.assertEqual(self.request(token,"tools/list",extra={"Origin":"https://attacker.invalid"})[0],403)
        self.assertEqual(self.request(token,"tools/list",http_method="GET")[0],405)
        self.assertEqual(self.request(token,"tools/list",http_method="DELETE")[0],405)
        self.assertEqual(self.request(token,"tools/list",extra={"Content-Type":"text/plain"})[0],415)
        self.assertEqual(self.request(token,"tools/list",raw=b"{bad json")[0],400)
        self.assertEqual(self.request(token,"tools/list",extra={"Mcp-Method":"ping"})[0],400)
        status,head,wire=self.request(token,"tools/call",{"name":"board_not_real","arguments":{}})
        self.assertIn(status,(200,400));self.assertEqual(wire["error"]["code"],-32602)
        self.assertEqual(self.sql("SELECT count(*) FROM messages"),[(0,)])
        self.assertTrue(self.assert_ok(self.admin("revoke_grant",h,ws,grant=g))["changed"])
        self.assertEqual(self.request(token,"tools/list")[0],401)

if __name__=="__main__":
    tests=unittest.TestSuite(NativeMcp(n) for n in NAMES)
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
