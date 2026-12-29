"""Actual signed A2/A4/A5 OAuth + M1/M4 native SQLite producer fixture."""
import base64, hashlib, importlib.util, json, os, subprocess, sys, unittest
from pathlib import Path
from urllib.parse import parse_qs,urlsplit,urlencode
spec=importlib.util.spec_from_file_location("a5_durable",Path(__file__).parents[1]/"a5"/"durable"/"test_native.py")
a5=importlib.util.module_from_spec(spec);spec.loader.exec_module(a5)
CURSOR=base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode().rstrip("=")
META={"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}}
SCOPES=["board:read","message:write","task:read","task:work"]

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
        self.assertEqual(set(x["name"] for x in tools["tools"]),{"board_workspace_get","board_channels_list","board_channel_messages","board_thread_get"})
        self.denied(read,"post",{"channel":"general","text":"read token"},"forbidden")
        full=self.issue_scope(h,ws,g,SCOPES)
        tools=self.rpc(full,"tools/list")["result"]["tools"]
        self.assertEqual(len(tools),13)
        for t in tools:
            self.assertEqual(t["inputSchema"]["$schema"],"https://json-schema.org/draft/2020-12/schema")
            self.assertFalse(t["inputSchema"]["additionalProperties"])
        self.assertEqual(self.ok(full,"workspace_get")["workspace"]["id"],ws)
        self.assertEqual([x["path"] for x in self.ok(full,"channels_list")["channels"]],["general"])
        self.denied(full,"post",{"channel":"hidden","text":"hidden"},"not_found")
        self.denied(full,"post",{"channel":"absent","text":"hidden"},"not_found")
        self.denied(full,"post",{"channel":"general","text":"@bob"},"unsupported_feature")
        self.assertEqual(self.rpc(full,"tools/call",name="board_post",arguments={"channel":"general","text":"bad","workspace":"other"})["error"]["code"],-32602)
        self.assertEqual(self.rpc(full,"tools/call",name="board_delete",arguments={})["error"]["code"],-32602)
        args={"channel":"general","text":"agent root","idempotencyKey":"same"}
        root=self.ok(full,"post",args);self.assertFalse(root["replayed"])
        self.assertEqual(self.ok(full,"post",args),{"message_id":root["message_id"],"replayed":True})
        self.denied(full,"post",dict(args,text="changed"),"duplicate_id")
        rid=root["message_id"]
        reply=self.ok(full,"reply",{"parent":rid,"text":"agent reply","after":rid})["message_id"]
        self.denied(full,"reply",{"parent":rid,"text":"race","after":rid},"newer_message")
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
    def test_actual_delegated_task_claim_proof_and_revoke(self):
        h,ws,g,ch,other=self.setup_m4()
        tok=self.issue_scope(h,ws,g,SCOPES)
        self.rpc(tok,"tools/list")
        task=self.assert_ok(self.admin("fixture_create_task",h,ws,path="general",agent="agent-a"))["message_id"]
        other_task=self.assert_ok(self.admin("fixture_create_task",h,ws,path="hidden"))["message_id"]
        self.denied(tok,"task_claim",{"id":other_task},"not_found")
        proof=self.ok(tok,"task_claim",{"id":task,"lease":3600})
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

if __name__=="__main__":
    tests=unittest.TestSuite(NativeTools(n) for n in ("test_scoped_discovery_post_thread_provenance","test_actual_delegated_task_claim_proof_and_revoke"))
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
