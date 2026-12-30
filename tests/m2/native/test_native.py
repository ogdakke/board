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
NAMES=("test_discovery_and_post_provenance","test_explicit_scopes_without_board_read","test_exact_domain_scope_checks","test_revoked_token_and_claim","test_transport_fail_closed")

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
