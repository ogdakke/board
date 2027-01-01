"""Existing actual signed H1/H2 route tests on native D2 TLS libpq; no service mock."""
import argparse
import base64
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlencode, urlsplit

parser=argparse.ArgumentParser()
parser.add_argument("--binary",required=True)
parser.add_argument("--helper",required=True)
parser.add_argument("--python",required=True)
parser.add_argument("--pg-native",required=True)
args=parser.parse_args()
root=Path(__file__).resolve().parents[2]

# Existing H1 test file sets argv on import; reuse exactly its H1 assertions.
sys.argv=[sys.argv[0],args.binary,args.helper,args.python]
spec=importlib.util.spec_from_file_location("d2_h1",root/"tests/h1/test_native.py")
h1=importlib.util.module_from_spec(spec);spec.loader.exec_module(h1)
sys.path.insert(0,str(root/"tests/d2"))
from fixture import cluster
import psycopg

CFG=h1.CONFIG; ORIGIN=h1.ORIGIN
CURSOR=base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode().rstrip("=")

class NativePgH1(h1.H1):
    def setUp(self):
        mgr=cluster(args.pg_native)
        self.pg,self.datadir=mgr.__enter__()
        self.addCleanup(mgr.__exit__,None,None,None)
        self.cookies={};self.csrf=None
        self.assertEqual(self.call("init")["status"],200)
        # A first visitor cannot obtain an account by proving a Google identity.
        self.csrf=self.req("/api/session",auth=False)["csrf"]
        login=self.req("/auth/google/start",{"enrollment":"existing"})
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        cb=self.raw("/auth/google/callback?"+urlencode({"state":state,"code":"intruder"}),origin=None)
        self.assertEqual(cb["status"],303)
        self.assertIn("Location: /board/sign-in?login=failed",cb["headers"])
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM workspaces"),[(0,)])
        self.proof=self.call("seed")["body"]
        self.csrf=self.req("/api/session")["csrf"]
        login=self.req("/auth/google/start",{"enrollment":"bootstrap","token":self.proof})
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        callback=self.raw("/auth/google/callback?"+urlencode({"state":state,"code":"owner"}),origin=None)
        self.assertEqual(callback["status"],303)
        self.assertIn("Location: /board/workspaces",callback["headers"])
        me=self.req("/api/session")
        self.assertEqual(me["state"],"signedIn")
        self.csrf=me["csrf"];self.ws=me["workspaces"][0]["id"];self.base=me["workspaces"][0]["apiBase"]
    def call(self,action="http",**kwargs):
        p=subprocess.run([args.binary,"unused-pg",args.python,args.helper],
            input=json.dumps({"config":CFG,"cursor_key":CURSOR,"action":action,"pg":self.pg,**kwargs}),
            capture_output=True,text=True,timeout=70)
        self.assertEqual(p.returncode,0,"native PG process failed: "+str(p.returncode))
        for secret in [CFG["clientSecret"],CFG["sessionKey"],self.pg["password"]]:
            self.assertNotIn(secret,p.stdout+p.stderr)
        return json.loads(p.stdout)
    def sql(self,statement,params=()):
        c=self.pg
        with psycopg.connect(host=c["host"],hostaddr=c["hostaddr"],port=c["port"],dbname=c["database"],
            user=c["user"],password=c["password"],sslmode="verify-full",sslrootcert=c["ca"],
            channel_binding="require",connect_timeout=3,autocommit=True) as db:
            self.assertEqual(Path(db.execute("SHOW data_directory").fetchone()[0]).resolve(),self.datadir.resolve())
            # Existing SQLite observer-only fixture inserts an active fake agent
            # with integer 1; equivalent PostgreSQL schema uses native BOOLEAN.
            if statement=="INSERT INTO actors VALUES('agent-only','agent',NULL,'a-agent','Fake agent',NULL,1)":
                statement=statement[:-2]+"TRUE)"
            r=db.execute(statement.replace("?","%s"),params)
            return r.fetchall() if r.description else []
    def test_native_first_post_and_replay(self):
        super().test_native_first_post_and_replay()
        seq=self.sql("SELECT seq FROM events WHERE workspace_id=? ORDER BY seq",(self.ws,))
        self.assertEqual([x[0] for x in seq],list(range(1,len(seq)+1)))
        self.assertEqual(self.sql("SELECT last_seq FROM stream_heads WHERE workspace_id=?",(self.ws,)),[(len(seq),)])
        self.assertGreater(len(seq),3)
        # Actual GIN projection maintained with message creation/edit/delete;
        # observer only, production search handler isn't registered here.
        self.assertEqual(self.sql("SELECT count(*) FROM messages m JOIN search_documents d ON m.workspace_id=d.workspace_id AND m.message_id=d.message_id WHERE m.workspace_id=? AND m.deleted",(self.ws,)),[(0,)])
    def test_invite_target_and_replay(self):
        r=self.raw("/api/invitations/issue",{"workspaceId":self.ws,"role":"member","email":"member@example.invalid"})
        self.assertEqual(r["status"],201)
        token=json.loads(r["body"])["token"]
        self.cookies={};self.csrf=None
        def try_invite(code):
            self.csrf=self.req("/api/session")["csrf"]
            login=self.req("/auth/google/start",{"enrollment":"invite","workspaceId":self.ws,"token":token})
            state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
            r=self.raw("/auth/google/callback?"+urlencode({"state":state,"code":code}),origin=None)
            self.assertEqual(r["status"],303)
            return r["headers"]
        self.assertIn("Location: /board/sign-in?login=failed",try_invite("intruder"))
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(1,)])
        self.assertIn("Location: /board/workspaces",try_invite("member"))
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(2,)])
        self.cookies={};self.csrf=None
        self.assertIn("Location: /board/sign-in?login=failed",try_invite("member"))
        self.assertEqual(self.sql("SELECT count(*) FROM users"),[(2,)])

    def test_mention_global_visibility_barrier(self):
        channels=self.route("/channels");posts=self.route("/messages")
        self.req(channels,{"path":"general"})
        owner_cookie=self.cookies.copy();owner_csrf=self.csrf
        r=self.raw("/api/invitations/issue",{"workspaceId":self.ws,"role":"member","email":"member@example.invalid"})
        self.assertEqual(r["status"],201)
        token=json.loads(r["body"])["token"]
        self.cookies={};self.csrf=None
        self.csrf=self.req("/api/session")["csrf"]
        login=self.req("/auth/google/start",{"enrollment":"invite","workspaceId":self.ws,"token":token})
        state=parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        self.assertIn("Location: /board/workspaces",self.raw("/auth/google/callback?"+urlencode({"state":state,"code":"member"}),origin=None)["headers"])
        member=self.req("/api/session")["actor"]["id"]
        self.sql("UPDATE actors SET handle='bob' WHERE actor_id=?",(member,))
        self.cookies=owner_cookie;self.csrf=owner_csrf
        # Fixture-only deterministic barrier in actual production mention INSERT.
        # The production handler must already hold the global identity read
        # lock by this point, before touching the workspace or recipient rows.
        self.sql("""CREATE FUNCTION d2_hold_mention() RETURNS trigger LANGUAGE plpgsql AS $$
          BEGIN PERFORM pg_sleep(1.8); RETURN NEW; END $$""")
        self.sql("CREATE TRIGGER d2_hold_mention BEFORE INSERT ON mentions FOR EACH ROW EXECUTE FUNCTION d2_hold_mention()")
        with ThreadPoolExecutor(1) as pool:
            pending=pool.submit(self.raw,posts,{"channel":"general","text":"Hey @bob","id":"barrier"})
            deadline=time.monotonic()+7
            while time.monotonic()<deadline:
                if self.sql("SELECT count(*) FROM pg_stat_activity WHERE application_name='board' AND wait_event='PgSleep'")[0][0]>0:break
                if pending.done():self.fail("native mention did not reach actual trigger barrier")
                time.sleep(.025)
            else:self.fail("native mention trigger did not start")
            c=self.pg
            with psycopg.connect(host=c["host"],hostaddr=c["hostaddr"],port=c["port"],dbname=c["database"],
                user=c["user"],password=c["password"],sslmode="verify-full",sslrootcert=c["ca"],
                channel_binding="require",connect_timeout=3,autocommit=True) as db:
                self.assertEqual(Path(db.execute("SHOW data_directory").fetchone()[0]).resolve(),self.datadir.resolve())
                db.execute("SET lock_timeout='200ms'")
                # All genuine A2 global writers acquire this exact lock before
                # mutating identity. Independent observer proves it conflicts
                # with the actual native mention's shared admission barrier.
                with self.assertRaises(psycopg.errors.LockNotAvailable):
                    db.execute("SELECT singleton FROM auth_clock WHERE singleton=1 FOR UPDATE")
            r=pending.result(timeout=10)
        self.assertEqual(r["status"],201,r["body"])
        self.assertEqual(self.sql("SELECT count(*) FROM mentions"),[(1,)])
        self.assertEqual(self.sql("SELECT count(*) FROM inbox WHERE actor_id=?",(member,)),[(1,)])
        self.assertEqual(self.sql("SELECT singleton FROM auth_clock WHERE singleton=1 FOR UPDATE"),[(1,)])
        self.sql("DROP TRIGGER d2_hold_mention ON mentions")
        self.sql("DROP FUNCTION d2_hold_mention()")

    def test_pg_task_claim_race_and_definitive_expiry(self):
        channels=self.route("/channels");tasks=self.route("/tasks")
        self.req(channels,{"path":"race"})
        task=self.req(tasks,{"channel":"race","text":"four contenders"})["task"]
        id=task["id"]
        claim=tasks+"/"+id+"/claim"
        with ThreadPoolExecutor(4) as pool:
            replies=list(pool.map(lambda _ : self.raw(claim,{"lease":3600}),range(4)))
        self.assertEqual(sorted(r["status"] for r in replies),[200,409,409,409])
        proof=json.loads(next(r["body"] for r in replies if r["status"]==200))["claim"]
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE subject_id=? AND kind='task.claimed'",(id,)),[(1,)])
        self.sql("UPDATE tasks SET claim_until_ms=(SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?) WHERE root_message_id=?",(self.ws,id))
        ep={"epoch":proof["epoch"],"token":proof["token"]}
        self.sql("CREATE TABLE task_expiry_parent(id INTEGER PRIMARY KEY)")
        self.sql("CREATE TABLE task_expiry_failure(parent_id INTEGER REFERENCES task_expiry_parent DEFERRABLE INITIALLY DEFERRED)")
        self.sql("""CREATE FUNCTION fail_expiry_commit() RETURNS trigger LANGUAGE plpgsql AS $$
          BEGIN IF NEW.kind='task.expired' THEN INSERT INTO task_expiry_failure VALUES(1); END IF; RETURN NEW; END $$""")
        self.sql("CREATE TRIGGER fail_expiry_commit AFTER INSERT ON events FOR EACH ROW EXECUTE FUNCTION fail_expiry_commit()")
        self.error(tasks+"/"+id+"/renew",503,"unavailable",{**ep,"lease":30})
        self.assertEqual(self.sql("SELECT state,epoch FROM tasks WHERE root_message_id=?",(id,)),[("claimed",proof["epoch"])])
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE subject_id=? AND kind='task.expired'",(id,)),[(0,)])
        self.sql("DROP TRIGGER fail_expiry_commit ON events")
        self.error(tasks+"/"+id+"/complete",409,"claim_lost",ep)
        self.assertEqual(self.sql("SELECT state,epoch,claim_token_digest FROM tasks WHERE root_message_id=?",(id,)),[("ready",proof["epoch"],None)])
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE subject_id=? AND kind='task.expired'",(id,)),[(1,)])
        newer=self.req(claim,{})["claim"]
        self.assertEqual(newer["epoch"],proof["epoch"]+1)
        self.error(tasks+"/"+id+"/complete",409,"claim_lost",ep)
        self.req(tasks+"/"+id+"/complete",{"epoch":newer["epoch"],"token":newer["token"]})
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE subject_id=? AND kind='task.expired'",(id,)),[(1,)])

    def test_actual_logout_and_concurrent_post(self):
        ch=self.route("/channels");posts=self.route("/messages")
        self.req(ch,{"path":"race"})
        cookie="; ".join(k+"="+v for k,v in self.cookies.items())
        headers=f"Origin: {ORIGIN}\r\nCookie: {cookie}\r\nX-Board-CSRF: {self.csrf}\r\n"
        def logout():
            return self.call(method="POST",target="/auth/logout",headers=headers,body="")
        def post():
            return self.raw(posts,{"channel":"race","text":"concurrent","id":"race-key"})
        with ThreadPoolExecutor(2) as pool:
            l=pool.submit(logout);p=pool.submit(post)
            logout_result=l.result();post_result=p.result()
        self.assertEqual(logout_result["status"],204,logout_result["body"])
        self.assertIn(post_result["status"],[201,401],post_result["body"])
        self.error(posts,401,"unauthorized",{"channel":"race","text":"post after logout"})
        self.assertEqual(self.raw(ch)["status"],401)
        m=self.sql("SELECT count(*) FROM messages WHERE workspace_id=?",(self.ws,))[0][0]
        self.assertEqual(m,1 if post_result["status"]==201 else 0)
        e=self.sql("SELECT count(*) FROM events WHERE workspace_id=?",(self.ws,))[0][0]
        self.assertEqual(e,m)
        self.assertEqual(self.sql("SELECT count(*) FROM credentials WHERE kind='browser-session' AND revoked_ms IS NOT NULL"),[(1,)])

if __name__=="__main__":
    # Do not silently include new H1 lanes not part of this PG producer slice.
    # SQLite's complete upstream H1 test module runs independently.
    methods=["test_native_first_post_and_replay","test_membership_visibility_and_actor_bound_cursor",
             "test_strict_scope_and_cursor","test_actor_autocomplete_reactions_and_mentions","test_invite_target_and_replay","test_mention_global_visibility_barrier","test_actual_logout_and_concurrent_post",
             "test_native_task_routes_projection_and_fencing","test_pg_task_claim_race_and_definitive_expiry"]
    suite=unittest.TestSuite(NativePgH1(name) for name in methods)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
