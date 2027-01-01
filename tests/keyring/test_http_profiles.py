#!/usr/bin/env python3
"""Actual native workspace HTTP profile identity: browser cookie and PAT bearer
headers, RFC 8941 avatar parsing, inheritance, invalid headers, and mixed-auth
rejection. Disposable SQLite fixture only."""
import importlib.util,json,os,sys,unittest
from pathlib import Path

argv=sys.argv.copy()
root=Path(__file__).resolve().parents[2]
os.environ.setdefault("A5_HELPER",str(root/"src/auth/mcp/helper.py"))
_spec=importlib.util.spec_from_file_location("a5_http_fixture",root/"tests/a5/http/test_native.py")
a5=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(a5)
ORIGIN=a5.ORIGIN;CURSOR=a5.CURSOR

class ProfileHttp(a5.HttpOAuth):
    def browser_post(self,path,body,extra=""):
        headers=extra+f"X-Board-CSRF: {self.csrf}\r\n"
        return self.request(path,method="POST",body=json.dumps(body),origin=ORIGIN,ctype="application/json",extra=headers)
    def browser_get(self,path,extra=""):
        return self.request(path,method="GET",origin=ORIGIN,extra=extra)
    def raw_http(self,method,target,headers="",body=""):
        return self.call("http",method=method,target=target,headers=headers,body=body)
    def bearer(self,token,method,target,body=None,extra=""):
        headers=f"Authorization: Bearer {token}\r\n"
        payload=""
        if body is not None:
            headers+="Content-Type: application/json\r\n"
            payload=json.dumps(body)
        return self.raw_http(method,target,headers+extra,payload)
    def profile_rows(self):
        return self.sql("SELECT actor_id,principal_id FROM workspace_profiles WHERE workspace_id=? ORDER BY actor_id",(self.ws,))
    def actor(self,actor):
        rows=self.sql("SELECT handle,display_name,avatar,kind,active FROM actors WHERE actor_id=?",(actor,))
        return rows[0] if rows else None

    def test_browser_header_avatar_inheritance_and_errors(self):
        root_actor,root_handle=self.sql("SELECT actor_id,handle FROM actors WHERE user_id=?",(self.uid,))[0]
        base="/workspaces/"+self.ws
        av="https://example.com/reviewer.png"
        hdr=f'x-board-profile: Reviewer;avatar="{av}"\r\n'
        # A read names the profile but does not introduce an actor row.
        self.assertEqual(self.browser_get(base+"/channels",hdr)["status"],200)
        self.assertEqual(self.profile_rows(),[])
        # First browser write introduces the actor and attributes message views.
        r=self.browser_post(base+"/messages",{"channel":"general","text":"reviewer post"},hdr)
        self.assertIn(r["status"],(200,201),r["body"][:200])
        message=self.json_response(r,r["status"])["message"]
        alpha=root_actor+"+reviewer"
        self.assertEqual(message["by"]["actor"],alpha)
        self.assertEqual(message["by"]["profile"],"reviewer")
        self.assertEqual(message["author"]["id"],alpha)
        self.assertEqual(message["author"]["kind"],"agent")
        self.assertEqual(message["author"]["handle"],root_handle+"/reviewer")
        self.assertEqual(message["author"]["name"],"Reviewer")
        self.assertEqual(message["author"]["avatar"],av)
        self.assertEqual(self.profile_rows(),[(alpha,root_actor)])
        self.assertEqual(self.actor(alpha),(root_handle+"/reviewer","Reviewer",av,"agent",True))
        # Reading back the stored message keeps the same profile projection.
        got=self.json_response(self.browser_get(base+"/messages/"+message["id"]),200)["message"]
        self.assertEqual(got["by"],message["by"])
        self.assertEqual(got["author"]["avatar"],av)
        # Nested profile inherits nearest ancestor avatar and meets parent row.
        child=root_actor+"+reviewer/session-1"
        r=self.browser_post(base+"/messages",{"channel":"general","text":"child post"},'x-board-profile: Reviewer/session-1\r\n')
        self.assertIn(r["status"],(200,201),r["body"][:200])
        cm=self.json_response(r,r["status"])["message"]
        self.assertEqual(cm["author"]["id"],child)
        self.assertEqual(cm["author"]["handle"],root_handle+"/reviewer/session-1")
        self.assertEqual(cm["author"]["name"],"Reviewer")
        self.assertEqual(cm["author"]["avatar"],av)
        self.assertEqual(self.actor(child),(root_handle+"/reviewer/session-1","Reviewer",av,"agent",True))
        self.assertEqual(self.actor(alpha),(root_handle+"/reviewer","Reviewer",av,"agent",True))
        self.assertEqual(sorted(x[0] for x in self.profile_rows()),sorted([alpha,child]))
        # Case-insensitive spelling is the same actor; no duplicate row.
        r=self.browser_post(base+"/messages",{"channel":"general","text":"upper spelling"},'x-board-profile: REVIEWER\r\n')
        self.assertIn(r["status"],(200,201),r["body"][:200])
        up=self.json_response(r,r["status"])["message"]
        self.assertEqual(up["by"]["actor"],alpha)
        self.assertEqual(up["by"]["profile"],"reviewer")
        self.assertEqual(self.sql("SELECT count(*) FROM actors WHERE actor_id LIKE ?",(root_actor+"+%",)),[(2,)])
        # Localhost HTTP avatars are allowed by the shared header parser.
        r=self.browser_get(base+"/channels",'x-board-profile: Reviewer;avatar="http://localhost:3000/a.png"\r\n')
        self.assertEqual(r["status"],200,r["body"][:120])
        # Invalid profile/scope headers fail before dispatch with stable codes.
        for bad in ['bad name','Reviewer;avatar="http://evil.example/a.png"','Reviewer;avatar=yes','Reviewer extra','1bad','Reviewer/','_bad']:
            r=self.browser_get(base+"/channels",f"x-board-profile: {bad}\r\n")
            self.assertEqual(r["status"],400,(bad,r["status"],r["body"][:120]))
            self.assertEqual(json.loads(r["body"])["error"]["code"],"invalid_profile",bad)
        # Duplicate x-board-profile is refused, not first/last wins.
        cookie="Cookie: "+"; ".join(k+"="+v for k,v in self.cookies.items())+"\r\n"
        dup=self.raw_http("GET",base+"/channels",cookie+"x-board-profile: one\r\nx-board-profile: two\r\n")
        self.assertEqual(dup["status"],400,dup["body"][:120])
        r=self.browser_get(base+"/channels","x-board-scope: * = read\r\n")
        self.assertEqual(r["status"],400);self.assertEqual(json.loads(r["body"])["error"]["code"],"invalid_scope")
        r=self.browser_get(base+"/channels","x-board-can: not a can\r\n")
        self.assertEqual(r["status"],400);self.assertEqual(json.loads(r["body"])["error"]["code"],"invalid_scope")

    def test_pat_bearer_profile_and_mixed_auth(self):
        root_actor,root_handle=self.sql("SELECT actor_id,handle FROM actors WHERE user_id=?",(self.uid,))[0]
        base="/workspaces/"+self.ws
        made=self.json_response(self.post_json("/api/tokens/issue",{"workspaceId":self.ws,"name":"profile-pat","access":"full","days":1}),201)
        token=made["token"]
        self.assertTrue(token.startswith("pbt_"))
        # Bearer GET with a profile header is authorized without a browser cookie.
        av="https://example.com/pat.png"
        r=self.bearer(token,"GET",base+"/channels",extra=f'x-board-profile: Pat;avatar="{av}"\r\n')
        self.assertEqual(r["status"],200,r["body"][:120])
        self.assertEqual(self.profile_rows(),[])
        r=self.bearer(token,"POST",base+"/messages",{"channel":"general","text":"pat post"},f'x-board-profile: Pat;avatar="{av}"\r\n')
        self.assertIn(r["status"],(200,201),r["body"][:200])
        msg=json.loads(r["body"])["message"]
        pat=root_actor+"+pat"
        self.assertEqual(msg["by"]["actor"],pat)
        self.assertEqual(msg["by"]["profile"],"pat")
        self.assertEqual(msg["author"]["id"],pat)
        self.assertEqual(msg["author"]["handle"],root_handle+"/pat")
        self.assertEqual(msg["author"]["name"],"Pat")
        self.assertEqual(msg["author"]["avatar"],av)
        self.assertEqual(self.profile_rows(),[(pat,root_actor)])
        # Bearer invalid headers/scope and wrong token fail closed.
        r=self.bearer(token,"GET",base+"/channels",extra="x-board-profile: not a name\r\n")
        self.assertEqual(r["status"],400);self.assertEqual(json.loads(r["body"])["error"]["code"],"invalid_profile")
        r=self.bearer(token,"GET",base+"/channels",extra="x-board-scope: whatever\r\n")
        self.assertEqual(r["status"],400);self.assertEqual(json.loads(r["body"])["error"]["code"],"invalid_scope")
        self.assertEqual(self.bearer("pbt_"+"A"*43,"GET",base+"/channels")["status"],401)
        # Bearer beside a browser cookie is rejected before any authority use.
        cookie="Cookie: "+"; ".join(k+"="+v for k,v in self.cookies.items())+"\r\n"
        r=self.raw_http("GET",base+"/channels",f"Authorization: Bearer {token}\r\n"+cookie)
        self.assertEqual(r["status"],403)
        # Cookie-only requests remain unchanged.
        self.assertEqual(self.browser_get(base+"/channels")["status"],200)

    def test_denied_and_invalid_writes_leave_no_profile(self):
        root_actor,root_handle=self.sql("SELECT actor_id,handle FROM actors WHERE user_id=?",(self.uid,))[0]
        base="/workspaces/"+self.ws
        # Failing channel authorization happens inside the write transaction.
        r=self.browser_post(base+"/messages",{"channel":"../bad","text":"no"},'x-board-profile: Denied/Child\r\n')
        self.assertEqual(r["status"],400,r["body"][:120])
        self.assertEqual(self.profile_rows(),[])
        for actor in [root_actor+"+denied",root_actor+"+denied/child"]:
            self.assertIsNone(self.actor(actor))
        # A read-only PAT denial also rolls the profile and ancestors back.
        made=self.json_response(self.post_json("/api/tokens/issue",{"workspaceId":self.ws,"name":"profile-ro","access":"read","days":1}),201)
        r=self.bearer(made["token"],"POST",base+"/messages",{"channel":"general","text":"no"},'x-board-profile: Denied2/Run\r\n')
        self.assertEqual(r["status"],403,r["body"][:120])
        self.assertEqual(self.profile_rows(),[])
        for actor in [root_actor+"+denied2",root_actor+"+denied2/run"]:
            self.assertIsNone(self.actor(actor))
        # Missing CSRF never reaches profile handling or writes.
        r=self.request(base+"/messages",method="POST",body=json.dumps({"channel":"general","text":"no"}),origin=ORIGIN,ctype="application/json",extra="x-board-profile: Denied3\r\n")
        self.assertIn(r["status"],(400,403))
        self.assertEqual(self.profile_rows(),[])
        self.assertIsNone(self.actor(root_actor+"+denied3"))
        self.assertEqual(self.sql("SELECT count(*) FROM messages")[0][0],0)

if __name__=="__main__":
    names=[n for n in ProfileHttp.__dict__ if n.startswith("test_")]
    tests=unittest.TestSuite(ProfileHttp(n) for n in sorted(names))
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
