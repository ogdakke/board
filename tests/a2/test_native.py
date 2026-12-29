"""Actual native A2 orchestration, real D1 SQLite, real A1 helper + signed fixture traffic."""
import base64
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import parse_qs, urlsplit

BIN, HELPER, PYTHON = map(os.path.abspath, sys.argv[1:4])
sys.argv = [sys.argv[0]]
CONFIG = {
    "clientId": "a2-fixture.apps.googleusercontent.com",
    "clientSecret": "fixture-only-client-secret",
    "publicOrigin": "https://board.example.invalid",
    "localDevelopment": False,
    "sessionKey": base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("="),
}
ORIGIN = CONFIG["publicOrigin"]
ISSUER = "https://accounts.google.com"
TRACE = Path(HELPER).parent / "exchanges.log"

class NativeAccounts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "board.sqlite"
        self.assert_ok(self.call("init"))

    def call(self, action, **kwargs):
        p = subprocess.run([BIN, str(self.db), PYTHON, HELPER],
                           input=json.dumps({"action":action,"config":CONFIG,**kwargs}),
                           text=True,capture_output=True,timeout=70)
        self.assertEqual(p.returncode,0, "native process failed (no credential output shown)")
        self.assertNotIn(CONFIG["clientSecret"], p.stdout+p.stderr)
        self.assertNotIn(CONFIG["sessionKey"], p.stdout+p.stderr)
        return json.loads(p.stdout)

    def assert_ok(self, reply):
        self.assertIsNone(reply["error"], f"error: {reply['error']}")
        return reply

    def assert_error(self, reply, *codes):
        self.assertIn(reply["error"], codes)
        self.assertIsNone(reply["token"],"denied operation returned credential")
        self.assertIsNone(reply["csrf"],"denied operation returned CSRF")
        self.assertIsNone(reply["user"],"denied operation returned user")
        return reply

    def sql(self, stmt, params=()):
        with sqlite3.connect(self.db) as c:
            return c.execute(stmt, params).fetchall()

    def exchanges(self):
        return len(TRACE.read_text().splitlines()) if TRACE.exists() else 0

    def begin(self, enrollment=None, proof=None, workspace=None, action="start", **kwargs):
        b=self.assert_ok(self.call(action,enrollment=enrollment,proof=proof,workspace=workspace,**kwargs))
        state=parse_qs(urlsplit(b["url"]).query)["state"][0]
        self.assertEqual(urlsplit(b["url"]).hostname,"accounts.google.com")
        self.assertEqual(parse_qs(urlsplit(b["url"]).query)["redirect_uri"],[ORIGIN+"/auth/google/callback"])
        if proof:
            self.assertNotIn(proof,b["url"])
            self.assertNotIn(proof,b["binding"])
        return {"state":state,"binding":b["binding"]}

    def finish(self, flow, code, **kwargs):
        return self.call("finish",**flow,code=code,**kwargs)

    def bootstrap(self):
        proof=self.assert_ok(self.call("seed"))["token"]
        self.assertEqual(len(proof),43)
        p=self.assert_ok(self.finish(self.begin("bootstrap",proof),"owner"))
        ws=self.sql("SELECT workspace_id FROM workspaces")[0][0]
        return p,ws

    def invite(self, owner, ws, **target):
        return self.assert_ok(self.call("invite",session=owner["token"],csrf=owner["csrf"],origin=ORIGIN,workspace=ws,role="member",**target))

    def test_closed_signup_bootstrap_replay_and_race(self):
        normal=self.begin()
        self.assert_error(self.finish(normal,"owner"),"FORBIDDEN")
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(0,)])
        proof=self.assert_ok(self.call("seed"))["token"]
        wrong=self.begin("bootstrap",secrets.token_urlsafe(32))
        self.assert_error(self.finish(wrong,"owner"),"FORBIDDEN")
        self.assertEqual(self.sql("SELECT count(*) FROM workspaces"),[(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(0,)])
        self.assertEqual(self.sql("SELECT consumed_ms FROM bootstrap_enrollment"),[(None,)])
        flow=self.begin("bootstrap",proof)
        before=self.exchanges()
        self.assert_error(self.finish({**flow,"binding":secrets.token_urlsafe(32)},"owner"),"LOGIN_REPLAY")
        self.assertEqual(self.exchanges(),before,"wrong binding reached exchange")
        with concurrent.futures.ThreadPoolExecutor(2) as ex:
            results=list(ex.map(lambda _:self.finish(flow,"owner"),range(2)))
        self.assertEqual(sum(r["error"] is None for r in results),1)
        self.assertEqual(sum(r["error"]=="LOGIN_REPLAY" for r in results),1)
        self.assertEqual(self.exchanges()-before,1,"replay reached exchange")
        owner=next(r for r in results if r["error"] is None)
        self.assertEqual(self.sql("SELECT role,active FROM memberships"),[("owner",1)])
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(1,)])
        self.assertEqual(self.sql("SELECT count(*) FROM browser_sessions"),[(1,)])
        self.assert_ok(self.call("auth",session=owner["token"]))
        self.assert_error(self.finish(flow,"owner"),"LOGIN_REPLAY")
        self.assert_error(self.call("seed"),"AUTH_UNAVAILABLE","CONFLICT")
        self.assert_error(self.finish(self.begin(),"other-owner-email"),"FORBIDDEN")
        self.assertEqual(self.sql("SELECT count(*) FROM external_identities"),[(1,)])
        # Only digests persist, not bootstrap proof, state, binding, session or CSRF.
        self.assertEqual(self.sql("SELECT token_digest FROM bootstrap_enrollment"),[(hashlib.sha256(proof.encode()).hexdigest(),)])
        dump=b"".join(p.read_bytes() for p in self.temp_dir_files())
        for secret in (proof,flow["state"],flow["binding"],owner["token"],owner["csrf"]):
            self.assertNotIn(secret.encode(),dump)

    def temp_dir_files(self):
        return [p for p in Path(self.temp.name).glob("board.sqlite*") if p.is_file()]

    def test_invite_binding_atomic_use_and_no_email_linking(self):
        owner,ws=self.bootstrap()
        invite=self.invite(owner,ws,email="member@example.invalid")
        bad=self.begin("invite",invite["token"],ws)
        self.assert_error(self.finish(bad,"intruder"),"FORBIDDEN")
        self.assertEqual(self.sql("SELECT accepted_ms FROM invitations"),[(None,)])
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(1,)])
        f1=self.begin("invite",invite["token"],ws)
        f2=self.begin("invite",invite["token"],ws)
        with concurrent.futures.ThreadPoolExecutor(2) as ex:
            replies=list(ex.map(lambda flow:self.finish(flow,"member"),[f1,f2]))
        self.assertEqual(sum(r["error"] is None for r in replies),1)
        self.assertEqual(self.sql("SELECT role,count(*) FROM memberships GROUP BY role ORDER BY role"),[("member",1),("owner",1)])
        member=next(r for r in replies if r["error"] is None)
        self.assertNotEqual(member["user"],owner["user"])
        self.assert_error(self.finish(self.begin(),"same-member-email"),"FORBIDDEN")
        self.assert_error(self.call("invite",session=member["token"],csrf=member["csrf"],origin=ORIGIN,workspace=ws,role="member",email="x@example.invalid"),"FORBIDDEN")
        inv2=self.invite(owner,ws,issuer=ISSUER,subject="intruder-sub")
        self.assert_error(self.finish(self.begin("invite",inv2["token"],ws),"same-member-email"),"FORBIDDEN")
        self.assert_ok(self.call("revoke_invite",session=owner["token"],csrf=owner["csrf"],origin=ORIGIN,workspace=ws,invite_id=inv2["invite_id"]))
        self.assert_error(self.finish(self.begin("invite",inv2["token"],ws),"intruder"),"NOT_FOUND")
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(2,)])
        self.assertNotIn(invite["token"].encode(),b"".join(p.read_bytes() for p in self.temp_dir_files()))

    def test_workspace_list_is_scoped_and_revalidated(self):
        owner,ws=self.bootstrap()
        self.sql("INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES(?,?,?,?)",("foreign-ws","foreign","Foreign",1))
        self.sql("INSERT INTO memberships(workspace_id,user_id,membership_id,role,active) VALUES(?,?,?,?,?)",("foreign-ws",owner["user"],"inactive-membership","viewer",0))
        page=self.assert_ok(self.call("workspaces",session=owner["token"]))
        self.assertEqual(page["workspaces"],[ws])
        page=self.assert_ok(self.call("workspaces",session=owner["token"],workspace=ws))
        self.assertEqual(page["workspaces"],[])
        self.assert_ok(self.call("logout",session=owner["token"],csrf=owner["csrf"],origin=ORIGIN))
        self.assert_error(self.call("workspaces",session=owner["token"]),"REVOKED_CREDENTIAL")

    def test_link_current_session_csrf_rotation_and_expiry(self):
        first,ws=self.bootstrap()
        second=self.assert_ok(self.finish(self.begin(),"owner"))
        self.assertEqual(first["user"],second["user"])
        self.assertNotEqual(first["token"],second["token"])
        self.assert_error(self.call("unsafe",session=first["token"],csrf=second["csrf"],origin=ORIGIN),"FORBIDDEN")
        self.assert_error(self.call("unsafe",session=first["token"],csrf=first["csrf"],origin="https://evil.invalid"),"FORBIDDEN")
        self.assert_error(self.call("link",session=first["token"],csrf=second["csrf"],origin=ORIGIN),"FORBIDDEN")
        self.assert_error(self.call("link",session=first["token"],csrf=first["csrf"],origin="https://evil.invalid"),"FORBIDDEN")
        flow=self.begin(action="link",session=first["token"],csrf=first["csrf"],origin=ORIGIN)
        before=self.exchanges()
        self.assert_error(self.finish(flow,"link",session=second["token"]),"FORBIDDEN")
        self.assertEqual(self.exchanges(),before)
        linked=self.assert_ok(self.finish(flow,"link",session=first["token"]))
        self.assertEqual(linked["user"],first["user"])
        self.assertNotEqual(linked["token"],first["token"])
        self.assert_error(self.call("auth",session=first["token"]),"REVOKED_CREDENTIAL")
        self.assert_ok(self.call("auth",session=linked["token"]))
        self.assertEqual(self.assert_ok(self.finish(self.begin(),"link"))["user"],first["user"])
        self.assertEqual(self.sql("SELECT count(*) FROM external_identities"),[(2,)])
        # Make current session old, only tests mutate DB fixtures directly.
        self.sql("UPDATE browser_sessions SET issued_ms=? WHERE credential_id=?",(int(time.time()*1000)-300001,linked["credential"]))
        self.assert_error(self.call("link",session=linked["token"],csrf=linked["csrf"],origin=ORIGIN),"FORBIDDEN")
        self.assert_ok(self.call("logout",session=linked["token"],csrf=linked["csrf"],origin=ORIGIN))
        self.assert_error(self.call("auth",session=linked["token"]),"REVOKED_CREDENTIAL")
        self.sql("UPDATE browser_sessions SET idle_until_ms=? WHERE credential_id=?",(int(time.time()*1000)-1,second["credential"]))
        self.assert_error(self.call("auth",session=second["token"]),"EXPIRED_CREDENTIAL")

if __name__=="__main__":
    unittest.main(verbosity=2)
