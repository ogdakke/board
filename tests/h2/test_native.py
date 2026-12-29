"""Router-level native HTTP request/response, actual SQLite, signed Google fixture."""
import base64
import json
import os
from pathlib import Path
import sqlite3
import secrets
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import parse_qs, urlencode, urlsplit

BIN, HELPER, PYTHON = map(os.path.abspath, sys.argv[1:4])
sys.argv = [sys.argv[0]]
ORIGIN = "https://board.example.invalid"
CONFIG = {
    "clientId":"a2-fixture.apps.googleusercontent.com",
    "clientSecret":"fixture-only-client-secret",
    "publicOrigin":ORIGIN,
    "localDevelopment":False,
    "sessionKey":base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("="),
}


class H2(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "board.sqlite"
        self.cookies = {}
        self.assertEqual(self.call("init")["status"],200)

    def call(self, action="http", **kwargs):
        p = subprocess.run([BIN, str(self.db), PYTHON, HELPER],
            input=json.dumps({"config":CONFIG,"action":action,**kwargs}),
            capture_output=True,text=True,timeout=70)
        self.assertEqual(p.returncode,0,"native process failed")
        self.assertNotIn(CONFIG["clientSecret"],p.stdout+p.stderr)
        self.assertNotIn(CONFIG["sessionKey"],p.stdout+p.stderr)
        return json.loads(p.stdout)

    def http(self,target,method="GET",body=None,csrf=None,origin=ORIGIN,extra="",save=True):
        headers=""
        if origin is not None:
            headers+=f"Origin: {origin}\r\n"
        if self.cookies:
            headers+="Cookie: "+"; ".join(k+"="+v for k,v in self.cookies.items())+"\r\n"
        if csrf is not None:
            headers+=f"X-Board-CSRF: {csrf}\r\n"
        if body is not None:
            headers+="Content-Type: application/json\r\n"
        r=self.call(method=method,target=target,headers=headers+extra,body=json.dumps(body) if body is not None else "")
        if save:
            for line in r["headers"].splitlines():
                if line.startswith("Set-Cookie: "):
                    pair, *attrs = line[12:].split("; ")
                    name,value = pair.split("=",1)
                    self.assertTrue(name.startswith("__Host-board-"))
                    self.assertIn("Secure",attrs)
                    self.assertIn("HttpOnly",attrs)
                    self.assertIn("Path=/",attrs)
                    self.assertIn("SameSite=Lax",attrs)
                    self.assertFalse(any(attr.startswith("Domain=") for attr in attrs))
                    if value:
                        self.cookies[name]=value
                    else:
                        self.cookies.pop(name,None)
        self.assertIn("Cache-Control: no-store",r["headers"])
        self.assertIn("Referrer-Policy: no-referrer",r["headers"])
        return r

    def begin(self,enrollment="existing",token=None,workspace=None):
        s=self.http("/api/session")
        self.assertEqual(s["status"],200)
        data=json.loads(s["body"])
        self.assertEqual(data["state"],"signedOut")
        i={"enrollment":enrollment}
        if token is not None:i["token"]=token
        if workspace is not None:i["workspaceId"]=workspace
        r=self.http("/auth/google/start","POST",i,data["csrf"])
        self.assertEqual(r["status"],200)
        url=json.loads(r["body"])["authorizationUrl"]
        self.assertEqual(urlsplit(url).hostname,"accounts.google.com")
        self.assertNotIn(token or "\x00",url)
        return parse_qs(urlsplit(url).query)["state"][0]

    def finish(self,state,code="owner"):
        return self.http("/auth/google/callback?"+urlencode({"state":state,"code":code}),origin=None)

    def sql(self,query):
        with sqlite3.connect(self.db) as db:return db.execute(query).fetchall()

    def test_bootstrap_invite_logout(self):
        # No first visitor wins: successful upstream identity but no account or workspace.
        r=self.finish(self.begin())
        self.assertEqual(r["status"],303)
        self.assertIn("Location: /board/sign-in?login=failed",r["headers"])
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(0,)])
        proof=self.call("seed")["body"]
        state=self.begin("bootstrap",proof)
        r=self.finish(state)
        self.assertEqual(r["status"],303)
        self.assertIn("Location: /board/workspaces",r["headers"])
        self.assertNotIn(state,r["headers"])
        self.assertNotIn(proof,r["headers"])
        r=self.http("/api/session")
        self.assertEqual(r["status"],200)
        s=json.loads(r["body"])
        self.assertEqual(s["state"],"signedIn")
        self.assertEqual(s["actor"]["kind"],"person")
        ws=s["workspaces"][0]["id"]
        self.assertEqual(self.sql("SELECT workspace_id FROM workspaces"),[(ws,)])
        self.assertEqual(s["workspaces"][0]["operations"],[])
        self.assertEqual(self.http("/auth/logout","POST",csrf=secrets.token_urlsafe(32))["status"],403)
        self.assertEqual(self.http("/auth/logout","POST",csrf=s["csrf"],origin="https://attacker.invalid")["status"],403)
        r=self.http("/api/invitations/issue","POST",{"workspaceId":ws,"email":"member@example.invalid","role":"member"},s["csrf"])
        self.assertEqual(r["status"],201)
        invite=json.loads(r["body"])
        self.assertTrue(invite["token"])
        # Separate one-use proof revoked before any future consumption.
        revoke=json.loads(self.http("/api/invitations/issue","POST",{"workspaceId":ws,"email":"intruder@example.invalid","role":"member"},s["csrf"])["body"])
        self.assertEqual(self.http("/api/invitations/revoke","POST",{"workspaceId":ws,"invitationId":revoke["invitationId"]},s["csrf"])["status"],204)
        stale=dict(self.cookies)
        self.assertEqual(self.http("/auth/logout","POST",csrf=s["csrf"])["status"],204)
        self.cookies=stale
        self.assertEqual(json.loads(self.http("/api/session")["body"])["state"],"signedOut")
        self.cookies={}
        # Verified email mismatch must not consume invitation.
        bad=self.finish(self.begin("invite",invite["token"],ws),"intruder")
        self.assertIn("Location: /board/sign-in?login=failed",bad["headers"])
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(1,)])
        good=self.finish(self.begin("invite",invite["token"],ws),"member")
        self.assertIn("Location: /board/workspaces",good["headers"])
        member=json.loads(self.http("/api/session")["body"])
        self.assertEqual(member["workspaces"][0]["id"],ws)
        self.assertEqual(self.http("/api/invitations/issue","POST",{"workspaceId":ws,"email":"intruder@example.invalid","role":"member"},member["csrf"])["status"],403)
        self.assertEqual(self.http("/auth/logout","POST",csrf=member["csrf"])["status"],204)
        replay=self.finish(self.begin("invite",invite["token"],ws),"member")
        self.assertIn("Location: /board/sign-in?login=failed",replay["headers"])
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(2,)])

    def test_link_rotates_session_and_loopback_cookie_names(self):
        proof=self.call("seed")["body"]
        self.finish(self.begin("bootstrap",proof))
        me=json.loads(self.http("/api/session")["body"])
        prior=dict(self.cookies)
        self.assertEqual(self.http("/auth/google/link","POST",csrf=secrets.token_urlsafe(32))["status"],403)
        link=self.http("/auth/google/link","POST",csrf=me["csrf"])
        self.assertEqual(link["status"],200)
        state=parse_qs(urlsplit(json.loads(link["body"])["authorizationUrl"]).query)["state"][0]
        self.assertIn("Location: /board/workspaces",self.finish(state,"link")["headers"])
        linked=json.loads(self.http("/api/session")["body"])
        self.assertEqual(linked["actor"]["id"],me["actor"]["id"])
        self.assertNotEqual(prior["__Host-board-session"],self.cookies["__Host-board-session"])
        self.assertNotEqual(me["csrf"],linked["csrf"])
        self.cookies=prior
        self.assertEqual(json.loads(self.http("/api/session")["body"])["state"],"signedOut")
        # Inspect actual adapter headers for the separate local mode. Browser
        # and reverse proxy behavior is independently checked by Q6.
        local=dict(CONFIG,publicOrigin="http://127.0.0.1:8080",localDevelopment=True)
        r=self.call(config=local,method="GET",target="/api/session",headers="Origin: http://127.0.0.1:8080\r\n")
        self.assertEqual(r["status"],200)
        self.assertIn("Set-Cookie: board-local-preauth=",r["headers"])
        self.assertNotIn("; Secure",r["headers"])

    def test_csrf_duplicate_cookie_and_query(self):
        s=json.loads(self.http("/api/session")["body"])
        self.assertEqual(self.http("/auth/google/start","POST",{"enrollment":"existing"},s["csrf"],origin=None)["status"],403)
        self.assertEqual(self.http("/auth/google/start","POST",{"enrollment":"existing"},s["csrf"],extra=f"Origin: {ORIGIN}\r\n")["status"],403)
        self.assertEqual(self.http("/auth/google/start","POST",{"enrollment":"existing"},s["csrf"],extra="X-Board-CSRF: "+s["csrf"]+"\r\n")["status"],400)
        self.assertEqual(self.sql("SELECT count(*) FROM login_attempts"),[(0,)])
        state=self.begin()
        r=self.http("/auth/google/callback?"+urlencode({"state":state,"code":"owner"})+"&state=duplicate",origin=None)
        self.assertEqual(r["status"],303)
        self.assertIn("Location: /board/sign-in?login=failed",r["headers"])
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(0,)])
        self.assertEqual(self.http("/api/session",origin="https://attacker.invalid")["status"],403)

if __name__=="__main__":
    unittest.main()
