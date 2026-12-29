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
    def req(self,target,body=None,**kwargs):
        r=self.raw(target,body,**kwargs);self.assertEqual(r["status"],200,r["body"][:250]);return json.loads(r["body"])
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
        self.error(posts,409,"duplicate_id",{"channel":"work/design","text":"changed","id":"client-root"})
        self.error(posts,400,"invalid_request",{"channel":"work/design","text":"hello","id":"client-root"},extra="Idempotency-Key: different\r\n")
        self.assertEqual(self.req(self.route("/posts/client-root"))["message"]["id"],first["id"])
        self.error(self.route("/posts/absent"),404,"post_not_found")
        # Calls are separate processes: persistence and actual native response across reopen.
        self.assertEqual(self.req(posts+"?channel=work%2Fdesign")["messages"][0]["id"],first["id"])
        root_id=first["id"]
        def race(text):return self.raw(posts,{"re":root_id,"after":root_id,"text":text})
        with ThreadPoolExecutor(max_workers=2) as pool:rs=list(pool.map(race,["one","two"]))
        self.assertEqual(sorted(r["status"] for r in rs),[200,409])
        self.assertEqual(json.loads(next(r for r in rs if r["status"]==409)["body"])["error"]["code"],"newer_message")
        child=json.loads(next(r for r in rs if r["status"]==200)["body"])["message"]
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
        self.error(ch,403,"forbidden",{"path":"not-admin"})
        self.error(posts+"/"+hidden["id"],404,"message_not_found")
        self.error(posts+"/missing",404,"message_not_found")
        self.error(posts+"?channel=secret",404,"channel_not_found")
        self.error(posts+"?channel=missing",404,"channel_not_found")
        self.error(self.route("/posts/owner-key"),404,"post_not_found")
        self.req(posts,{"channel":"alpha","text":"member post","id":"owner-key"})
        self.assertEqual(self.req(self.route("/posts/owner-key"))["message"]["text"],"member post")
    def test_strict_scope_and_cursor(self):
        ch=self.route("/channels");posts=self.route("/messages")
        self.error(ch,401,"unauthorized",auth=False)
        self.error(ch,403,"forbidden",origin="https://attacker.invalid")
        self.error(ch,403,"forbidden",{"path":"x"},origin="https://attacker.invalid")
        self.assertIn(self.raw(ch,{"path":"x"},csrf=False)["status"],[400,403])
        self.error(ch,400,"invalid_request",literal='{"path":"a","path":"b"}')
        self.error(ch,400,"invalid_request",{"path":"a","actor":"spoof"})
        self.error(posts,501,"unsupported_feature",{"channel":"x","text":"hey","attachments":[]})
        for path in ["abc","def","foo/bar"]:self.req(ch,{"path":path})
        first=self.req(ch+"?limit=1");cursor=first["next"];self.assertTrue(cursor)
        self.assertEqual(first["channels"][0]["path"],"abc")
        self.assertEqual(self.req(ch+"?limit=1&after="+quote(cursor))["channels"][0]["path"],"def")
        self.error(ch+"?prefix=foo%2F&after="+quote(cursor),400,"invalid_cursor")
        self.error(ch+"?limit=1&limit=2",400,"invalid_request")
        self.error(ch+"?after=bad",400,"invalid_cursor")
        self.error(self.route("/threads?channel=abc&text=needle"),501,"unsupported_feature")
        self.error(self.route("/threads"),501,"unsupported_feature")
        # Absent and real foreign workspaces are indistinguishable, including
        # where D1 cannot sample a workspace clock for the absent workspace.
        self.sql("INSERT INTO workspaces VALUES('foreign','foreign','Foreign',0)")
        self.sql("INSERT INTO stream_heads(workspace_id) VALUES('foreign')")
        self.error("/workspaces/foreign/channels",404,"not_found")
        self.error("/workspaces/nonexistent/channels",404,"not_found")
        # logout invalidates previous session; no page replay using old cookie.
        # H2 logout requires no body; revoke directly in this disposable DB instead.
        self.sql("UPDATE credentials SET revoked_ms=1 WHERE kind='browser-session'")
        self.assertEqual(self.raw(ch)["status"],401)
if __name__=="__main__":unittest.main()
