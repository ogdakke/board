"""A4 actual native A2/A3/D1, signed test provider, explicit fixture-only registration."""
import importlib.util, pathlib, sys, unittest, concurrent.futures, hashlib, secrets
sys.dont_write_bytecode=True
path=pathlib.Path(__file__).resolve().parents[1]/"a2"/"test_native.py"
spec=importlib.util.spec_from_file_location("a2_fixture",path)
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
class NativeAgents(unittest.TestCase):
    setUp=fixture.NativeAccounts.setUp
    call=fixture.NativeAccounts.call
    assert_ok=fixture.NativeAccounts.assert_ok
    assert_error=fixture.NativeAccounts.assert_error
    sql=fixture.NativeAccounts.sql
    begin=fixture.NativeAccounts.begin
    finish=fixture.NativeAccounts.finish
    bootstrap=fixture.NativeAccounts.bootstrap
    invite=fixture.NativeAccounts.invite
    def admin(self,action,h,ws,**kw):return self.call(action,session=h["token"],csrf=h["csrf"],origin=fixture.ORIGIN,workspace=ws,**kw)
    def register(self,actor,kind,ws=None,role="member"):
        self.sql("INSERT INTO actors VALUES(?,?,NULL,?,?,NULL,1)",(actor,kind,actor,actor))
        if ws:self.sql("INSERT INTO service_identities VALUES(?,?,?,1)",(ws,actor,role))
    def channel(self,h,ws,path):return self.assert_ok(self.admin("create_channel",h,ws,path=path))["channel_id"]
    def grant(self,h,ws,actor,owner,scopes=None,channels=None):return self.assert_ok(self.admin("grant",h,ws,agent=actor,owner=owner,scopes=scopes or ["board:read","message:write"],channels=channels))["grant_id"]
    def issue(self,h,ws,g,scopes=None):return self.assert_ok(self.admin("issue",h,ws,grant=g,audience="urn:plasma:cli",scopes=scopes or ["board:read","message:write"]))
    def auth(self,ws,token,ch,op="message.create",**kw):return self.call("agent_auth",workspace=ws,access=token,channel=ch,operation=op,audience=kw.pop("audience","urn:plasma:cli"),**kw)
    def test_path_can_on_actual_grant_issue_read_and_write(self):
        h,ws=self.bootstrap()
        self.register("can-agent","agent")
        stem=self.channel(h,ws,"ci"); other=self.channel(h,ws,"ci-helper")
        hidden=self.channel(h,ws,"ci/secret")
        def line(pattern,bits):
            return dict(pattern=pattern,anchor_id=None,level=3,permissions=bits)
        args=dict(agent="can-agent",owner=h["user"],scopes=["board:read","message:write"])
        g=self.assert_ok(self.admin("can_grant",h,ws,**args,can=[line("*",0),line("ci/",2),line("ci/secret",0)]))["grant_id"]
        token=self.issue(h,ws,g)["token"]; new=self.channel(h,ws,"ci/new")
        self.assert_ok(self.auth(ws,token,stem))
        sent=self.assert_ok(self.call("agent_write",workspace=ws,access=token,channel=new,audience="urn:plasma:cli"))
        self.assertTrue(sent["message_id"])
        self.assert_error(self.auth(ws,token,new,op="channel.read"),"NOT_FOUND")
        self.assert_error(self.auth(ws,token,hidden),"NOT_FOUND")
        self.assert_error(self.auth(ws,token,other),"NOT_FOUND")
        restricted=self.issue(h,ws,g,scopes=["board:read"])["token"]
        self.assert_error(self.auth(ws,restricted,new),"FORBIDDEN")
        self.assert_error(self.admin("can_grant",h,ws,**args,can=[line("ci/*",2)]),"INVALID_INPUT")
        self.assert_error(self.admin("can_grant",h,ws,**args,can=[line("ci",2),line("ci",1)]),"INVALID_INPUT")
        self.assert_ok(self.admin("revoke_grant",h,ws,grant=g))
        self.assert_error(self.auth(ws,token,new),"REVOKED_CREDENTIAL")
    def test_scoped_agent_identity_and_revocation(self):
        h,ws=self.bootstrap();self.register("agent-a","agent")
        a=self.channel(h,ws,"general");b=self.channel(h,ws,"other")
        g=self.grant(h,ws,"agent-a",h["user"],channels=[a]);c=self.issue(h,ws,g)
        tok=c["token"];self.assertEqual(len(tok),43)
        row=self.sql("SELECT digest_or_issuer_ref,kind,grant_id,workspace_id FROM credentials WHERE credential_id=?",(c["credential"],))[0]
        self.assertEqual(row,(hashlib.sha256(tok.encode()).hexdigest(),"local-cli",g,ws))
        self.assertNotIn(tok,str(self.sql("SELECT * FROM credentials")))
        v=self.assert_ok(self.auth(ws,tok,a));self.assertEqual(v["actor"],"agent-a");self.assertEqual(v["on_behalf"],h["user"]);self.assertEqual(v["grant_id"],g);self.assertEqual(v["credential"],c["credential"])
        self.assert_error(self.auth(ws,tok,b),"NOT_FOUND")
        self.assert_error(self.auth(ws,tok,a,audience="urn:plasma:cli-other"),"INVALID_CREDENTIAL")
        self.assert_error(self.auth(ws,tok,a,transport="mcp"),"INVALID_CREDENTIAL")
        self.assert_error(self.auth(ws,h["token"],a),"INVALID_CREDENTIAL")
        self.sql("INSERT INTO workspaces VALUES('foreign','foreign','Foreign',0)")
        self.sql("INSERT INTO stream_heads(workspace_id) VALUES('foreign')")
        self.assert_error(self.auth("foreign",tok,a),"INVALID_CREDENTIAL")
        self.assert_error(self.auth("absent",tok,a),"INVALID_CREDENTIAL")
        self.assert_error(self.auth(ws,tok,a,op="grant.create"),"FORBIDDEN")
        self.assert_error(self.admin("issue",h,ws,grant=g,audience="urn:plasma:cli",scopes=["workspace:manage"]),"FORBIDDEN")
        self.assert_error(self.admin("issue",h,ws,grant=g,audience="urn:plasma:cli",scopes=["membership:manage"]),"INVALID_INPUT")
        m=self.assert_ok(self.call("agent_write",workspace=ws,access=tok,channel=a,audience="urn:plasma:cli"))["message_id"]
        self.assertEqual(self.sql("SELECT actor_id,credential_id,grant_id,on_behalf_of_user_id FROM messages WHERE message_id=?",(m,)),[("agent-a",c["credential"],g,h["user"])])
        c2=self.issue(h,ws,g)
        self.assertTrue(self.assert_ok(self.admin("revoke_credential",h,ws,grant=g,credential_id=c["credential"]))["changed"])
        self.assert_error(self.auth(ws,tok,a),"REVOKED_CREDENTIAL")
        self.assert_ok(self.auth(ws,c2["token"],a))
        self.assertTrue(self.assert_ok(self.admin("revoke_grant",h,ws,grant=g))["changed"])
        self.assert_error(self.auth(ws,c2["token"],a),"REVOKED_CREDENTIAL")
        self.assertFalse(self.assert_ok(self.admin("revoke_grant",h,ws,grant=g))["changed"])
        empty=self.grant(h,ws,"agent-a",h["user"],channels=[]);ec=self.issue(h,ws,empty)
        self.assert_error(self.auth(ws,ec["token"],a),"NOT_FOUND")
        self.sql("UPDATE delegations SET expires_ms=0 WHERE workspace_id=? AND grant_id=?",(ws,empty))
        self.assert_error(self.auth(ws,ec["token"],a),"EXPIRED_CREDENTIAL")
    def test_membership_channel_service_and_expiry(self):
        h,ws=self.bootstrap();member=self.assert_ok(self.finish(self.begin("invite",self.invite(h,ws,email="member@example.invalid")["token"],ws),"member"))
        a=self.channel(h,ws,"public");b=self.channel(h,ws,"private")
        self.sql("UPDATE channels SET visibility='restricted' WHERE channel_id=?",(b,))
        self.register("agent-b","agent")
        self.assert_error(self.admin("grant",member,ws,agent="agent-b",owner=member["user"],scopes=["board:read"]),"FORBIDDEN")
        g=self.grant(h,ws,"agent-b",member["user"]);c=self.issue(member,ws,g);tok=c["token"]
        self.assert_ok(self.auth(ws,tok,a));self.assert_error(self.auth(ws,tok,b),"NOT_FOUND")
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,b,member["actor"]))
        self.assert_ok(self.auth(ws,tok,b));self.sql("DELETE FROM channel_access WHERE workspace_id=? AND channel_id=? AND actor_id=?",(ws,b,member["actor"]))
        self.assert_error(self.auth(ws,tok,b),"NOT_FOUND")
        self.sql("UPDATE memberships SET role='viewer' WHERE workspace_id=? AND user_id=?",(ws,member["user"]))
        self.assert_error(self.auth(ws,tok,a),"FORBIDDEN");self.assert_ok(self.auth(ws,tok,a,op="channel.read"))
        self.sql("UPDATE memberships SET active=0 WHERE workspace_id=? AND user_id=?",(ws,member["user"]))
        self.assert_error(self.auth(ws,tok,a,op="channel.read"),"REVOKED_CREDENTIAL")
        self.register("svc-a","service",ws,"viewer");gs=self.grant(h,ws,"svc-a",None,scopes=["board:read"]);cs=self.issue(h,ws,gs,scopes=["board:read"])
        s=self.assert_ok(self.auth(ws,cs["token"],a,op="channel.read"));self.assertEqual(s["actor"],"svc-a");self.assertIsNone(s["on_behalf"])
        self.assert_error(self.auth(ws,cs["token"],a),"FORBIDDEN");self.assert_error(self.auth(ws,cs["token"],b,op="channel.read"),"NOT_FOUND")
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,b,"svc-a"));self.assert_ok(self.auth(ws,cs["token"],b,op="channel.read"))
        self.sql("UPDATE credentials SET expires_ms=0 WHERE credential_id=?",(cs["credential"],));self.assert_error(self.auth(ws,cs["token"],a,op="channel.read"),"EXPIRED_CREDENTIAL")
    def test_a5_linked_digest_boundary(self):
        # Seed the exact credential row from a simulated already-validated A5
        # token/code linkage. No OAuth server is tested here. A0 and A4 native
        # verification + in-transaction permit are exercised with actual DB.
        import time,json
        h,ws=self.bootstrap();self.register("mcp-worker","agent");ch=self.channel(h,ws,"general")
        g=self.grant(h,ws,"mcp-worker",h["user"],scopes=["board:read"])
        tok=secrets.token_urlsafe(32);digest=hashlib.sha256(b"board-mcp:access\x00"+tok.encode()).hexdigest()
        audience="https://board.example.invalid/mcp";cid="fixture-a5-cid"
        self.sql("INSERT INTO credentials VALUES(?,?,?,?,?,?,NULL,?,?,?)",(cid,"mcp-worker","board-access",audience,json.dumps(["board:read"]),int(time.time()*1000)+120000,digest,ws,g))
        args=dict(workspace=ws,access=tok,credential_id=cid,audience=audience,channel=ch)
        v=self.assert_ok(self.call("mcp_linked_fixture",**args));self.assertEqual(v["actor"],"mcp-worker");self.assertEqual(v["on_behalf"],h["user"])
        self.assert_error(self.call("mcp_linked_fixture",**dict(args,credential_id="wrong")),"INVALID_CREDENTIAL")
        self.assert_error(self.call("mcp_linked_fixture",**dict(args,audience="https://other.invalid/mcp")),"INVALID_CREDENTIAL")
        self.assert_error(self.auth(ws,tok,ch,audience=audience),"INVALID_CREDENTIAL")
        self.assert_ok(self.admin("revoke_grant",h,ws,grant=g));self.assert_error(self.call("mcp_linked_fixture",**args),"REVOKED_CREDENTIAL")
    def test_actor_binding_race(self):
        h,ws=self.bootstrap();other=self.assert_ok(self.finish(self.begin("invite",self.invite(h,ws,email="member@example.invalid")["token"],ws),"member"))
        self.register("agent-race","agent")
        def grant(uid):return self.admin("grant",h,ws,agent="agent-race",owner=uid,scopes=["board:read"])
        with concurrent.futures.ThreadPoolExecutor(2) as pool:r=list(pool.map(grant,[h["user"],other["user"]]))
        self.assertEqual(len([v for v in r if v["error"] is None]),1)
        self.assertEqual(len([v for v in r if v["error"]=="NOT_FOUND"]),1)
        self.assertEqual(self.sql("SELECT count(DISTINCT owner_user_id) FROM delegations WHERE actor_id='agent-race'"),[(1,)])
    def test_revocation_race_and_preverified_stale(self):
        h,ws=self.bootstrap();self.register("agent-c","agent");a=self.channel(h,ws,"general")
        g=self.grant(h,ws,"agent-c",h["user"]);c=self.issue(h,ws,g)
        self.assert_error(self.admin("agent_stale",h,ws,access=c["token"],audience="urn:plasma:cli",channel=a,grant=g),"REVOKED_CREDENTIAL")
        self.assertEqual(self.sql("SELECT count(*) FROM messages"),[(0,)])
        g2=self.grant(h,ws,"agent-c",h["user"]);c2=self.issue(h,ws,g2)
        def write():return self.call("agent_write",workspace=ws,access=c2["token"],audience="urn:plasma:cli",channel=a)
        def revoke():return self.admin("revoke_grant",h,ws,grant=g2)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            w=pool.submit(write);r=pool.submit(revoke);wr=w.result();rr=r.result()
        self.assert_ok(rr);self.assertTrue(rr["changed"])
        self.assertIn(wr["error"],(None,"REVOKED_CREDENTIAL"))
        self.assertEqual(self.sql("SELECT count(*) FROM messages"),[(1 if wr["error"] is None else 0,)])
        self.assert_error(self.auth(ws,c2["token"],a),"REVOKED_CREDENTIAL")
if __name__=="__main__":unittest.main()
