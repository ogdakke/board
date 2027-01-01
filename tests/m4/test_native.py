"""Actual signed A2/A4/A5 OAuth + M1/M4 native SQLite producer fixture."""
import base64, hashlib, importlib.util, json, os, subprocess, sys, unittest
from pathlib import Path
from urllib.parse import parse_qs,urlsplit,urlencode
spec=importlib.util.spec_from_file_location("a5_durable",Path(__file__).parents[1]/"a5"/"durable"/"test_native.py")
a5=importlib.util.module_from_spec(spec);spec.loader.exec_module(a5)
CURSOR=base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode().rstrip("=")
META={"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}}
SCOPES=["board:read","message:write","task:read","task:work","events:read","inbox:read","inbox:write","interaction:write","actor:read","task:manage"]

class NativeTools(a5.DurableOAuth):
    def setUp(self):
        super().setUp()
        self.wire=[]
    def tearDown(self):
        # Actual responses only; never persist opaque proofs or tokens.
        # Optional pinned core schema is supplied offline by C6 fixture.
        path=os.environ.get("M4_CORE_SCHEMA") or str(Path(__file__).with_name("core.json"))
        if Path(path).is_file() and self.wire:
            p=subprocess.run([os.environ.get("M4_SCHEMA_PYTHON","python3"),str(Path(__file__).with_name("validate_wire.py")),path],input=json.dumps(self.wire),text=True,capture_output=True,timeout=30)
            self.assertEqual(p.returncode,0,"actual pinned C6 response schema validation failed")

    def setup_m4(self):
        h,ws=self.bootstrap()
        ch=self.assert_ok(self.admin("create_channel",h,ws,path="general"))["channel_id"]
        other=self.assert_ok(self.admin("create_channel",h,ws,path="hidden"))["channel_id"]
        client=self.assert_ok(self.call("fixture_dcr",cursor_key=CURSOR,redirect=a5.REDIRECT,scopes=SCOPES))
        self.client,self.agent=client["token"],client["actor"]
        grant=self.assert_ok(self.admin("grant",h,ws,agent=self.agent,owner=h["user"],scopes=SCOPES,channels=[ch]))["grant_id"]
        return h,ws,grant,ch,other
    def issue_scope(self,h,ws,g,scopes):
        q,verifier=self.query(client_id=self.client,scope=" ".join(scopes))
        p=self.response("mcp_preview",oauth_input=urlencode(q))
        self.assertEqual(p["client_id"],self.client)
        a=self.approve(h,ws,g,q)
        self.assertEqual(a["status"],303)
        code=parse_qs(urlsplit(dict(a["headers"])["Location"]).query)["code"][0]
        t=self.response("mcp_token",oauth_input=self.form(q,code,verifier))
        self.assertEqual(t["status"],200)
        return t["body"]["access_token"]
    def rpc(self,token,method,**params):
        payload={"jsonrpc":"2.0","id":9,"method":method,"params":{"_meta":META,**params}}
        result=self.assert_ok(self.call("m4_rpc",access="Bearer "+token,rpc=json.dumps(payload),cursor_key=CURSOR))
        wire=result["oauth"]
        if isinstance(wire,dict) and "result" in wire:
            schema={"server/discover":"DiscoverResultResponse","tools/list":"ListToolsResultResponse","tools/call":"CallToolResultResponse"}.get(method)
            if schema:self.wire.append((schema,wire,params.get("name")))
        return wire
    def tool(self,token,name,args=None):
        p=self.rpc(token,"tools/call",name="board_"+name,arguments=args or {})
        self.assertIn("result",p,p)
        return p["result"]
    def ok(self,token,name,args=None):
        r=self.tool(token,name,args)
        self.assertFalse(r["isError"],r["content"])
        self.assertEqual(r["resultType"],"complete")
        return r["structuredContent"]
    def denied(self,token,name,args,code):
        r=self.tool(token,name,args)
        self.assertTrue(r["isError"]);self.assertEqual(r["content"][0]["text"],code)
        self.assertNotIn("structuredContent",r)
    def test_scoped_discovery_post_thread_provenance(self):
        h,ws,g,ch,other=self.setup_m4()
        read=self.issue_scope(h,ws,g,["board:read"])
        self.assertEqual(self.rpc(read,"server/discover")["result"]["capabilities"],{"tools":{}})
        tools=self.rpc(read,"tools/list")["result"]
        self.assertEqual((tools["cacheScope"],tools["ttlMs"],tools["resultType"]),("private",0,"complete"))
        self.assertEqual(set(x["name"] for x in tools["tools"]),{"board_guide","board_workspace_get","board_channels_list","board_channel_messages","board_search","board_thread_get","board_schemas_list","board_schema_get","board_identity_get"})
        self.denied(read,"post",{"channel":"general","text":"read token"},"forbidden")
        full=self.issue_scope(h,ws,g,SCOPES)
        tools=self.rpc(full,"tools/list")["result"]["tools"]
        self.assertEqual(len(tools),44)
        self.assertIn("name: plasma",self.ok(read,"guide")["guide"])
        for t in tools:
            self.assertEqual(t["inputSchema"]["$schema"],"https://json-schema.org/draft/2020-12/schema")
            self.assertFalse(t["inputSchema"]["additionalProperties"])
        self.assertEqual(self.ok(full,"workspace_get")["workspace"]["id"],ws)
        self.assertEqual([x["path"] for x in self.ok(full,"channels_list")["channels"]],["general"])
        self.denied(full,"post",{"channel":"hidden","text":"hidden"},"not_found")
        self.denied(full,"post",{"channel":"absent","text":"hidden"},"not_found")
        self.assertEqual(self.rpc(full,"tools/call",name="board_post",arguments={"channel":"general","text":"bad","workspace":"other"})["error"]["code"],-32602)
        self.assertEqual(self.rpc(full,"tools/call",name="board_delete",arguments={})["error"]["code"],-32602)
        args={"channel":"general","text":"agent root","idempotencyKey":"same"}
        root=self.ok(full,"post",args);self.assertFalse(root["replayed"])
        self.assertEqual(self.ok(full,"post",args),{"message_id":root["message_id"],"replayed":True})
        self.assertEqual(self.ok(full,"post",dict(args,text="changed")),{"message_id":root["message_id"],"replayed":True})
        rid=root["message_id"]
        self.denied(full,"reply",{"parent":rid,"text":"different place","idempotencyKey":"same"},"duplicate_id")
        reply=self.ok(full,"reply",{"parent":rid,"text":"agent reply","after":rid})["message_id"]
        self.denied(full,"reply",{"parent":rid,"text":"race","after":rid},"newer_message")
        hits=self.ok(full,"search",{"query":"agent","limit":1})
        self.assertEqual([m["id"] for m in hits["messages"]],[reply])
        self.assertIsNone(hits["nextCursor"])
        self.denied(full,"search",{"channel":"hidden","query":"agent"},"not_found")
        self.denied(read,"tasks_list",{},"forbidden")
        nested=self.ok(full,"reply",{"parent":reply,"text":"nested","after":reply})["message_id"]
        rows=self.sql("SELECT message_id,actor_id,credential_id,grant_id,on_behalf_of_user_id,root_id,reply_to_id FROM messages ORDER BY created_ms")
        self.assertEqual([r[0] for r in rows],[rid,reply,nested])
        credential=self.sql("SELECT credential_id FROM credentials WHERE kind='board-access' AND digest_or_issuer_ref=?",(hashlib.sha256(b"board-mcp:access\0"+full.encode()).hexdigest(),))[0][0]
        self.assertTrue(all(r[1:5]==(self.agent,credential,g,h["user"]) for r in rows))
        self.assertEqual(rows[1][5:],(rid,None));self.assertEqual(rows[2][5:],(rid,reply))
        channel=self.ok(full,"channel_messages",{"channel":"general","limit":2})
        self.assertEqual([x["id"] for x in channel["messages"]],[rid,reply])
        page=self.ok(full,"channel_messages",{"channel":"general","limit":2,"cursor":channel["nextCursor"]})
        self.assertEqual([x["id"] for x in page["messages"]],[nested]);self.assertIsNone(page["nextCursor"])
        self.denied(full,"channel_messages",{"channel":"hidden"},"not_found")
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE kind='message.created'"),[(3,)])
        thread=self.ok(full,"thread_get",{"id":rid,"limit":1})
        self.assertEqual(thread["root"]["id"],rid);self.assertEqual(thread["replies"][0]["id"],reply)
        self.assertNotIn(credential,json.dumps(thread))
        cursor=thread["nextCursor"];self.assertTrue(cursor)
        self.assertEqual(self.ok(full,"thread_get",{"id":rid,"limit":1,"cursor":cursor})["replies"][0]["id"],nested)
        self.denied(read,"thread_get",{"id":rid,"cursor":cursor},"invalid_request")
        self.assertTrue(self.response("mcp_revoke",oauth_input=urlencode(dict(client_id=self.client,token=full)))["status"]==200)
        denied=self.rpc(full,"tools/list");self.assertNotIn("result",denied)
    def test_coordinate_graph(self):
        h,ws,g,ch,other=self.setup_m4()
        worker=self.issue_scope(h,ws,g,SCOPES[:-1])
        tok=self.issue_scope(h,ws,g,SCOPES)
        people=self.ok(tok,"actors_list",{"channel":"general"})["actors"]
        self.assertEqual({p["kind"] for p in people},{"human","agent"})
        self.denied(tok,"actors_list",{"channel":"hidden"},"not_found")
        human=next(p["id"] for p in people if p["kind"]=="human")
        checkpoint=self.ok(tok,"events_replay",{"start":"checkpoint"})
        self.assertEqual(checkpoint["events"],[])
        first=dict(channel="general",text=f"first step @[{human}]",idempotencyKey="first")
        self.denied(worker,"task_create",first,"forbidden")
        self.denied(tok,"task_create",dict(first,channel="hidden"),"not_found")
        self.denied(tok,"task_create",dict(first,needs=["missing"]),"invalid_request")
        self.assertEqual(self.sql("SELECT count(*) FROM messages"),[(0,)])
        a=self.ok(tok,"task_create",first)["task"]
        self.assertEqual(self.sql("SELECT actor_id,unread_count FROM inbox"),[(human,1)])
        self.assertEqual(a["by"],self.agent)
        self.assertEqual(a["state"],"ready")
        self.assertTrue(self.ok(tok,"task_create",first)["replayed"])
        self.assertEqual(self.ok(tok,"task_create",dict(first,text="different"))["task"]["id"],a["id"])
        b=self.ok(tok,"task_create",dict(first,idempotencyKey="second",text="next",needs=[a["id"]]))["task"]
        self.assertEqual(b["state"],"waiting")
        self.denied(tok,"task_needs",dict(id=a["id"],needs=[b["id"]]),"invalid_request")
        self.assertEqual(self.ok(tok,"task_assign",dict(id=b["id"],assigned=self.agent))["task"]["assigned"],self.agent)
        # Assigning one's own task to one's exact actor is not news.
        self.assertEqual(self.ok(tok,"inbox_list")["items"],[])
        page=self.ok(tok,"events_replay",{"cursor":checkpoint["cursor"],"limit":1})
        self.assertEqual([x["kind"] for x in page["events"]],["message.created"])
        more=self.ok(tok,"events_replay",{"cursor":page["cursor"]})
        self.assertIn("task.assigned",[e["kind"] for e in more["events"]])
        self.assertNotIn(page["events"][0]["id"],[e["id"] for e in more["events"]])
        self.assertEqual(self.ok(tok,"events_replay",{"cursor":more["cursor"]})["events"],[])
        self.denied(tok,"events_replay",{"cursor":"broken"},"cursor_invalid")
        proof=self.ok(worker,"task_claim_ready",{})["claim"]
        self.assertEqual(proof["task"]["id"],a["id"])
        self.ok(worker,"task_complete",dict(id=a["id"],token=proof["token"],epoch=proof["epoch"]))
        self.assertEqual(self.ok(tok,"task_get",dict(id=b["id"]))["task"]["state"],"ready")
        self.assertEqual(self.ok(tok,"task_needs",dict(id=b["id"],needs=[]))["task"]["needs"],[])
        human=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general"))["message_id"]
        self.denied(tok,"task_assign",dict(id=human,assigned=self.agent),"forbidden")
    def test_edit_react_delete_and_task_recovery(self):
        h,ws,g,ch,other=self.setup_m4();tok=self.issue_scope(h,ws,g,SCOPES)
        reader=self.issue_scope(h,ws,g,["board:read"]);writer=self.issue_scope(h,ws,g,["board:read","message:write"])
        names={x["name"] for x in self.rpc(writer,"tools/list")["result"]["tools"]}
        self.assertLessEqual({"board_message_edit","board_message_delete"},names);self.assertFalse({"board_react","board_unreact","board_task_cancel"}&names)
        mid=self.ok(writer,"post",dict(channel="general",text="frist draft",idempotencyKey="e1"))["message_id"]
        edit=dict(id=mid,text="first draft",revision=1)
        for t,name,args in ((reader,"message_edit",edit),(reader,"message_delete",dict(id=mid,revision=1)),(writer,"react",dict(id=mid,emoji="eyes")),(writer,"task_cancel",dict(id=mid,reason="x"))):self.denied(t,name,args,"forbidden")
        done=self.ok(writer,"message_edit",edit);self.assertEqual((done["message_id"],done["changed"],done["revision"]),(mid,True,2))
        self.denied(writer,"message_edit",edit,"revision_conflict");self.denied(writer,"message_delete",dict(id=mid,revision=1),"revision_conflict")
        root=self.ok(reader,"thread_get",{"id":mid})["root"];self.assertEqual((root["text"],root["reactions"],root["reactions_more"]),("first draft",[],False))
        self.assertEqual([m["id"] for m in self.ok(reader,"search",{"query":"first"})["messages"]],[mid]);self.assertEqual(self.ok(reader,"search",{"query":"frist"})["messages"],[])
        # Mentions still require their own scope on edit, but the upstream
        # passive inbox fold only consumes new posts, not edited prose.
        human=self.sql("SELECT actor_id FROM actors WHERE kind='human'")[0][0]
        self.denied(writer,"message_edit",dict(id=mid,text=f"hi @[{human}]",revision=2),"forbidden");self.assertEqual(self.sql("SELECT count(*) FROM inbox"),[(0,)])
        self.ok(tok,"message_edit",dict(id=mid,text=f"hi @[{human}]",revision=2))
        self.assertEqual(self.sql("SELECT actor_id FROM mentions WHERE message_id=?",(mid,)),[(human,)])
        self.assertEqual(self.sql("SELECT count(*) FROM inbox"),[(0,)])
        # Reactions are per agent, idempotent, and emit one event per change.
        react=dict(id=mid,emoji="white_check_mark")
        self.assertEqual([self.ok(tok,"react",react)["changed"] for _ in range(2)],[True,False])
        self.assertEqual(self.ok(reader,"thread_get",{"id":mid})["root"]["reactions"],[{"emoji":"check","actor_id":self.agent}])
        self.assertEqual([self.ok(tok,"unreact",react)["changed"] for _ in range(2)],[True,False])
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE kind='message.reaction.changed'"),[(2,)])
        self.denied(tok,"react",dict(id=mid,emoji="Not An Emoji"),"invalid_request")
        for i in range(21):self.ok(tok,"react",dict(id=mid,emoji=f"custom_{i:02d}"))
        many=self.ok(reader,"channel_messages",{"channel":"general"})["messages"][0];self.assertEqual((len(many["reactions"]),many["reactions_more"]),(20,True))
        # Never another author, hidden channel or the granting human's rights.
        theirs=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general"))["message_id"];hidden=self.assert_ok(self.admin("fixture_create_task",h,ws,path="hidden"))["message_id"]
        for target,code in ((theirs,"forbidden"),(hidden,"not_found"),("missing","not_found")):
            self.denied(tok,"message_edit",dict(id=target,text="mine now",revision=1),code);self.denied(tok,"message_delete",dict(id=target,revision=1),code)
            self.denied(tok,"task_cancel",dict(id=target,reason="no"),code);self.denied(tok,"task_reopen",dict(id=target),code)
        self.denied(tok,"react",dict(id=hidden,emoji="eyes"),"not_found");self.assertTrue(self.ok(tok,"react",dict(id=theirs,emoji="eyes"))["changed"])
        # Recovery of the agent's own tasks: blocked, failed, canceled.
        def make(key):return self.ok(tok,"task_create",dict(channel="general",text=key,idempotencyKey=key))["task"]["id"]
        def claim(i):p=self.ok(tok,"task_claim",{"id":i});return dict(id=i,epoch=p["epoch"],token=p["token"])
        a=make("a");self.ok(tok,"task_block",dict(claim(a),reason="needs input"));self.assertEqual(self.ok(tok,"task_unblock",dict(id=a))["task"]["state"],"ready")
        self.ok(tok,"task_fail",dict(claim(a),reason="broke"));self.assertEqual(self.ok(tok,"task_reopen",dict(id=a))["task"]["state"],"ready")
        held=claim(a);gone=self.ok(tok,"task_cancel",dict(id=a,reason="obsolete"))["task"];self.assertEqual((gone["state"],gone["reason"]),("canceled","obsolete"))
        self.denied(tok,"task_complete",held,"claim_lost");self.denied(tok,"task_reopen",dict(id=a),"task_finished")
        # Editing its own task post does not block it; deleting the post cancels.
        b=make("b");self.ok(tok,"message_edit",dict(id=b,text="b clearer",revision=1));self.assertEqual(self.ok(tok,"task_get",dict(id=b))["task"]["state"],"ready")
        self.ok(tok,"message_delete",dict(id=b,revision=2));self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(b,)),[("canceled",)])
        self.denied(tok,"message_edit",dict(id=b,text="back",revision=3),"message_deleted");self.denied(tok,"react",dict(id=b,emoji="eyes"),"message_deleted")
        self.assertNotIn(b,[t["id"] for t in self.ok(tok,"tasks_list",{"state":"ready"})["tasks"]])
    def test_task_inbox_exact_assignee_follower_and_historical_news(self):
        h,ws,g,ch,other=self.setup_m4();tok=self.issue_scope(h,ws,g,SCOPES)
        a=self.agent
        second=self.assert_ok(self.call("fixture_dcr",cursor_key=CURSOR,redirect=a5.REDIRECT,scopes=SCOPES))
        self.client,self.agent=second["token"],second["actor"]
        b=self.agent;self.assertNotEqual(a,b)
        bg=self.assert_ok(self.admin("grant",h,ws,agent=b,owner=h["user"],scopes=SCOPES,channels=[ch]))["grant_id"]
        peer=self.issue_scope(h,ws,bg,SCOPES)
        def make(token,key,**args):return self.ok(token,"task_create",dict(channel="general",text=key,idempotencyKey=key,**args))["task"]["id"]
        def claim(token,id):
            p=self.ok(token,"task_claim",{"id":id})
            return dict(id=id,token=p["token"],epoch=p["epoch"])
        def items(token):return {i["id"]:i for i in self.ok(token,"inbox_list")["items"]}
        # An own task assigned to oneself is silent. The same actor later
        # completing a different prerequisite can still bring ready news.
        first=make(tok,"first")
        waiting=make(tok,"wait",needs=[first],assigned=a)
        self.assertEqual(items(tok),{});self.assertEqual(items(peer),{})
        self.ok(tok,"follow",{"channel":"general"})
        self.ok(peer,"follow",{"thread":waiting})
        self.ok(tok,"task_complete",claim(tok,first))
        mine=items(tok)[waiting];follower=items(peer)[waiting]
        self.assertEqual((mine["reasons"],mine["unread_task"],mine["unread_count"]),(["task","thread","channel"],"ready",0))
        self.assertEqual((follower["reasons"],follower["unread_task"],follower["unread_count"]),(["thread"],"ready",0))
        self.assertEqual(mine["version"],1);self.assertEqual(follower["version"],1)
        # Unassigning and completing the task do not mark already delivered
        # news read for either recipient, or rewrite their historical reasons.
        self.ok(tok,"task_assign",{"id":waiting})
        self.ok(tok,"task_complete",claim(tok,waiting))
        self.assertEqual(items(tok)[waiting],mine);self.assertEqual(items(peer)[waiting],follower)
        ack=dict(id=waiting,version=mine["version"])
        self.assertIsNone(self.ok(tok,"inbox_read",ack)["item"]["unread_task"])
        self.denied(tok,"inbox_read",ack,"revision_conflict")
        self.assertEqual(items(peer)[waiting],follower)
        self.ok(tok,"unfollow",{"channel":"general"})
        # A separate human assignment reaches only its exact DCR assignee,
        # as task news without a fabricated unread message. Assignment plus
        # thread follow coalesces on the real dependency-ready transition.
        human=lambda **kw:self.assert_ok(self.admin("fixture_create_task",h,ws,path="general",**kw))["message_id"]
        pre=human();given=human(agent=a,needs_ids=[pre])
        assigned=items(tok)[given]
        self.assertEqual((assigned["reasons"],assigned["unread_task"],assigned["unread_count"]),(["task"],"assigned",0))
        self.assertNotIn(given,items(peer))
        self.ok(tok,"follow",{"thread":given});self.ok(peer,"follow",{"thread":given})
        self.ok(tok,"task_complete",claim(tok,pre))
        news=items(tok)[given]
        self.assertEqual((news["reasons"],news["unread_task"],news["unread_count"],news["version"]),(["task","thread"],"ready",0,assigned["version"]+1))
        self.assertEqual((items(peer)[given]["reasons"],items(peer)[given]["unread_task"]),(["thread"],"ready"))
        # Release does not manufacture another ready notice.
        self.ok(tok,"task_release",claim(tok,given));self.assertEqual(items(tok)[given],news)
        # A reader who left their own created thread gets no fallback badge
        # solely because they originally created an unassigned task.
        pre=make(tok,"quiet prerequisite");quiet=make(tok,"quiet dependent",needs=[pre])
        self.ok(tok,"unfollow",{"thread":quiet});self.ok(tok,"task_complete",claim(tok,pre))
        self.assertNotIn(quiet,items(tok));self.assertNotIn(quiet,items(peer))

    def test_inbox_recipient_governance_denial_does_not_backfill(self):
        h,ws,g,ch,other=self.setup_m4();tok=self.issue_scope(h,ws,g,SCOPES)
        inv=self.invite(h,ws,email="member@example.invalid")
        member=self.assert_ok(self.finish(self.begin("invite",inv["token"],ws),"member"))
        agent=self.agent;human=member["actor"]
        # A distinct admitted DCR caller can query the channel while the
        # recipient app itself is governance-denied there.
        peer_client=self.assert_ok(self.call("fixture_dcr",cursor_key=CURSOR,redirect=a5.REDIRECT,scopes=SCOPES))
        self.client,self.agent=peer_client["token"],peer_client["actor"]
        self.assertNotEqual(self.agent,agent)
        peer_grant=self.assert_ok(self.admin("grant",h,ws,agent=self.agent,owner=h["user"],scopes=SCOPES,channels=[ch]))["grant_id"]
        peer=self.issue_scope(h,ws,peer_grant,SCOPES)
        def participants(token):return {a["id"] for a in self.ok(token,"actors_list",{"channel":"general"})["actors"]}
        self.assertIn(agent,participants(peer))
        def make(who=h):return self.assert_ok(self.admin("fixture_create_task",who,ws,path="general"))["message_id"]
        def reply(root,text):return self.ok(tok,"reply",{"parent":root,"text":text})["message_id"]
        def deny(grant,kind,key):
            # Privileged fixture changes only the V6 rule, retaining the
            # original active membership, OAuth consent and channel ACL.
            self.sql("INSERT INTO board_grants(workspace_id,grant_id) VALUES(?,?)",(ws,grant))
            self.sql("INSERT INTO board_grant_principals(workspace_id,grant_id,kind,principal_key) VALUES(?,?,?,?)",(ws,grant,kind,key))
            self.sql("INSERT INTO board_grant_can(workspace_id,grant_id,pattern,permissions,written) VALUES(?,?,?,0,0)",(ws,grant,"general"))
        def restore(grant):
            self.sql("DELETE FROM board_grant_can WHERE workspace_id=? AND grant_id=?",(ws,grant))
            self.sql("DELETE FROM board_grant_principals WHERE workspace_id=? AND grant_id=?",(ws,grant))
            self.sql("DELETE FROM board_grants WHERE workspace_id=? AND grant_id=?",(ws,grant))
        def notified(actor,root):
            return self.sql("SELECT unread_count,unread_task FROM inbox WHERE workspace_id=? AND actor_id=? AND item_id=?",(ws,actor,root))
        self.ok(tok,"follow",{"channel":"general"})
        before=make();self.assertEqual(notified(agent,before),[(1,None)])
        deny("app-inbox-denied","app",agent)
        self.assertNotIn(agent,participants(peer))
        missed=make();self.assertEqual(notified(agent,missed),[])
        restore("app-inbox-denied")
        self.assertIn(agent,participants(peer))
        after=make();self.assertEqual(notified(agent,after),[(1,None)])
        self.assertEqual({i["id"] for i in self.ok(tok,"inbox_list")["items"]},{before,after})
        self.assertEqual(notified(agent,missed),[])
        # Human reader follows their own task through the real native write.
        root=make(member);reply(root,"before a governance denial")
        self.assertEqual(notified(human,root),[(1,None)])
        deny("user-inbox-denied","user",member["user"])
        reply(root,"while this reader has no read permission")
        self.assertEqual(notified(human,root),[(1,None)])
        # Both the human-only browser directory and MCP channel directory
        # filter the denied actual user despite intact membership and ACL.
        ids={a["id"] for a in self.ok(tok,"actors_list",{"channel":"general"})["actors"]}
        self.assertNotIn(human,ids);self.assertIn(h["actor"],ids)
        page=self.assert_ok(self.admin("fixture_human_directory",h,ws,path="general",limit=1))["oauth"]
        self.assertEqual([a["id"] for a in page["actors"]],[h["actor"]]);self.assertIsNone(page["next"])
        restore("user-inbox-denied")
        reply(root,"after read permission was restored")
        self.assertEqual(notified(human,root),[(2,None)])
        ids={a["id"] for a in self.ok(tok,"actors_list",{"channel":"general"})["actors"]}
        self.assertIn(human,ids)
        self.assertEqual(notified(agent,missed),[])

    def test_inbox_reason_union_manual_unsnooze_and_edit_silence(self):
        import time
        from datetime import datetime,timedelta,timezone
        h,ws,g,ch,other=self.setup_m4();reader=self.issue_scope(h,ws,g,SCOPES)
        actor=self.agent
        peer_client=self.assert_ok(self.call("fixture_dcr",cursor_key=CURSOR,redirect=a5.REDIRECT,scopes=SCOPES))
        self.client,self.agent=peer_client["token"],peer_client["actor"]
        self.assertNotEqual(actor,self.agent)
        peer_grant=self.assert_ok(self.admin("grant",h,ws,agent=self.agent,owner=h["user"],scopes=SCOPES,channels=[ch]))["grant_id"]
        writer=self.issue_scope(h,ws,peer_grant,SCOPES)
        def post(text):return self.ok(writer,"post",{"channel":"general","text":text,"idempotencyKey":text})["message_id"]
        def reply(id,text):return self.ok(writer,"reply",{"parent":id,"text":text})["message_id"]
        def edit(id,text,revision):return self.ok(writer,"message_edit",dict(id=id,text=text,revision=revision))
        def items():return self.ok(reader,"inbox_list")["items"]
        def item(id):return next(i for i in items() if i["id"]==id)
        def follows():return {f["thread"] for f in self.ok(reader,"follows_list")["follows"] if f["thread"] is not None}
        self.ok(reader,"follow",{"channel":"general"})
        older=post("only a channel follow reaches this")
        self.assertEqual(item(older)["reasons"],["channel"])
        initial=item(older)
        added=self.ok(reader,"inbox_add",{"id":older})["item"]
        self.assertEqual(added["reasons"],["channel","added"])
        self.assertEqual((added["unread_count"],added["at_ms"]),(initial["unread_count"],initial["at_ms"]))
        self.ok(reader,"follow",{"thread":older})
        mention=reply(older,f"three reasons, one arrival for @[{actor}]")
        merged=item(older)
        self.assertEqual((merged["reasons"],merged["unread_count"],merged["unread_from"]),(["mention","thread","channel","added"],2,older))
        self.assertEqual(self.sql("SELECT reasons_json FROM inbox WHERE workspace_id=? AND actor_id=? AND item_id=?",(ws,actor,older)),[('["mention","thread","channel","added"]',)])
        time.sleep(.02)
        newer=post("a newer item in the channel")
        self.assertGreater(item(newer)["at_ms"],merged["at_ms"])
        self.assertEqual([i["id"] for i in items()],[newer,older])
        until=(datetime.now(timezone.utc)+timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        snoozed=self.ok(reader,"inbox_snooze",{"id":older,"until":until})["item"]
        self.assertEqual([i["id"] for i in items()],[newer])
        woke=self.ok(reader,"inbox_unsnooze",{"id":older})["item"]
        self.assertEqual((woke["at_ms"],woke["unread_count"],woke["snoozed_until_ms"],woke["version"]),(merged["at_ms"],2,None,snoozed["version"]+1))
        self.assertEqual([i["id"] for i in items()],[newer,older])
        self.ok(reader,"unfollow",{"channel":"general"})
        quiet=post("a thread the reader never followed")
        # Adding a mention through edit updates the actual relation, but
        # doesn't start following or deliver retroactively. A later edit
        # that removes and re-adds it cannot count the same message twice.
        edit(quiet,f"edited mention @[{actor}]",1)
        self.assertEqual(self.sql("SELECT actor_id FROM mentions WHERE message_id=?",(quiet,)),[(actor,)])
        self.assertNotIn(quiet,{i["id"] for i in items()});self.assertNotIn(quiet,follows())
        edit(quiet,"edit removes mention",2);edit(quiet,f"edit restores mention @[{actor}]",3)
        self.assertEqual(self.sql("SELECT actor_id FROM mentions WHERE message_id=?",(quiet,)),[(actor,)])
        self.assertNotIn(quiet,{i["id"] for i in items()});self.assertNotIn(quiet,follows())
        live=reply(quiet,f"new post really mentions @[{actor}]")
        delivered=item(quiet)
        self.assertEqual((delivered["unread_count"],delivered["unread_from"],delivered["reasons"]),(1,live,["mention"]))
        self.assertIn(quiet,follows())
        edit(live,"remove actual mention in an edit",1);edit(live,f"restore actual mention @[{actor}]",2)
        self.assertEqual(item(quiet),delivered)
        further=reply(quiet,"a new reply arrives because the thread is followed")
        self.assertEqual((item(quiet)["unread_count"],item(quiet)["unread_from"],item(quiet)["reasons"]),(2,live,["mention","thread"]))
        self.assertEqual(self.sql("SELECT unread_count,version FROM inbox WHERE actor_id=? AND item_id=?",(actor,quiet)),[(2,delivered["version"]+1)])

    def test_follow_snooze_and_inbox_actions(self):
        h,ws,g,ch,other=self.setup_m4();tok=self.issue_scope(h,ws,g,SCOPES)
        reader=self.issue_scope(h,ws,g,["board:read","inbox:read"])
        human=lambda path="general":self.assert_ok(self.admin("fixture_create_task",h,ws,path=path))["message_id"]
        def listed(**args):return [(i["root"],i["reply"],i["reasons"],i["unread_count"]) for i in self.ok(tok,"inbox_list",args)["items"]]
        # Nobody is told about a channel they do not follow.
        quiet=human();self.assertEqual(listed(),[])
        self.denied(reader,"follow",{"channel":"general"},"forbidden")
        for args in ({},{"channel":"general","thread":quiet}):self.denied(tok,"follow",args,"invalid_request")
        self.denied(tok,"follow",{"channel":"hidden"},"not_found")
        self.assertEqual([self.ok(tok,"follow",{"channel":"general"})["changed"] for _ in range(2)],[True,False])
        self.assertEqual([(f["kind"],f["channel"],f["thread"]) for f in self.ok(reader,"follows_list")["follows"]],[("channel","general",None)])
        root=human();self.assertEqual([x[0] for x in listed()],[root]);self.assertIn("channel",listed()[0][2])
        # The agent's own posts are not news to itself, but the thread is followed.
        mine=self.ok(tok,"post",{"channel":"general","text":"mine","idempotencyKey":"mine"})["message_id"]
        self.assertNotIn(mine,[x[0] for x in listed()])
        self.assertIn(("thread","general",mine),[(f["kind"],f["channel"],f["thread"]) for f in self.ok(tok,"follows_list")["follows"]])
        # Read, unread, snooze and its early end.
        self.assertEqual(self.ok(tok,"inbox_mark",{"id":root})["item"]["unread_count"],0)
        self.assertEqual((listed(state="unread"),[x[0] for x in listed(state="read")]),([],[root]))
        self.assertEqual(self.ok(tok,"inbox_mark",{"id":root,"unread":True})["item"]["unread_count"],1)
        for until in ("2001-01-01T00:00:00Z","2999-01-01T00:00:00Z","tomorrow"):self.denied(tok,"inbox_snooze",{"id":root,"until":until},"invalid_request")
        from datetime import datetime,timedelta,timezone
        soon=(datetime.now(timezone.utc)+timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertIsNotNone(self.ok(tok,"inbox_snooze",{"id":root,"until":soon})["item"]["snoozed_until_ms"])
        self.assertEqual((listed(),[x[0] for x in listed(state="snoozed")]),([],[root]))
        self.assertIsNone(self.ok(tok,"inbox_unsnooze",{"id":root})["item"]["snoozed_until_ms"]);self.assertEqual([x[0] for x in listed()],[root])
        self.sql("UPDATE inbox SET snoozed_until_ms=1 WHERE actor_id=? AND item_id=?",(self.agent,root,))
        self.assertIsNone(self.ok(tok,"inbox_list")["items"][0]["snoozed_until_ms"])
        # Removal is final until something new or an explicit add, and never lowers the version.
        version=self.ok(tok,"inbox_list")["items"][0]["version"]
        self.assertTrue(self.ok(tok,"inbox_remove",{"id":root})["changed"]);self.assertEqual(listed(),[])
        self.denied(tok,"inbox_read",{"id":root,"version":version},"not_in_inbox");self.denied(tok,"inbox_mark",{"id":root},"not_in_inbox")
        back=self.ok(tok,"inbox_add",{"id":root})["item"];self.assertGreater(back["version"],version)
        self.denied(tok,"inbox_add",{"id":human("hidden")},"not_found")
        # Leaving a thread beats following its channel; a mention still gets through.
        self.assertTrue(self.ok(tok,"unfollow",{"channel":"general"})["changed"]);self.assertFalse(self.ok(tok,"unfollow",{"channel":"general"})["changed"])
        before=len(listed());human();self.assertEqual(len(listed()),before)
        # Another agent's inbox is its own.
        self.assertEqual({r[0] for r in self.sql("SELECT DISTINCT actor_id FROM inbox")},{self.agent})
    def test_labels_and_filters(self):
        h,ws,g,ch,other=self.setup_m4();tok=self.issue_scope(h,ws,g,SCOPES);writer=self.issue_scope(h,ws,g,["board:read","message:write"])
        def labels(i):return {l["key"]:l["value"] for l in self.ok(tok,"thread_get",{"id":i})["root"]["labels"]}
        mid=self.ok(tok,"post",{"channel":"general","text":"triage","idempotencyKey":"l","labels":{"status":"new","board.author.model":"x"}})["message_id"]
        self.assertEqual(labels(mid),{"status":"new","board.author.model":"x"})
        self.assertEqual(self.ok(tok,"post",{"channel":"general","text":"triage","idempotencyKey":"l","labels":{"status":"old"}}),{"message_id":mid,"replayed":True})
        self.assertEqual(labels(mid),{"status":"new","board.author.model":"x"})
        self.denied(writer,"label",{"id":mid,"set":{"a":"b"}},"forbidden")
        done=self.ok(tok,"label",{"id":mid,"set":{"status":"planned","area":"ui"},"unset":["board.author.model"],"if":{"status":"new","area":None}});self.assertTrue(done["changed"])
        self.assertEqual(labels(mid),{"status":"planned","area":"ui"})
        self.assertFalse(self.ok(tok,"label",{"id":mid,"set":{"area":"ui"}})["changed"])
        self.denied(tok,"label",{"id":mid,"set":{"area":"api"},"if":{"status":"new"}},"label_conflict");self.assertEqual(labels(mid)["area"],"ui")
        for bad,code in (({"board.task":"ready"},"reserved_label"),({"Bad Key":"x"},"invalid_request"),({"a":"line\nbreak"},"invalid_request")):self.denied(tok,"label",{"id":mid,"set":bad},code)
        self.denied(tok,"label",{"id":mid,"set":{f"k{i}":"v" for i in range(63)}},"too_many_labels");self.assertEqual(len(labels(mid)),2)
        theirs=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general"))["message_id"];hidden=self.assert_ok(self.admin("fixture_create_task",h,ws,path="hidden"))["message_id"]
        self.assertTrue(self.ok(tok,"label",{"id":theirs,"set":{"status":"new"}})["changed"])
        self.denied(tok,"label",{"id":theirs,"set":{"board.author.model":"x"}},"forbidden");self.denied(tok,"label",{"id":hidden,"set":{"a":"b"}},"not_found")
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE kind='message.label.changed'"),[(2,)])
        def found(label,tool="channel_messages",**a):
            r=self.ok(tok,tool,{"label":label,**a});return [m["id"] for m in r.get("messages",r.get("tasks"))]
        self.assertEqual([found(x,channel="general") for x in ("status","status=new","status=new|planned","area=none")],[[mid,theirs],[theirs],[mid,theirs],[]])
        self.assertEqual((found("status=new","tasks_list"),found("status=other","tasks_list")),([theirs],[]))
        self.denied(tok,"tasks_list",{"label":"=x"},"invalid_request")
        # A cursor belongs to the filter it was made with.
        page=self.ok(tok,"channel_messages",{"channel":"general","label":"status","limit":1});self.assertIsNotNone(page["nextCursor"])
        self.denied(tok,"channel_messages",{"channel":"general","limit":1,"cursor":page["nextCursor"]},"invalid_request")
        self.assertIsNone(self.ok(tok,"task_claim_ready",{"label":"status=other"})["claim"])
        self.assertEqual(self.ok(tok,"task_claim_ready",{"label":"status=new"})["claim"]["task"]["id"],theirs)
    def test_batch_tasks_all_or_none(self):
        h,ws,g,ch,other=self.setup_m4();tok=self.issue_scope(h,ws,g,SCOPES)
        self.denied(self.issue_scope(h,ws,g,SCOPES[:-1]),"task_create_many",{"channel":"general","tasks":[{"text":"x"}],"idempotencyKey":"b"},"forbidden")
        old=self.ok(tok,"task_create",dict(channel="general",text="old",idempotencyKey="old"))["task"]["id"]
        plan=[{"key":"ship","text":"ship","needs":[{"key":"build"},{"key":"test"}]},{"key":"build","text":"build","labels":{"area":"ci"}},{"key":"test","text":"test","needs":[old,{"key":"build"}],"assigned":self.agent}]
        args={"channel":"general","tasks":plan,"idempotencyKey":"b"};counts=lambda:tuple(self.sql(f"SELECT count(*) FROM {t}")[0][0] for t in ("messages","tasks","events","task_dependencies"))
        before=counts()
        a,b={"key":"a","text":"a"},{"key":"b","text":"b","needs":[{"key":"a"}]}
        for bad,code in (([a,a],"invalid_request"),([b],"invalid_request"),([dict(a,needs=[{"key":"a"}])],"invalid_request"),([dict(a,needs=[{"key":"b"}]),b],"invalid_request"),([a,{"text":"b","needs":["missing"]}],"invalid_request"),([a,{"text":"b","assigned":"nobody"}],"invalid_request"),([a,{"text":" "}],"invalid_request")):
            self.denied(tok,"task_create_many",dict(args,tasks=bad),code);self.assertEqual(counts(),before)
        self.denied(tok,"task_create_many",dict(args,channel="hidden"),"not_found");self.assertEqual(counts(),before)
        made=self.ok(tok,"task_create_many",args);self.assertFalse(made["replayed"]);self.assertEqual([t["state"] for t in made["tasks"]],["waiting","ready","waiting"])
        ship,build,test=[t["id"] for t in made["tasks"]]
        self.assertEqual(set(self.ok(tok,"task_get",{"id":ship})["task"]["needs"]),{build,test});self.assertEqual(set(self.ok(tok,"task_get",{"id":test})["task"]["needs"]),{old,build})
        after=counts();self.assertEqual((after[0]-before[0],after[1]-before[1],after[3]-before[3]),(3,3,4))
        again=self.ok(tok,"task_create_many",args);self.assertTrue(again["replayed"]);self.assertEqual([t["id"] for t in again["tasks"]],[ship,build,test]);self.assertEqual(counts(),after)
        self.denied(tok,"task_create_many",dict(args,tasks=plan[1:2]),"duplicate_id")
        self.assertEqual([t["id"] for t in self.ok(tok,"tasks_list",{"label":"area=ci"})["tasks"]],[build])
        held=self.ok(tok,"task_claim_ready",{"label":"area=ci","lease":900,"token":"A"*43})["claim"];self.assertEqual(held["task"]["id"],build)
        self.ok(tok,"task_release",dict(id=build,epoch=held["epoch"],token=held["token"]))
        self.assertEqual(self.rpc(tok,"tools/call",name="board_task_create_many",arguments=dict(args,tasks=[{"text":"x"}]*101))["error"]["code"],-32602)
        full=self.ok(tok,"task_create_many",dict(channel="general",tasks=[{"text":f"t{i}","key":str(i),**({"needs":[{"key":str(i-1)}]} if i else {})} for i in range(100)],idempotencyKey="full"));self.assertEqual(len(full["tasks"]),100)
        self.assertEqual([t["state"] for t in full["tasks"]],["ready"]+["waiting"]*99)
    def test_task_list_subtree_prerequisite_latest_and_authority(self):
        h,ws,g,ch,other=self.setup_m4()
        for path in ("general/sub","general/private","general-other"):
            cid=self.assert_ok(self.admin("create_channel",h,ws,path=path))["channel_id"]
            self.sql("INSERT INTO grant_can_rules(workspace_id,grant_id,basis,pattern,anchor_id,permissions,level) VALUES (?,?,'id',?,?,63,3)",(ws,g,cid,cid))
        tok=self.issue_scope(h,ws,g,SCOPES)
        def create(name,channel="general",needs=None,assigned=None):
            args=dict(channel=channel,text=name,idempotencyKey=name)
            if needs is not None:args["needs"]=needs
            if assigned is not None:args["assigned"]=assigned
            return self.ok(tok,"task_create",args)["task"]["id"]
        def listed(**args):
            return [x["id"] for x in self.ok(tok,"tasks_list",args)["tasks"]]
        root=create("prerequisite")
        here=create("here",needs=[root])
        there=create("there","general/sub",needs=[root])
        neighbor=create("neighbor","general-other",needs=[root])
        private=create("private-prerequisite","general/private")
        linked=create("linked-to-private",needs=[private])
        self.assertEqual(listed(needs=root),[here,there,neighbor])
        self.assertEqual(listed(channel="general",needs=root),[here])
        self.assertEqual(listed(channel="general/",needs=root),[here,there])
        self.assertEqual(listed(channel="general/sub/",needs=root),[there])
        self.assertEqual(listed(channel="general-other/",needs=root),[neighbor])
        self.assertEqual(listed(needs=private),[linked])
        # Exact board-wide rules after token issuance. No task list filter may
        # disclose a hidden prerequisite even if a visible task depends on it.
        for grantid,kind,who in (("list-app","app",self.agent),("list-user","user",h["user"])):
            self.sql("INSERT INTO board_grants(workspace_id,grant_id) VALUES (?,?)",(ws,grantid))
            self.sql("INSERT INTO board_grant_principals(workspace_id,grant_id,kind,principal_key) VALUES (?,?,?,?)",(ws,grantid,kind,who))
            self.sql("INSERT INTO board_grant_can(workspace_id,grant_id,pattern,permissions,written) VALUES (?,?,'general/private',0,0)",(ws,grantid))
        self.assertNotIn(private,self.ok(tok,"task_get",{"id":linked})["task"]["needs"])
        self.assertEqual(listed(needs=private),[])
        self.assertEqual(listed(needs="nonexistent-prerequisite"),[])
        self.denied(tok,"tasks_list",{"channel":"general/private"},"not_found")
        self.assertEqual(listed(channel="general/private/"),[])
        # Latest by root or last live reply, not original creation order.
        first=create("old-active",assigned=self.agent)
        second=create("middle-active")
        third=create("new-active","general/sub")
        for mid in (first,second,third):
            self.ok(tok,"label",{"id":mid,"set":{"activity":"yes","lane":"ci"}})
        self.ok(tok,"label",{"id":here,"set":{"activity":"yes","lane":"other"}})
        filters=dict(channel="general/",label=["activity=yes","lane=ci"])
        self.assertEqual(listed(**filters),[first,second,third])
        self.assertEqual(listed(**filters,owner=h["user"],by=self.agent,**{"for":self.agent}),[first])
        self.assertEqual(listed(**filters,owner="unknown-owner"),[])
        reply=self.ok(tok,"reply",{"parent":first,"text":"now active last","idempotencyKey":"activate-old"})["message_id"]
        self.assertEqual(listed(**filters,latest=True,limit=2),[third,first])
        result=self.ok(tok,"tasks_list",dict(filters,latest=True,limit=2))
        self.assertIsNone(result["nextCursor"])
        page=self.ok(tok,"tasks_list",dict(filters,limit=1))
        self.assertTrue(page["nextCursor"])
        self.denied(tok,"tasks_list",dict(filters,latest=True,cursor=page["nextCursor"]),"invalid_request")
        self.denied(tok,"tasks_list",dict(filters,cursor=page["nextCursor"],needs=root),"invalid_request")
        def human(**args):
            data=self.assert_ok(self.admin("fixture_owner_list",h,ws,**args))["oauth"]
            return [t["id"] for t in data["tasks"]]
        self.assertEqual(human(path="general/",task_needs_filter=root),[here,there])
        self.assertEqual(human(task_needs_filter=private),[])
        self.assertEqual(human(path="general/",task_labels_filter=["activity=yes","lane=ci"],task_latest=True,limit=2),[third,first])
        self.ok(tok,"message_delete",{"id":reply,"revision":1})
        self.assertEqual(listed(**filters,latest=True,limit=2),[second,third])
    def test_claim_ready_owner_subtree_labels_and_eligible_order(self):
        h,ws,g,ch,other=self.setup_m4()
        inv=self.invite(h,ws,email="member@example.invalid")
        member=self.assert_ok(self.finish(self.begin("invite",inv["token"],ws),"member"))
        a=self.assert_ok(self.admin("create_channel",h,ws,path="general/a"))["channel_id"]
        b=self.assert_ok(self.admin("create_channel",h,ws,path="general/b"))["channel_id"]
        governed_ch=self.assert_ok(self.admin("create_channel",h,ws,path="general/governed"))["channel_id"]
        lookalike=self.assert_ok(self.admin("create_channel",h,ws,path="general-other"))["channel_id"]
        # Exact grant of existing channels: an older read-only sibling must
        # never block a later label-authorized candidate. Hidden remains hidden.
        self.sql("UPDATE grant_can_rules SET permissions=1 WHERE grant_id=? AND anchor_id=?",(g,ch))
        for channel in (a,b,governed_ch,lookalike):
            self.sql("INSERT INTO grant_can_rules(workspace_id,grant_id,basis,pattern,anchor_id,permissions,level) VALUES (?,?,'id',?,?,63,3)",(ws,g,channel,channel))
        tok=self.issue_scope(h,ws,g,SCOPES)
        def task(owner,path,assigned=None):
            return self.assert_ok(self.admin("fixture_create_task",owner,ws,path=path,agent=assigned))["message_id"]
        inaccessible=task(h,"general")
        governed=task(h,"general/governed",self.agent)
        governed_human=task(h,"general/governed")
        foreign=task(member,"general/a")
        foreign_assigned=task(member,"general/a",self.agent)
        wrong_label=task(h,"general/a")
        pool=task(h,"general/a")
        assigned=task(h,"general/b",self.agent)
        hidden=task(h,"hidden")
        neighbor=task(h,"general-other")
        for mid in (inaccessible,governed,governed_human,foreign,foreign_assigned,pool,assigned,hidden,neighbor):
            self.sql("INSERT INTO labels(workspace_id,message_id,key,value) VALUES (?,?,?,?)",(ws,mid,"lane","ci"))
        # Independently restrict board-wide policy after issuing the
        # credential. Exact named rules override the default group's full
        # grant. Per-consent can still grants label in general/governed.
        for grantid,kind,who,paths in (
            ("fixture-app-narrow","app",self.agent,["general/governed"]),
            ("fixture-human-narrow","user",h["user"],["general","general/governed"]),
        ):
            self.sql("INSERT INTO board_grants(workspace_id,grant_id) VALUES (?,?)",(ws,grantid))
            self.sql("INSERT INTO board_grant_principals(workspace_id,grant_id,kind,principal_key) VALUES (?,?,?,?)",(ws,grantid,kind,who))
            for path in paths:
                self.sql("INSERT INTO board_grant_can(workspace_id,grant_id,pattern,permissions,written) VALUES (?,?,?,1,1)",(ws,grantid,path))
        self.assertEqual(self.ok(tok,"task_get",{"id":governed})["task"]["state"],"ready")
        self.denied(tok,"task_claim_ready",{"channel":"general/governed"},"forbidden")
        self.denied(tok,"task_claim_ready",{"channel":"general"},"forbidden")
        q={"channel":"general/","label":"lane=ci","lease":30}
        before=self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,))[0][0]
        proof=self.ok(tok,"task_claim_ready",q)["claim"]
        after=self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,))[0][0]
        self.assertTrue(before+30000<=proof["task"]["claim"]["until_ms"]<=after+30000)
        self.assertEqual(proof["task"]["id"],assigned)
        self.assertEqual(proof["task"]["claim"]["actor"],self.agent)
        self.assertEqual(self.ok(tok,"task_claim_ready",dict(q,token=proof["token"]))["claim"],proof)
        before=self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,))[0][0]
        second=self.ok(tok,"task_claim_ready",dict(q,lease=600))["claim"]
        after=self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,))[0][0]
        self.assertTrue(before+600000<=second["task"]["claim"]["until_ms"]<=after+600000)
        self.assertEqual(second["task"]["id"],pool)
        # Foreign pool excluded unless explicitly named, despite being older.
        self.assertIsNone(self.ok(tok,"task_claim_ready",q)["claim"])
        before=self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,))[0][0]
        third=self.ok(tok,"task_claim_ready",dict(q,lease=3600,**{"from":[member["user"]]}))["claim"]
        after=self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,))[0][0]
        self.assertTrue(before+3600000<=third["task"]["claim"]["until_ms"]<=after+3600000)
        self.assertEqual(third["task"]["id"],foreign)
        self.assertEqual(third["task"]["claim"]["actor"],self.agent)
        self.assertIsNone(self.ok(tok,"task_claim_ready",dict(q,**{"from":[member["user"]]}))["claim"])
        self.assertIsNone(self.ok(tok,"task_claim_ready",dict(q,channel="hidden/"))["claim"])
        self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(foreign_assigned,)),[("ready",)])
        self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(wrong_label,)),[("ready",)])
        self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(inaccessible,)),[("ready",)])
        self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(neighbor,)),[("ready",)])
        self.assertEqual(self.ok(tok,"task_claim_ready",dict(q,channel="general-other"))["claim"]["task"]["id"],neighbor)
        self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(governed,)),[("ready",)])
        # Human work shares the exact pre-limit governance gate, but not the
        # app's per-consent rules. Both older read-only channels must be skipped.
        self.assert_error(self.admin("fixture_owner_queue",h,ws,path="general"),"FORBIDDEN")
        human=self.assert_ok(self.admin("fixture_owner_queue",h,ws,path="general/"))["oauth"]
        self.assertEqual(human["task"]["id"],wrong_label)
        self.assertEqual(human["task"]["claim"]["actor"],h["actor"])
        self.assertIsNone(self.assert_ok(self.admin("fixture_owner_queue",h,ws,path="general/"))["oauth"])
        self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(governed_human,)),[("ready",)])
        # A stale epoch/token cannot settle a new claimant or leak to task view.
        self.denied(tok,"task_complete",{"id":assigned,"epoch":proof["epoch"]+1,"token":proof["token"]},"claim_lost")
        self.assertNotIn(proof["token"],json.dumps(self.ok(tok,"task_get",{"id":assigned})))
    def test_task_blocker_repeated_hold_and_unblock(self):
        h,ws,g,ch,other=self.setup_m4();tok=self.issue_scope(h,ws,g,SCOPES)
        first=self.ok(tok,"task_create",{"channel":"general","text":"prerequisite","idempotencyKey":"prerequisite"})["task"]["id"]
        dependent=self.ok(tok,"task_create",{"channel":"general","text":"dependent","idempotencyKey":"dependent","needs":[first]})["task"]["id"]
        def hold(op):
            return self.admin("fixture_owner_hold",h,ws,task_id=dependent,operation=op)
        self.assertEqual(self.assert_ok(hold("block"))["oauth"]["state"],"blocked")
        before=self.sql("SELECT state,epoch FROM tasks WHERE root_message_id=?",(dependent,))
        self.assert_error(hold("block"),"TASK_BLOCKED")
        self.assertEqual(self.sql("SELECT state,epoch FROM tasks WHERE root_message_id=?",(dependent,)),before)
        self.assertEqual(self.assert_ok(hold("unblock"))["oauth"]["state"],"waiting")
        self.assertEqual(self.assert_ok(hold("unblock"))["oauth"]["state"],"waiting")
        proof=self.ok(tok,"task_claim",{"id":first})
        self.assertEqual(self.ok(tok,"task_complete",{"id":first,"epoch":proof["epoch"],"token":proof["token"],"result":"done"})["task"]["state"],"completed")
        self.assertEqual(self.ok(tok,"task_get",{"id":dependent})["task"]["state"],"ready")
        self.assertEqual(self.assert_ok(hold("block"))["oauth"]["state"],"blocked")
        self.assertEqual(self.assert_ok(hold("unblock"))["oauth"]["state"],"ready")
    def test_actual_delegated_task_claim_proof_and_revoke(self):
        h,ws,g,ch,other=self.setup_m4()
        tok=self.issue_scope(h,ws,g,SCOPES)
        self.rpc(tok,"tools/list")
        task=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general",agent=self.agent))["message_id"]
        other_task=self.assert_ok(self.admin("fixture_create_task",h,ws,path="hidden"))["message_id"]
        self.denied(tok,"task_claim",{"id":other_task},"not_found")
        listed=self.ok(tok,"tasks_list",{"state":"ready"})
        self.assertEqual([x["id"] for x in listed["tasks"]],[task])
        self.assertIsNone(listed["nextCursor"])
        self.denied(tok,"tasks_list",{"channel":"hidden"},"not_found")
        self.denied(tok,"task_claim_ready",{"channel":"hidden"},"not_found")
        proof=self.ok(tok,"task_claim_ready",{"lease":3600})["claim"]
        self.assertEqual(proof["task"]["id"],task)
        self.assertIsNone(self.ok(tok,"task_claim_ready",{})["claim"])
        self.assertEqual(self.ok(tok,"task_claim_ready",{"token":proof["token"]})["claim"],proof)
        self.assertEqual(self.ok(tok,"tasks_list",{"state":"ready"})["tasks"],[])
        self.assertEqual(proof["task"]["claim"]["actor"],self.agent)
        self.assertNotIn(proof["token"],json.dumps(self.ok(tok,"task_get",{"id":task})))
        ep={"id":task,"epoch":proof["epoch"],"token":proof["token"]}
        renewed=self.ok(tok,"task_renew",dict(ep,lease=30))["task"]
        self.assertEqual(renewed["claim"]["until_ms"],proof["task"]["claim"]["until_ms"])
        self.assertEqual(self.ok(tok,"task_complete",dict(ep,result="done"))["task"]["state"],"completed")
        for op,expected in (("task_release","ready"),("task_fail","failed"),("task_block","blocked")):
            item=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general",agent=self.agent))["message_id"]
            p=self.ok(tok,"task_claim",{"id":item})
            args={"id":item,"epoch":p["epoch"],"token":p["token"]}
            if op!="task_release":args["reason"]="fixture"
            self.assertEqual(self.ok(tok,op,args)["task"]["state"],expected)
            self.denied(tok,"task_complete",args if op=="task_release" else {k:v for k,v in args.items() if k!="reason"},"claim_lost")
        stale=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general",agent=self.agent))["message_id"]
        held=self.ok(tok,"task_claim",{"id":stale})
        self.assertTrue(self.assert_ok(self.admin("revoke_grant",h,ws,grant=g))["changed"])
        denied=self.rpc(tok,"tools/call",name="board_task_complete",arguments={"id":stale,"epoch":held["epoch"],"token":held["token"]})
        self.assertNotIn("result",denied)
        self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(stale,)),[("claimed",)])

# This file's own tests, not those inherited from the A5 fixture. Derived, so a new test cannot be left out.
OWN_TESTS=[n for n in vars(NativeTools) if n.startswith("test_")]
if __name__=="__main__":
    tests=unittest.TestSuite(NativeTools(n) for n in OWN_TESTS)
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
