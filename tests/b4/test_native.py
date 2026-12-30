"""Real signed A2, A3, B1/B4/D1/E1 native SQLite subprocess fixtures."""
import concurrent.futures
import importlib.util
import json
import os
import pathlib
import secrets
import sys
import time
import unittest

path = pathlib.Path(__file__).resolve().parents[1] / "a2" / "test_native.py"
spec = importlib.util.spec_from_file_location("a2_fixture", path)
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

class NativeTasks(fixture.NativeAccounts):
    def setUp(self):
        super().setUp()
        if os.getenv("B4_TEST_CLOCK") == "1":
            self.sql("CREATE TABLE fixture_workspace_clock(singleton INTEGER PRIMARY KEY CHECK(singleton=1),sample_ms INTEGER NOT NULL,cas_ms INTEGER NOT NULL)")

    def clock(self, sample, cas_sample=None):
        self.sql("INSERT INTO fixture_workspace_clock VALUES(1,?,?) ON CONFLICT(singleton) DO UPDATE SET sample_ms=excluded.sample_ms,cas_ms=excluded.cas_ms",(sample,sample if cas_sample is None else cas_sample))

    def req(self, action, p, ws, **kw):
        return self.call(action, session=p["token"],csrf=p["csrf"],origin=fixture.ORIGIN,workspace=ws,**kw)

    def setup_board(self):
        owner,ws=self.bootstrap()
        inv=self.invite(owner,ws,email="member@example.invalid")
        member=self.assert_ok(self.finish(self.begin("invite",inv["token"],ws),"member"))
        ch=self.assert_ok(self.req("create_channel",owner,ws,path="general"))["channel_id"]
        other=self.assert_ok(self.req("create_channel",owner,ws,path="other"))["channel_id"]
        return owner,member,ws,ch,other

    def create(self,p,ws,**kw):
        return self.assert_ok(self.req("task_create",p,ws,path=kw.pop("path","general"),text=kw.pop("text","task"),**kw))["task"]

    def proof(self,p,ws,id,**kw):
        return self.assert_ok(self.req("claim",p,ws,id=id,**kw))["claim"]

    def work(self,action,p,ws,proof,**kw):
        return self.req(action,p,ws,id=proof["task"]["id"],epoch=proof["epoch"],claim_token=proof["token"],**kw)

    def test_dependency_idempotency_atomic_readiness(self):
        owner,member,ws,_,_=self.setup_board()
        first=self.create(owner,ws,key="first")
        repeated=self.assert_ok(self.req("task_create",owner,ws,path="general",text="task",key="first"))
        self.assertTrue(repeated["replayed"])
        self.assertEqual(repeated["task"]["id"],first["id"])
        self.assert_error(self.req("post",owner,ws,path="general",text="task",key="first"),"DUPLICATE_ID")
        second=self.create(owner,ws,needs_ids=[first["id"]])
        self.assertEqual(second["state"],"waiting")
        self.assertEqual(self.sql("SELECT unread_task FROM inbox WHERE item_id=?",(second["id"],)),[])
        self.assert_error(self.req("needs",owner,ws,id=first["id"],needs_ids=[second["id"]]),"INVALID_NEEDS")
        self.assert_error(self.req("claim",member,ws,id=second["id"]),"TASK_WAITING")
        self.assert_error(self.req("needs",member,ws,id=second["id"],needs_ids=[]),"FORBIDDEN")
        proof=self.proof(member,ws,first["id"])
        self.sql("CREATE TRIGGER reject_ready BEFORE INSERT ON events WHEN NEW.kind='task.ready' BEGIN SELECT RAISE(ABORT,'fixture'); END")
        self.assert_error(self.work("complete",member,ws,proof,result="done"),"AUTH_UNAVAILABLE")
        self.assertEqual(self.assert_ok(self.req("task_read",owner,ws,id=first["id"]))["task"]["state"],"claimed")
        self.assertEqual(self.assert_ok(self.req("task_read",owner,ws,id=second["id"]))["task"]["state"],"waiting")
        self.sql("DROP TRIGGER reject_ready")
        result=self.assert_ok(self.work("complete",member,ws,proof,result="done"))["task"]
        self.assertEqual(result["state"],"completed")
        self.assertEqual(result["result"],"done")
        ready=self.assert_ok(self.req("task_read",member,ws,id=second["id"]))["task"]
        self.assertEqual(ready["state"],"ready")
        self.assertEqual(self.sql("SELECT actor_id,unread_task FROM inbox WHERE item_id=?",(second["id"],)),[(owner["actor"],"ready")])
        self.assertEqual(self.sql("SELECT kind,subject_id,data_json FROM events WHERE kind IN ('task.completed','task.ready') ORDER BY seq"),[("task.completed",first["id"],json.dumps({"state":"completed","version":3},separators=(",",":"))),("task.ready",second["id"],json.dumps({"state":"ready","version":2},separators=(",",":")))])
        self.assertEqual(self.sql("SELECT value FROM labels WHERE key='board.task' AND message_id=?",(second["id"],)),[("ready",)])
        raw=json.dumps(ready)
        self.assertNotIn(proof["token"],raw)
        self.assertNotIn("digest",raw)
        self.assertNotIn("credential",raw)

    def test_real_claim_race_nonshortening_exact_expiry_fence(self):
        owner,member,ws,_,_=self.setup_board()
        root=self.create(owner,ws)
        with concurrent.futures.ThreadPoolExecutor(4) as ex:
            results=list(ex.map(lambda i:self.req("claim",member if i%2 else owner,ws,id=root["id"],lease_ms=3600000),range(4)))
        wins=[(i,r) for i,r in enumerate(results) if r["error"] is None]
        self.assertEqual(len(wins),1,results)
        i,r=wins[0]; proof=r["claim"]; holder=member if i%2 else owner; other=owner if i%2 else member
        self.assertEqual(sum(r["error"]=="TASK_CLAIMED" for r in results),3)
        repeated=self.proof(holder,ws,root["id"],claim_token=proof["token"],lease_ms=30000)
        self.assertEqual(repeated["epoch"],proof["epoch"])
        until=proof["task"]["claim"]["until_ms"]
        renewed=self.assert_ok(self.work("renew",holder,ws,proof,lease_ms=30000))["task"]
        self.assertEqual(renewed["claim"]["until_ms"],until)
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE kind='task.renewed'"),[(0,)])
        self.assert_error(self.work("complete",other,ws,proof),"CLAIM_LOST")
        self.assert_error(self.req("renew",holder,ws,id=root["id"],epoch=proof["epoch"],claim_token=secrets.token_urlsafe(32),lease_ms=30000),"CLAIM_LOST")
        # Set the exact persisted authoritative workspace clock at expiry to
        # exercise the <= boundary without waiting an hour.
        self.sql("UPDATE tasks SET claim_until_ms=(SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?) WHERE root_message_id=?",(ws,root["id"]))
        self.assert_error(self.work("renew",holder,ws,proof,lease_ms=3600000),"CLAIM_LOST")
        newer=self.proof(other,ws,root["id"])
        self.assertEqual(newer["epoch"],proof["epoch"]+1)
        self.assert_error(self.work("complete",holder,ws,proof),"CLAIM_LOST")
        self.assertEqual(self.assert_ok(self.work("release",other,ws,newer))["task"]["state"],"ready")
        self.assertEqual(self.sql("SELECT kind FROM events WHERE kind LIKE 'task.%' ORDER BY seq"),[("task.created",),("task.claimed",),("task.expired",),("task.claimed",),("task.released",)])

    def test_delegated_grant_scope_and_root_hooks(self):
        owner,member,ws,ch,other=self.setup_board()
        self.sql("INSERT INTO actors VALUES('agent-a','agent',NULL,'agent-a','agent-a',NULL,1)")
        scopes=["board:read","task:read","task:work"]
        grant=self.assert_ok(self.req("grant",owner,ws,agent="agent-a",owner=owner["user"],scopes=scopes,channels=[ch]))["grant_id"]
        token=self.assert_ok(self.req("issue",owner,ws,grant=grant,scopes=scopes))["token"]
        root=self.create(owner,ws,assigned="agent-a")
        other_task=self.create(owner,ws,path="other")
        self.assert_error(self.call("agent_claim",workspace=ws,access=token,id=other_task["id"]),"NOT_FOUND")
        proof=self.assert_ok(self.call("agent_claim",workspace=ws,access=token,id=root["id"]))["claim"]
        self.assertEqual(proof["task"]["claim"]["actor"],"agent-a")
        self.assert_ok(self.req("revoke_grant",owner,ws,grant=grant))
        self.assert_error(self.call("agent_complete",workspace=ws,access=token,id=root["id"],epoch=proof["epoch"],claim_token=proof["token"]),"REVOKED_CREDENTIAL")
        self.assert_ok(self.req("delete",owner,ws,id=root["id"],revision=1))
        self.assertEqual(self.sql("SELECT state,claim_token_digest FROM tasks WHERE root_message_id=?",(root["id"],)),[("canceled",None)])
        # Admin edit of a member's open task blocks it and fences its lease.
        mine=self.create(member,ws)
        old=self.proof(member,ws,mine["id"])
        self.assert_ok(self.req("edit",owner,ws,id=mine["id"],text="admin edit",revision=1))
        task=self.assert_ok(self.req("task_read",member,ws,id=mine["id"]))["task"]
        self.assertEqual((task["state"],task["blocked"]),("blocked","edited"))
        self.assert_error(self.work("complete",member,ws,old),"CLAIM_LOST")
        msg=self.assert_ok(self.req("get_message",member,ws,id=mine["id"]))["message"]
        self.assertEqual(msg["task"]["state"],"blocked")

    @unittest.skipUnless(os.getenv("B4_TEST_CLOCK")=="1","requires isolated workspace clock fixture")
    def test_definitive_expiry_never_revives_after_backwards_sample(self):
        owner,member,ws,_,_=self.setup_board()
        root=self.create(owner,ws)
        proof=self.proof(member,ws,root["id"],lease_ms=30000)
        until=proof["task"]["claim"]["until_ms"]
        before=self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,))[0][0]
        self.assertLess(before,until)
        self.clock(until)
        # Exact epoch but wrong token and wrong actor cannot expire another claim.
        self.assert_error(self.req("renew",member,ws,id=root["id"],epoch=proof["epoch"],claim_token=secrets.token_urlsafe(32),lease_ms=30000),"CLAIM_LOST")
        self.assert_error(self.work("complete",owner,ws,proof),"CLAIM_LOST")
        self.assert_error(self.work("renew",member,ws,proof,lease_ms=1),"INVALID_REQUEST")
        self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(root["id"],)),[("claimed",)])
        self.assertEqual(self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,)),[(before,)])
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE kind='task.expired'"),[(0,)])
        # Forced statement failure MUST NOT expose definitive claim_lost or
        # partially commit a clock floor, state, projection or event.
        self.sql("CREATE TRIGGER reject_expiry BEFORE INSERT ON events WHEN NEW.kind='task.expired' BEGIN SELECT RAISE(ABORT,'fixture'); END")
        self.assert_error(self.work("complete",member,ws,proof),"AUTH_UNAVAILABLE")
        self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(root["id"],)),[("claimed",)])
        self.assertEqual(self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,)),[(before,)])
        self.sql("DROP TRIGGER reject_expiry")
        # Deferred FK fails only at native COMMIT. Driver's conservative
        # uncertainty classification must survive to the outward boundary.
        self.sql("CREATE TABLE fixture_parent(id INTEGER PRIMARY KEY)")
        self.sql("CREATE TABLE fixture_fail(parent_id INTEGER REFERENCES fixture_parent(id) DEFERRABLE INITIALLY DEFERRED)")
        self.sql("CREATE TRIGGER fail_expiry_commit AFTER INSERT ON events WHEN NEW.kind='task.expired' BEGIN INSERT INTO fixture_fail VALUES(1); END")
        self.assert_error(self.work("renew",member,ws,proof,lease_ms=30000),"COMMIT_UNKNOWN")
        self.assertEqual(self.sql("SELECT state FROM tasks WHERE root_message_id=?",(root["id"],)),[("claimed",)])
        self.assertEqual(self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,)),[(before,)])
        self.sql("DROP TRIGGER fail_expiry_commit")
        # Known-committed definitive denial persists expiry and floor.
        self.assert_error(self.work("complete",member,ws,proof),"CLAIM_LOST")
        self.assertEqual(self.sql("SELECT state,epoch,claim_token_digest FROM tasks WHERE root_message_id=?",(root["id"],)),[("ready",proof["epoch"],None)])
        self.assertEqual(self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,)),[(until,)])
        self.clock(before)
        self.assert_error(self.work("renew",member,ws,proof,lease_ms=3600000),"CLAIM_LOST")
        self.assert_error(self.work("complete",member,ws,proof),"CLAIM_LOST")
        self.assert_ok(self.req("fixture_expire_due",owner,ws))
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE kind='task.expired'"),[(1,)])
        newer=self.proof(owner,ws,root["id"])
        self.assertEqual(newer["epoch"],proof["epoch"]+1)
        self.assert_error(self.work("release",member,ws,proof),"CLAIM_LOST")
        self.assertEqual(self.assert_ok(self.work("complete",owner,ws,newer))["task"]["state"],"completed")
        self.assertEqual(self.sql("SELECT count(*) FROM events WHERE kind='task.expired'"),[(1,)])

    @unittest.skipUnless(os.getenv("B4_TEST_CLOCK")=="1","requires isolated workspace clock fixture")
    def test_expiry_crosses_between_scope_sample_and_cas(self):
        owner,member,ws,_,_=self.setup_board()
        for action in ("renew","complete"):
            root=self.create(owner,ws)
            proof=self.proof(member,ws,root["id"],lease_ms=30000)
            until=proof["task"]["claim"]["until_ms"]
            before=self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,))[0][0]
            self.assertLess(before,until)
            self.clock(before,until)
            kwargs={"lease_ms":30000} if action=="renew" else {}
            self.assert_error(self.work(action,member,ws,proof,**kwargs),"CLAIM_LOST")
            self.assertEqual(self.sql("SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?",(ws,)),[(until,)])
            self.assertEqual(self.sql("SELECT state,epoch,claim_token_digest FROM tasks WHERE root_message_id=?",(root["id"],)),[("ready",proof["epoch"],None)])
            self.clock(before)
            self.assert_error(self.work("complete",member,ws,proof),"CLAIM_LOST")
            self.assertEqual(self.sql("SELECT count(*) FROM events WHERE subject_id=? AND kind='task.expired'",(root["id"],)),[(1,)])

    def test_expiry_housekeeping_is_atomic_and_once(self):
        owner,member,ws,_,_=self.setup_board()
        root=self.create(owner,ws)
        proof=self.proof(member,ws,root["id"])
        self.sql("UPDATE tasks SET claim_until_ms=(SELECT last_wall_ms FROM stream_heads WHERE workspace_id=?) WHERE root_message_id=?",(ws,root["id"]))
        self.assert_error(self.work("release",member,ws,proof),"CLAIM_LOST")
        self.assert_ok(self.req("fixture_expire_due",owner,ws))
        self.assert_ok(self.req("fixture_expire_due",owner,ws))
        self.assertEqual(self.sql("SELECT kind,actor_id FROM events WHERE kind='task.expired'"),[("task.expired","system:expiry")])
        self.assertEqual(self.sql("SELECT state,epoch,claim_token_digest FROM tasks WHERE root_message_id=?",(root["id"],)),[("ready",proof["epoch"],None)])
        new=self.proof(owner,ws,root["id"])
        self.assertEqual(new["epoch"],proof["epoch"]+1)
        self.assert_error(self.work("complete",member,ws,proof),"CLAIM_LOST")

    def test_claim_poll_prioritizes_assigned_and_recovery(self):
        owner,member,ws,_,_=self.setup_board()
        older=self.create(owner,ws)
        assigned=self.create(member,ws,assigned=member["actor"])
        proof=self.assert_ok(self.req("claim_ready",member,ws))["claim"]
        self.assertEqual(proof["task"]["id"],assigned["id"])
        replay=self.assert_ok(self.req("claim_ready",member,ws,claim_token=proof["token"]))["claim"]
        self.assertEqual(replay["task"]["id"],assigned["id"])
        self.assertEqual(replay["epoch"],proof["epoch"])
        self.assertIsNone(self.assert_ok(self.req("claim_ready",member,ws))["claim"])
        next_proof=self.assert_ok(self.req("claim_ready",member,ws,from_owners=[owner["user"]]))["claim"]
        self.assertEqual(next_proof["task"]["id"],older["id"])
        self.assertIsNone(self.assert_ok(self.req("claim_ready",member,ws))["claim"])

    def test_management_projection_and_permissions(self):
        owner,member,ws,ch,other=self.setup_board()
        mention=f"@[{member['actor']}]"
        root=self.create(owner,ws,assigned=member["actor"],text=mention)
        self.assertEqual(self.sql("SELECT actor_id FROM mentions WHERE message_id=?",(root["id"],)),[(member["actor"],)])
        badge=self.sql("SELECT unread_task,reasons_json,unread_count FROM inbox WHERE actor_id=? AND item_id=?",(member["actor"],root["id"]))[0]
        self.assertEqual((badge[0],set(json.loads(badge[1])),badge[2]),("assigned",{"task","mention"},1))
        self.assert_error(self.req("claim",owner,ws,id=root["id"]),"TASK_ASSIGNED")
        proof=self.proof(member,ws,root["id"])
        self.assertEqual(self.assert_ok(self.work("block_claimed",member,ws,proof,reason="blocked"))["task"]["state"],"blocked")
        self.assert_error(self.req("unblock",member,ws,id=root["id"]),"FORBIDDEN")
        self.assertEqual(self.assert_ok(self.req("unblock",owner,ws,id=root["id"]))["task"]["state"],"ready")
        proof=self.proof(member,ws,root["id"])
        self.assertEqual(self.assert_ok(self.work("fail",member,ws,proof,reason="failed"))["task"]["state"],"failed")
        self.assertEqual(self.assert_ok(self.req("reopen",owner,ws,id=root["id"]))["task"]["state"],"ready")
        proof=self.proof(member,ws,root["id"])
        self.assertEqual(self.assert_ok(self.req("cancel",owner,ws,id=root["id"],reason="cancel"))["task"]["state"],"canceled")
        self.assert_error(self.work("complete",member,ws,proof),"CLAIM_LOST")
        hidden=self.create(owner,ws,path="other")
        self.sql("UPDATE channels SET visibility='restricted' WHERE channel_id=?",(other,))
        self.assert_error(self.req("task_read",member,ws,id=hidden["id"]),"NOT_FOUND")
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,other,owner["actor"]))
        page=self.assert_ok(self.req("task_list",member,ws,task_state="all"))["task_page"]
        self.assertEqual([x["id"] for x in page["tasks"]],[root["id"]])
        self.assert_error(self.req("task_create",member,ws,path="general",text="task",needs_ids=[hidden["id"]]),"NOT_FOUND")
        live=self.create(owner,ws)
        self.assert_error(self.req("stale_claim",member,ws,id=live["id"]),"REVOKED_CREDENTIAL")

if __name__=="__main__":
    suite=unittest.TestSuite(NativeTasks(x) for x in ("test_dependency_idempotency_atomic_readiness","test_real_claim_race_nonshortening_exact_expiry_fence","test_management_projection_and_permissions","test_claim_poll_prioritizes_assigned_and_recovery","test_expiry_housekeeping_is_atomic_and_once","test_delegated_grant_scope_and_root_hooks","test_definitive_expiry_never_revives_after_backwards_sample","test_expiry_crosses_between_scope_sample_and_cas"))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())
