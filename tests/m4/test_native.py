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
        self.sql("INSERT INTO actors VALUES('agent-a','agent',NULL,'agent-a','Agent A',NULL,1)")
        grant=self.assert_ok(self.admin("grant",h,ws,agent="agent-a",owner=h["user"],scopes=SCOPES,channels=[ch]))["grant_id"]
        self.assert_ok(self.call("mcp_register",client="registered",agent="agent-a",redirect=a5.REDIRECT,scopes=SCOPES))
        return h,ws,grant,ch,other
    def issue_scope(self,h,ws,g,scopes):
        q,verifier=self.query(scope=" ".join(scopes))
        p=self.response("mcp_preview",oauth_input=urlencode(q))
        self.assertEqual(p["client_id"],"registered")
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
        self.assertEqual(set(x["name"] for x in tools["tools"]),{"board_workspace_get","board_channels_list","board_channel_messages","board_search","board_thread_get"})
        self.denied(read,"post",{"channel":"general","text":"read token"},"forbidden")
        full=self.issue_scope(h,ws,g,SCOPES)
        tools=self.rpc(full,"tools/list")["result"]["tools"]
        self.assertEqual(len(tools),30)
        for t in tools:
            self.assertEqual(t["inputSchema"]["$schema"],"https://json-schema.org/draft/2020-12/schema")
            self.assertFalse(t["inputSchema"]["additionalProperties"])
        self.assertEqual(self.ok(full,"workspace_get")["workspace"]["id"],ws)
        self.assertEqual([x["path"] for x in self.ok(full,"channels_list")["channels"]],["general"])
        self.denied(full,"post",{"channel":"hidden","text":"hidden"},"not_found")
        self.denied(full,"post",{"channel":"absent","text":"hidden"},"not_found")
        self.denied(full,"post",{"channel":"general","text":"@bob"},"invalid_request")
        self.assertEqual(self.rpc(full,"tools/call",name="board_post",arguments={"channel":"general","text":"bad","workspace":"other"})["error"]["code"],-32602)
        self.assertEqual(self.rpc(full,"tools/call",name="board_delete",arguments={})["error"]["code"],-32602)
        args={"channel":"general","text":"agent root","idempotencyKey":"same"}
        root=self.ok(full,"post",args);self.assertFalse(root["replayed"])
        self.assertEqual(self.ok(full,"post",args),{"message_id":root["message_id"],"replayed":True})
        self.denied(full,"post",dict(args,text="changed"),"duplicate_id")
        rid=root["message_id"]
        reply=self.ok(full,"reply",{"parent":rid,"text":"agent reply","after":rid})["message_id"]
        self.denied(full,"reply",{"parent":rid,"text":"race","after":rid},"newer_message")
        hits=self.ok(full,"search",{"query":"agent","limit":1})
        self.assertEqual(len(hits["messages"]),1)
        self.assertIsNotNone(hits["nextCursor"])
        tail=self.ok(full,"search",{"query":"agent","cursor":hits["nextCursor"]})
        self.assertEqual({m["id"] for m in hits["messages"]+tail["messages"]},{rid,reply})
        self.denied(full,"search",{"query":"changed","cursor":hits["nextCursor"]},"invalid_request")
        self.denied(full,"search",{"channel":"hidden","query":"agent"},"not_found")
        self.denied(read,"tasks_list",{},"forbidden")
        nested=self.ok(full,"reply",{"parent":reply,"text":"nested","after":reply})["message_id"]
        rows=self.sql("SELECT message_id,actor_id,credential_id,grant_id,on_behalf_of_user_id,root_id,reply_to_id FROM messages ORDER BY created_ms")
        self.assertEqual([r[0] for r in rows],[rid,reply,nested])
        credential=self.sql("SELECT credential_id FROM credentials WHERE kind='board-access' AND digest_or_issuer_ref=?",(hashlib.sha256(b"board-mcp:access\0"+full.encode()).hexdigest(),))[0][0]
        self.assertTrue(all(r[1:5]==("agent-a",credential,g,h["user"]) for r in rows))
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
        self.assertTrue(self.response("mcp_revoke",oauth_input=urlencode(dict(client_id="registered",token=full)))["status"]==200)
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
        self.denied(tok,"task_create",dict(first,needs=["missing"]),"not_found")
        self.assertEqual(self.sql("SELECT count(*) FROM messages"),[(0,)])
        a=self.ok(tok,"task_create",first)["task"]
        self.assertEqual(self.sql("SELECT actor_id,unread_count FROM inbox"),[(human,1)])
        self.assertEqual(a["by"],"agent-a")
        self.assertEqual(a["state"],"ready")
        self.assertTrue(self.ok(tok,"task_create",first)["replayed"])
        self.denied(tok,"task_create",dict(first,text="different"),"duplicate_id")
        b=self.ok(tok,"task_create",dict(first,idempotencyKey="second",text="next",needs=[a["id"]]))["task"]
        self.assertEqual(b["state"],"waiting")
        self.denied(tok,"task_needs",dict(id=a["id"],needs=[b["id"]]),"invalid_request")
        self.assertEqual(self.ok(tok,"task_assign",dict(id=b["id"],assigned="agent-a"))["task"]["assigned"],"agent-a")
        items=self.ok(tok,"inbox_list")["items"]
        self.assertEqual([(i["id"],i["unread_task"]) for i in items],[(b["id"],"assigned")])
        ack=dict(id=b["id"],version=items[0]["version"])
        self.assertIsNone(self.ok(tok,"inbox_read",ack)["item"]["unread_task"])
        self.denied(tok,"inbox_read",ack,"revision_conflict")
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
        self.denied(tok,"task_assign",dict(id=human,assigned="agent-a"),"forbidden")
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
        # Mentions need their own scope, also when they arrive through an edit.
        human=self.sql("SELECT actor_id FROM actors WHERE kind='human'")[0][0]
        self.denied(writer,"message_edit",dict(id=mid,text=f"hi @[{human}]",revision=2),"forbidden");self.assertEqual(self.sql("SELECT count(*) FROM inbox"),[(0,)])
        self.ok(tok,"message_edit",dict(id=mid,text=f"hi @[{human}]",revision=2));self.assertEqual(self.sql("SELECT actor_id,unread_count FROM inbox"),[(human,1)])
        # Reactions are per agent, idempotent, and emit one event per change.
        react=dict(id=mid,emoji="white_check_mark")
        self.assertEqual([self.ok(tok,"react",react)["changed"] for _ in range(2)],[True,False])
        self.assertEqual(self.ok(reader,"thread_get",{"id":mid})["root"]["reactions"],[{"emoji":"check","actor_id":"agent-a"}])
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
    def test_actual_delegated_task_claim_proof_and_revoke(self):
        h,ws,g,ch,other=self.setup_m4()
        tok=self.issue_scope(h,ws,g,SCOPES)
        self.rpc(tok,"tools/list")
        task=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general",agent="agent-a"))["message_id"]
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
        self.assertEqual(proof["task"]["claim"]["actor"],"agent-a")
        self.assertNotIn(proof["token"],json.dumps(self.ok(tok,"task_get",{"id":task})))
        ep={"id":task,"epoch":proof["epoch"],"token":proof["token"]}
        renewed=self.ok(tok,"task_renew",dict(ep,lease=30))["task"]
        self.assertEqual(renewed["claim"]["until_ms"],proof["task"]["claim"]["until_ms"])
        self.assertEqual(self.ok(tok,"task_complete",dict(ep,result="done"))["task"]["state"],"completed")
        for op,expected in (("task_release","ready"),("task_fail","failed"),("task_block","blocked")):
            item=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general",agent="agent-a"))["message_id"]
            p=self.ok(tok,"task_claim",{"id":item})
            args={"id":item,"epoch":p["epoch"],"token":p["token"]}
            if op!="task_release":args["reason"]="fixture"
            self.assertEqual(self.ok(tok,op,args)["task"]["state"],expected)
            self.denied(tok,"task_complete",args if op=="task_release" else {k:v for k,v in args.items() if k!="reason"},"claim_lost")
        stale=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general",agent="agent-a"))["message_id"]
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
