"""Real native A2 signed fixture and A4 grant, Authlib helper, D1 v3 DB.
No production account, no network identity provider, no seeded bearer token.
"""
import base64, concurrent.futures, hashlib, importlib.util, json, os, secrets, subprocess, sys, unittest
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

spec=importlib.util.spec_from_file_location("a2_fixture",Path(__file__).parents[2]/"a2"/"test_native.py")
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)
ORIGIN=fixture.ORIGIN; RESOURCE=ORIGIN+"/mcp"
REDIRECT="http://127.0.0.1:8765/callback"
HELPER=os.environ["A5_HELPER"]

class DurableOAuth(unittest.TestCase):
    setUp=fixture.NativeAccounts.setUp
    assert_ok=fixture.NativeAccounts.assert_ok
    assert_error=fixture.NativeAccounts.assert_error
    sql=fixture.NativeAccounts.sql
    begin=fixture.NativeAccounts.begin
    finish=fixture.NativeAccounts.finish
    bootstrap=fixture.NativeAccounts.bootstrap
    invite=fixture.NativeAccounts.invite
    def call(self,action,**kw):
        return fixture.NativeAccounts.call(self,action,mcp_helper=HELPER,**kw)
    def admin(self,action,h,ws,**kw):
        return self.call(action,session=h["token"],csrf=h["csrf"],origin=ORIGIN,workspace=ws,**kw)
    def setup_grant(self):
        h,ws=self.bootstrap()
        self.sql("INSERT INTO actors VALUES('agent-a','agent',NULL,'agent-a','Agent A',NULL,1)")
        g=self.assert_ok(self.admin("grant",h,ws,agent="agent-a",owner=h["user"],scopes=["board:read","message:write"]))["grant_id"]
        ch=self.assert_ok(self.admin("create_channel",h,ws,path="general"))["channel_id"]
        self.assert_ok(self.call("mcp_register",client="registered",agent="agent-a",redirect=REDIRECT,scopes=["board:read","message:write"]))
        return h,ws,g,ch
    def query(self,**changes):
        verifier=secrets.token_urlsafe(48)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        q=dict(response_type="code",client_id="registered",redirect_uri=REDIRECT,scope="board:read",state=secrets.token_urlsafe(24),resource=RESOURCE,code_challenge=challenge,code_challenge_method="S256")
        q.update(changes)
        return q,verifier
    def response(self,action,**kw):
        return self.assert_ok(self.call(action,**kw))["oauth"]
    def approve(self,h,ws,g,q,approved=True):
        return self.assert_ok(self.admin("mcp_authorize",h,ws,grant=g,oauth_input=urlencode(q),approved=approved))["oauth"]
    def form(self,q,code,verifier,**changes):
        p=dict(grant_type="authorization_code",client_id=q["client_id"],redirect_uri=q["redirect_uri"],code=code,code_verifier=verifier,resource=q["resource"]);p.update(changes)
        return urlencode(p)
    def issue(self,h,ws,g):
        q,verifier=self.query()
        p=self.response("mcp_preview",oauth_input=urlencode(q))
        self.assertEqual(p["client_id"],"registered")
        self.assertEqual(p["audience"],RESOURCE)
        auth=self.approve(h,ws,g,q)
        self.assertEqual(auth["status"],303)
        loc=dict(auth["headers"])["Location"]
        params=parse_qs(urlsplit(loc).query)
        self.assertEqual(params["state"],[q["state"]])
        self.assertEqual(params["iss"],[ORIGIN])
        code=params["code"][0]
        form=self.form(q,code,verifier)
        token=self.response("mcp_token",oauth_input=form)
        self.assertEqual(token["status"],200)
        self.last_refresh=token["body"]["refresh_token"]
        self.assertRegex(self.last_refresh,r"^board_rt_[A-Za-z0-9]{64}$")
        return token["body"]["access_token"],code,form
    def auth(self,token,ws,ch,**kw):
        p=self.call("mcp_auth",workspace=ws,channel=ch,access="Bearer "+token,scopes=kw.pop("scopes",["board:read"]),**kw)
        return self.assert_ok(p)
    def test_actual_oauth_and_replay(self):
        h,ws,g,ch=self.setup_grant()
        tok,code,form=self.issue(h,ws,g)
        digest=hashlib.sha256(b"board-mcp:access\0"+tok.encode()).hexdigest()
        cod=hashlib.sha256(b"board-mcp:code\0"+code.encode()).hexdigest()
        self.assertEqual(self.sql("SELECT digest_or_issuer_ref,kind,workspace_id,grant_id FROM credentials WHERE kind='board-access'"),[(digest,"board-access",ws,g)])
        self.assertEqual(self.sql("SELECT digest FROM mcp_oauth_codes"),[(cod,)])
        self.assertEqual(self.sql("SELECT client_id,code_digest,issuer FROM mcp_oauth_access"),[("registered",cod,ORIGIN)])
        self.assertEqual(self.sql("SELECT count(*) FROM mcp_oauth_consents WHERE consumed_ms IS NOT NULL"),[(1,)])
        for file in Path(self.temp.name).glob("board.sqlite*"):
            if file.is_file():
                raw=file.read_bytes();self.assertNotIn(tok.encode(),raw);self.assertNotIn(code.encode(),raw)
        result=self.auth(tok,ws,ch)
        self.assertEqual(result["actor"],"agent-a");self.assertEqual(result["on_behalf"],h["user"]);self.assertEqual(result["grant_id"],g)
        self.assertIsNone(self.auth(tok,ws,ch,scopes=["message:write"])["actor"])
        self.assertIsNone(self.auth(tok,ws,ch,mcp_origin="https://other.invalid")["actor"])
        self.assertIsNone(self.auth(h["token"],ws,ch)["actor"])
        repeat=self.response("mcp_token",oauth_input=form)
        self.assertEqual(repeat["body"]["error"],"invalid_grant")
        self.assertIsNone(self.auth(tok,ws,ch)["actor"])
    def test_pkce_and_revocation(self):
        h,ws,g,ch=self.setup_grant()
        q,verifier=self.query()
        bad=dict(q,resource="https://other.invalid/mcp")
        self.assertEqual(self.response("mcp_preview",oauth_input=urlencode(bad))["status"],400)
        bad=dict(q,code_challenge_method="plain")
        self.assertEqual(self.response("mcp_preview",oauth_input=urlencode(bad))["status"],400)
        denial=self.approve(h,ws,g,q,False)
        self.assertEqual(parse_qs(urlsplit(dict(denial["headers"])["Location"]).query)["error"],["access_denied"])
        self.assertEqual(self.sql("SELECT count(*) FROM mcp_oauth_codes"),[(0,)])
        replay=self.admin("mcp_authorize",h,ws,grant=g,oauth_input=urlencode(q),approved=True)
        self.assertIsNotNone(replay["error"])
        q,verifier=self.query()
        auth=self.approve(h,ws,g,q)
        code=parse_qs(urlsplit(dict(auth["headers"])["Location"]).query)["code"][0]
        wrong=self.response("mcp_token",oauth_input=self.form(q,code,secrets.token_urlsafe(48)))
        self.assertEqual(wrong["body"]["error"],"invalid_grant")
        self.assertEqual(self.sql("SELECT count(*) FROM mcp_oauth_access"),[(0,)])
        ok=self.response("mcp_token",oauth_input=self.form(q,code,verifier))
        self.assertEqual(ok["status"],200)
        token=ok["body"]["access_token"]
        self.assertEqual(self.auth(token,ws,ch)["actor"],"agent-a")
        revoke=self.response("mcp_revoke",oauth_input=urlencode(dict(client_id="registered",token=token,token_type_hint="access_token")))
        self.assertEqual(revoke["status"],200)
        self.assertIsNone(self.auth(token,ws,ch)["actor"])
        tok,_,_=self.issue(h,ws,g)
        self.sql("UPDATE credentials SET expires_ms=0 WHERE kind='board-access'")
        self.assertIsNone(self.auth(tok,ws,ch)["actor"])
        tok,_,_=self.issue(h,ws,g)
        self.assertTrue(self.assert_ok(self.admin("revoke_grant",h,ws,grant=g))["changed"])
        self.assertIsNone(self.auth(tok,ws,ch)["actor"])
    def test_concurrent_code_one_winner_revoked(self):
        h,ws,g,ch=self.setup_grant();q,verifier=self.query()
        a=self.approve(h,ws,g,q)
        code=parse_qs(urlsplit(dict(a["headers"])["Location"]).query)["code"][0]
        form=self.form(q,code,verifier)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            rs=list(pool.map(lambda _:self.response("mcp_token",oauth_input=form),[0,1]))
        self.assertEqual(sorted(r["status"] for r in rs),[200,400])
        token=next(r["body"]["access_token"] for r in rs if r["status"]==200)
        self.assertEqual(self.sql("SELECT count(*) FROM mcp_oauth_access"),[(1,)])
        self.assertIsNone(self.auth(token,ws,ch)["actor"])

    def refresh_form(self,token,**changes):
        p=dict(grant_type="refresh_token",client_id="registered",resource=RESOURCE,refresh_token=token);p.update(changes)
        return urlencode(p)
    def refresh(self,token,**changes):
        return self.response("mcp_token",oauth_input=self.refresh_form(token,**changes))
    def test_actual_refresh_rotation_replay_and_binding(self):
        h,ws,g,ch=self.setup_grant()
        a,_,_=self.issue(h,ws,g);rt=self.last_refresh
        self.assert_ok(self.call("mcp_register",client="other",agent="agent-a",redirect=REDIRECT,scopes=["board:read","message:write"]))
        self.assertEqual(self.refresh(rt,client_id="other")["body"]["error"],"invalid_grant")
        self.assertEqual(self.refresh(rt,resource="https://other.invalid/mcp")["status"],400)
        self.assertEqual(self.refresh(rt,scope="message:write")["body"]["error"],"invalid_scope")
        self.assertIsNone(self.auth(rt,ws,ch)["actor"])
        self.assertEqual(self.auth(a,ws,ch)["actor"],"agent-a")
        r=self.refresh(rt);self.assertEqual(r["status"],200,r)
        b=r["body"]["access_token"];new=r["body"]["refresh_token"]
        self.assertNotEqual(rt,new)
        self.assertEqual(self.auth(b,ws,ch)["actor"],"agent-a")
        self.assertIsNone(self.auth(b,ws,ch,scopes=["message:write"])["actor"])
        self.assertIsNone(self.auth(b,ws,ch,mcp_origin="https://other.invalid")["actor"])
        dig=hashlib.sha256(b"board-mcp:refresh\0"+rt.encode()).hexdigest()
        ndig=hashlib.sha256(b"board-mcp:refresh\0"+new.encode()).hexdigest()
        self.assertEqual(self.sql("SELECT digest,generation FROM mcp_oauth_refresh_tokens ORDER BY generation"),[(dig,0),(ndig,1)])
        self.assertEqual(self.sql("SELECT current_generation FROM mcp_oauth_refresh_families"),[(1,)])
        self.assertEqual(self.sql("SELECT generation FROM mcp_oauth_refresh_access"),[(1,)])
        self.assertNotIn(rt,str(self.sql("SELECT * FROM mcp_oauth_refresh_tokens")))
        self.assertNotIn(new,str(self.sql("SELECT * FROM mcp_oauth_refresh_tokens")))
        self.assertNotIn(b,str(self.sql("SELECT * FROM credentials")))
        epoch=self.sql("SELECT auth_epoch FROM auth_clock")[0][0]
        self.assertEqual(self.refresh(rt)["body"]["error"],"invalid_grant")
        self.assertGreater(self.sql("SELECT auth_epoch FROM auth_clock")[0][0],epoch)
        self.assertIsNone(self.auth(a,ws,ch)["actor"]);self.assertIsNone(self.auth(b,ws,ch)["actor"])
        self.assertEqual(self.refresh(new)["body"]["error"],"invalid_grant")
    def test_actual_refresh_concurrent_generation_one_winner_and_revoke(self):
        h,ws,g,ch=self.setup_grant()
        a,_,_=self.issue(h,ws,g);rt=self.last_refresh
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            rs=list(pool.map(lambda _:self.refresh(rt),range(2)))
        self.assertEqual(sorted(r["status"] for r in rs),[200,400])
        winner=next(r["body"] for r in rs if r["status"]==200)
        self.assertEqual(self.sql("SELECT generation FROM mcp_oauth_refresh_tokens ORDER BY generation"),[(0,),(1,)])
        self.assertIsNone(self.auth(winner["access_token"],ws,ch)["actor"])
        self.assertEqual(self.refresh(winner["refresh_token"])["body"]["error"],"invalid_grant")
        self.assertIsNone(self.auth(a,ws,ch)["actor"])
    def test_actual_refresh_expiry_revocation_and_legacy_code(self):
        h,ws,g,ch=self.setup_grant()
        a,_,_=self.issue(h,ws,g);rt=self.last_refresh
        end=self.sql("SELECT expires_at FROM mcp_oauth_refresh_families")[0][0]
        self.assertLessEqual(end,self.sql("SELECT expires_ms/1000 FROM delegations WHERE grant_id=?",(g,))[0][0])
        r=self.refresh(rt);self.assertEqual(r["status"],200)
        self.assertEqual(self.sql("SELECT expires_at FROM mcp_oauth_refresh_families"),[(end,)])
        b=r["body"]["access_token"];new=r["body"]["refresh_token"]
        revoke=self.response("mcp_revoke",oauth_input=urlencode(dict(client_id="registered",token=new,token_type_hint="refresh_token")))
        self.assertEqual(revoke["status"],200)
        self.assertIsNone(self.auth(a,ws,ch)["actor"]);self.assertIsNone(self.auth(b,ws,ch)["actor"])
        self.assertEqual(self.refresh(new)["body"]["error"],"invalid_grant")
        a,code,_=self.issue(h,ws,g);rt=self.last_refresh
        cod=hashlib.sha256(b"board-mcp:code\0"+code.encode()).hexdigest()
        self.sql("UPDATE mcp_oauth_refresh_families SET issued_at=1,expires_at=2 WHERE code_digest=?",(cod,))
        self.sql("UPDATE mcp_oauth_refresh_tokens SET issued_at=1 WHERE code_digest=?",(cod,))
        self.assertEqual(self.refresh(rt)["body"]["error"],"invalid_grant")
        self.assertIsNone(self.auth(a,ws,ch)["actor"])
        q,v=self.query();a=self.approve(h,ws,g,q)
        code=parse_qs(urlsplit(dict(a["headers"])["Location"]).query)["code"][0]
        cod=hashlib.sha256(b"board-mcp:code\0"+code.encode()).hexdigest()
        # Fixture models a v2 pending code (no v3 eligibility marker).
        self.sql("DELETE FROM mcp_oauth_refresh_families WHERE code_digest=?",(cod,))
        r=self.response("mcp_token",oauth_input=self.form(q,code,v))
        self.assertEqual(r["status"],200);self.assertNotIn("refresh_token",r["body"])
    def test_actual_refresh_owner_grant_client_and_channel_policy(self):
        h,ws,g,ch=self.setup_grant()
        # New restricted grant, actual native A4 issuance and channel policy.
        rg=self.assert_ok(self.admin("grant",h,ws,agent="agent-a",owner=h["user"],scopes=["board:read"],channels=[ch]))["grant_id"]
        _,_,_=self.issue(h,ws,rg);rt=self.last_refresh
        r=self.refresh(rt);self.assertEqual(r["status"],200);a=r["body"]["access_token"];rt=r["body"]["refresh_token"]
        self.assertEqual(self.auth(a,ws,ch)["actor"],"agent-a")
        self.sql("DELETE FROM delegation_channels WHERE workspace_id=? AND grant_id=?",(ws,rg))
        denied=self.call("mcp_auth",workspace=ws,channel=ch,access="Bearer "+a,scopes=["board:read"])
        self.assertIsNotNone(denied["error"])
        self.assertTrue(self.assert_ok(self.admin("revoke_grant",h,ws,grant=rg))["changed"])
        self.assertEqual(self.refresh(rt)["body"]["error"],"invalid_grant")
        a,_,_=self.issue(h,ws,g);rt=self.last_refresh
        self.assertTrue(self.assert_ok(self.call("mcp_disable",client="registered"))["changed"])
        self.assertGreaterEqual(self.refresh(rt)["status"],400)
        self.assertIsNone(self.auth(a,ws,ch)["actor"])
    def test_actual_refresh_commit_failure_no_token_and_retry(self):
        h,ws,g,ch=self.setup_grant()
        a,_,_=self.issue(h,ws,g);rt=self.last_refresh
        try:
            r=self.call("mcp_token_commit_loss",oauth_input=self.refresh_form(rt))
            self.assertEqual(r["error"],"COMMIT_UNKNOWN");self.assertIsNone(r["oauth"])
            self.assertEqual(self.sql("SELECT generation FROM mcp_oauth_refresh_tokens"),[(0,)])
            self.assertEqual(self.sql("SELECT count(*) FROM credentials WHERE kind='board-access'"),[(1,)])
        finally:
            if hasattr(self,"pg"):
                self.sql("DROP TRIGGER IF EXISTS a5_refresh_commit_loss ON mcp_oauth_refresh_tokens")
                self.sql("DROP FUNCTION IF EXISTS a5_abort_refresh_commit()")
            else:
                self.sql("DROP TRIGGER IF EXISTS a5_refresh_commit_loss")
                self.sql("DROP TABLE IF EXISTS a5_refresh_commit_fixture")
        # No outcome was emitted. Actual failed commit rolled back, so retry
        # can win. If its success response is then lost, retrying old handle
        # is known reuse and atomically revokes every linked access.
        r=self.refresh(rt);self.assertEqual(r["status"],200)
        b=r["body"]["access_token"]
        self.assertEqual(self.refresh(rt)["body"]["error"],"invalid_grant")
        self.assertIsNone(self.auth(a,ws,ch)["actor"]);self.assertIsNone(self.auth(b,ws,ch)["actor"])
    def test_actual_refresh_owner_inactive(self):
        h,ws,g,ch=self.setup_grant()
        a,_,_=self.issue(h,ws,g);rt=self.last_refresh
        self.sql("UPDATE users SET active=FALSE WHERE user_id=?",(h["user"],))
        self.assertEqual(self.refresh(rt)["body"]["error"],"invalid_grant")
        self.assertIsNone(self.auth(a,ws,ch)["actor"])
    def test_browser_consent_scope_client_binding_and_expiry(self):
        h,ws,g,ch=self.setup_grant()
        member=self.assert_ok(self.finish(self.begin("invite",self.invite(h,ws,email="member@example.invalid")["token"],ws),"member"))
        q,verifier=self.query()
        bad=self.admin("mcp_authorize",member,ws,grant=g,oauth_input=urlencode(q),approved=True)
        self.assertIsNotNone(bad["error"])
        bad=self.call("mcp_authorize",workspace=ws,session=h["token"],csrf="not-a-valid-csrf",origin=ORIGIN,grant=g,oauth_input=urlencode(q),approved=True)
        self.assertIsNotNone(bad["error"])
        self.assertEqual(self.sql("SELECT count(*) FROM mcp_oauth_codes"),[(0,)])
        wrong=dict(q,redirect_uri="https://attacker.invalid/callback")
        self.assertGreaterEqual(self.response("mcp_preview",oauth_input=urlencode(wrong))["status"],400)
        auth=self.approve(h,ws,g,q)
        code=parse_qs(urlsplit(dict(auth["headers"])["Location"]).query)["code"][0]
        self.assertEqual(self.response("mcp_token",oauth_input=self.form(q,code,verifier,resource="https://other.invalid/mcp"))["status"],400)
        self.sql("UPDATE mcp_oauth_codes SET issued_at=1,expires_at=2")
        self.assertEqual(self.response("mcp_token",oauth_input=self.form(q,code,verifier))["body"]["error"],"invalid_grant")
        tok,_,_=self.issue(h,ws,g)
        self.assertTrue(self.assert_ok(self.call("mcp_disable",client="registered"))["changed"])
        self.assertIsNone(self.auth(tok,ws,ch)["actor"])
        self.assertEqual(self.sql("SELECT count(*) FROM credentials WHERE kind='board-access' AND revoked_ms IS NULL"),[(0,)])

if __name__=="__main__":unittest.main()
