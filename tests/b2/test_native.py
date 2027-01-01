"""Actual native B2 + A1/A2/A3/B1/D1/E1, signed synthetic OIDC fixture.
Fixture SQL is used only for adversarial ACL setup, assertions/failure injection.
No SQL from B2, no factory or fake principal in the native executable.
"""
import concurrent.futures
import importlib.util
import json
import pathlib
import sys
import unittest

path = pathlib.Path(__file__).resolve().parents[1] / "a2" / "test_native.py"
spec = importlib.util.spec_from_file_location("a2_fixture", path)
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

class NativeMessages(fixture.NativeAccounts):
    def req(self, action, p, ws, **kwargs):
        return self.call(action, session=p["token"], csrf=p["csrf"],
                         origin=fixture.ORIGIN, workspace=ws, **kwargs)

    def enroll_member(self, owner, ws):
        inv = self.invite(owner, ws, email="member@example.invalid")
        return self.assert_ok(self.finish(self.begin("invite", inv["token"], ws), "member"))

    def setup_board(self):
        owner, ws = self.bootstrap()
        member = self.enroll_member(owner, ws)
        channel = self.assert_ok(self.req("create_channel", owner, ws, path="general"))["channel_id"]
        other = self.assert_ok(self.req("create_channel", owner, ws, path="other"))["channel_id"]
        return owner, member, ws, channel, other

    def post(self, p, ws, text="Hello from native Board", key=None, path="general"):
        return self.req("post", p, ws, text=text, key=key, path=path)

    def event_count(self):
        return self.sql("SELECT count(*) FROM events")[0][0]

    def test_creation_retry_thread_and_edit(self):
        owner, member, ws, ch, _ = self.setup_board()
        root = self.assert_ok(self.post(owner, ws, key="post-1"))
        root_id = root["message_id"]
        self.assertFalse(root["replayed"])
        repeated = self.assert_ok(self.post(owner, ws, key="post-1"))
        self.assertEqual(root_id, repeated["message_id"])
        self.assertTrue(repeated["replayed"])
        # Board writes.ts:287-292: same author and place replays regardless of
        # changed text; post-id.test.ts:18-30 refuses another author's same id.
        self.assertEqual(self.assert_ok(self.post(owner, ws, text="change", key="post-1"))["message_id"], root_id)
        self.assertEqual(self.event_count(), 1)
        self.assert_error(self.post(member, ws, key="post-1", text="héllo"), "DUPLICATE_ID")
        self.assert_error(self.req("get_post",member,ws,key="post-1"),"NOT_FOUND")
        self.assertEqual(self.assert_ok(self.req("get_post",owner,ws,key="post-1"))["message"]["id"],root_id)
        second = self.assert_ok(self.post(member, ws, text="héllo"))["message_id"]
        self.assertNotEqual(second, root_id)
        self.assert_error(self.req("get_post",member,ws,key="unseen"),"NOT_FOUND")
        reply = self.assert_ok(self.req("reply", member, ws, id=root_id, text="direct", after=root_id, key="reply"))["message_id"]
        # Exact replay succeeds even though previous after is no longer latest.
        self.assertEqual(self.assert_ok(self.req("reply", member, ws, id=root_id, text="direct", after=root_id, key="reply"))["message_id"],reply)
        nested = self.assert_ok(self.req("reply", owner, ws, id=reply, text="nested", after=reply))["message_id"]
        self.assert_error(self.req("reply", owner, ws, id=root_id, text="stale", after=reply), "NEWER_MESSAGE")
        self.assert_error(self.req("reply", owner, ws, id=root_id, text="wrong", after=second), "INVALID_AFTER")
        thread = self.assert_ok(self.req("thread", member, ws, id=nested))["thread"]
        self.assertEqual(thread["root"]["id"],root_id)
        msgs = thread["page"]["messages"]
        self.assertEqual([m["id"] for m in msgs],[reply, nested])
        self.assertIsNone(thread["root"]["root_id"])
        self.assertEqual(msgs[0]["root_id"],root_id)
        self.assertIsNone(msgs[0]["reply_to_id"])
        self.assertEqual(msgs[1]["reply_to_id"],reply)
        self.assertEqual(self.assert_ok(self.req("get_message",member,ws,id=nested))["message"]["id"],nested)
        self.assertEqual(len({m["thread_id"] for m in msgs}),1)
        self.assertEqual([m["actor_id"] for m in msgs],[member["actor"],owner["actor"]])
        # LIMIT is applied to replies, not the root; root remains a valid
        # forward anchor even though it is not included in the reply array.
        latest=self.assert_ok(self.req("thread",member,ws,id=root_id,limit=1))["thread"]
        self.assertEqual(latest["root"]["id"],root_id)
        self.assertEqual([m["id"] for m in latest["page"]["messages"]],[nested])
        first=self.assert_ok(self.req("thread",member,ws,id=root_id,after=root_id,limit=1))["thread"]
        self.assertEqual([m["id"] for m in first["page"]["messages"]],[reply])
        second_page=self.assert_ok(self.req("thread",member,ws,id=root_id,after=reply,limit=1))["thread"]
        self.assertEqual([m["id"] for m in second_page["page"]["messages"]],[nested])
        self.assertNotIn("credential",json.dumps(thread))
        self.assertNotIn("grant_id",json.dumps(thread))
        self.assertEqual(self.sql("SELECT actor_id,credential_id FROM messages WHERE message_id=?",(root_id,)),[(owner["actor"],owner["credential"])])
        self.assertEqual(self.sql("SELECT text_lower FROM search_documents WHERE message_id=?",(second,)),[("héllo",)])
        summaries=self.assert_ok(self.req("summaries",member,ws,path="general",limit=1))["summaries"]
        self.assertEqual(summaries["threads"][0]["message"]["id"],root_id)
        self.assertEqual(summaries["threads"][0]["last"]["id"],nested)
        self.assertEqual(summaries["threads"][0]["replies"],2)
        next_page=self.assert_ok(self.req("summaries",member,ws,path="general",before=summaries["next_before"],limit=1))["summaries"]
        self.assertEqual(next_page["threads"][0]["message"]["id"],second)
        # Authors follow their threads: the owner hears of the member's reply, the
        # member hears of the answer, and answering reads the owner's own item.
        self.assertEqual(self.sql("SELECT policy_ref FROM events WHERE kind='inbox.changed' ORDER BY seq"),[(owner["actor"],),(member["actor"],),(owner["actor"],)])
        self.assertEqual(self.sql("SELECT actor_id,unread_count,unread_from FROM inbox ORDER BY unread_count"),[(owner["actor"],0,None),(member["actor"],1,nested)])
        self.assertEqual(self.event_count(),7)
        self.assert_error(self.req("edit",member,ws,id=root_id,text="intrusion",revision=1),"FORBIDDEN")
        self.assert_error(self.req("edit",owner,ws,id=root_id,text="incorrect",revision=2),"REVISION_CONFLICT")
        self.assert_ok(self.req("edit",owner,ws,id=root_id,text="edited text",revision=1))
        self.assertEqual(self.sql("SELECT text,version,revision FROM messages WHERE message_id=?",(root_id,)),[("edited text",2,2)])
        self.assertEqual(self.sql("SELECT text_lower FROM search_documents WHERE message_id=?",(root_id,)),[("edited text",)])
        self.assert_ok(self.req("rename_channel",owner,ws,path="general",new_path="renamed"))
        thread = self.assert_ok(self.req("thread",member,ws,id=nested))["thread"]
        self.assertEqual(thread["root"]["channel"],"renamed")
        self.assertEqual(thread["root"]["channel_id"],ch)
        self.assert_error(self.req("delete",member,ws,id=root_id,revision=2),"FORBIDDEN")
        self.assert_ok(self.req("delete",owner,ws,id=root_id,revision=2))
        tombstone = self.assert_ok(self.req("thread",member,ws,id=nested))["thread"]["root"]
        self.assertTrue(tombstone["deleted"])
        self.assertEqual(tombstone["text"],"")
        self.assertEqual((tombstone["version"],tombstone["revision"]),(3,3))
        self.assertEqual(self.sql("SELECT count(*) FROM search_documents WHERE message_id=?",(root_id,)),[(0,)])
        self.assertEqual(self.event_count(),9)
        self.assert_error(self.req("edit",owner,ws,id=root_id,text="revive"),"MESSAGE_DELETED")

    def test_pages_permissions_and_revoked_replay(self):
        owner, member, ws, ch, _ = self.setup_board()
        ids = [self.assert_ok(self.post(owner,ws,text=f"row {i}",key=f"key{i}"))["message_id"] for i in range(4)]
        self.assert_error(self.req("list",member,ws,path="general",limit=0),"INVALID_REQUEST")
        self.assert_error(self.req("list",member,ws,path="general",limit=501),"INVALID_REQUEST")
        page = self.assert_ok(self.req("list",member,ws,path="general",limit=2))["page"]
        self.assertEqual([m["id"] for m in page["messages"]],ids[-2:])
        page = self.assert_ok(self.req("list",member,ws,path="general",after=ids[0],limit=2))["page"]
        self.assertEqual([m["id"] for m in page["messages"]],ids[1:3])
        page = self.assert_ok(self.req("list",member,ws,path="general",after=page["next_after"],limit=2))["page"]
        self.assertEqual([m["id"] for m in page["messages"]],ids[3:])
        self.assert_error(self.req("list",member,ws,path="other",after=ids[0]),"INVALID_AFTER")
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(ws,ch))
        self.assert_error(self.req("thread",member,ws,id=ids[0]),"NOT_FOUND")
        self.assert_error(self.post(owner,ws,text="row 0",key="key0"),"NOT_FOUND")
        self.assert_error(self.post(member,ws,text="hidden"),"NOT_FOUND")
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,ch,owner["actor"]))
        self.assertTrue(self.assert_ok(self.post(owner,ws,text="row 0",key="key0"))["replayed"])
        # foreign workspace and same channel path cannot resolve any message.
        self.sql("INSERT INTO workspaces VALUES('foreign','foreign','Foreign',0)")
        self.sql("INSERT INTO stream_heads(workspace_id) VALUES('foreign')")
        self.sql("INSERT INTO channels VALUES('foreign','foreign-channel','general',0,'workspace')")
        self.assert_error(self.req("thread",owner,"foreign",id=ids[0]),"NOT_FOUND")
        self.assert_error(self.post(owner,"foreign"),"NOT_FOUND")
        self.assert_error(self.req("stale_post",owner,ws,path="general",text="stale"),"REVOKED_CREDENTIAL")
        self.assertEqual(self.event_count(),4)

    def test_atomic_retry_rollback_and_after_race(self):
        owner, member, ws, ch, _ = self.setup_board()
        for bad in ["","  \t\n","\u2000\u00a0","bad\x00text"]:
            self.assert_error(self.post(owner,ws,bad),"INVALID_REQUEST")
        self.assert_error(self.post(owner,ws,"😃"*5001),"TEXT_TOO_LONG")
        # Trigger aborts E1 append after D1 message/search work; all rows and
        # stream head must roll back, including key. Retry must commit once.
        self.sql("CREATE TRIGGER b2_abort_event BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'fixture'); END")
        self.assert_error(self.post(owner,ws,key="rollback"),"AUTH_UNAVAILABLE")
        for table in ["messages","search_documents","events","idempotency"]:
            self.assertEqual(self.sql(f"SELECT count(*) FROM {table}"),[(0,)])
        self.assertEqual(self.sql("SELECT last_seq FROM stream_heads WHERE workspace_id=?",(ws,)),[(0,)])
        self.sql("DROP TRIGGER b2_abort_event")
        root=self.assert_ok(self.post(owner,ws,key="rollback"))["message_id"]
        self.assertTrue(self.assert_ok(self.post(owner,ws,key="rollback"))["replayed"])
        with concurrent.futures.ThreadPoolExecutor(4) as ex:
            results=list(ex.map(lambda i:self.req("reply",member,ws,id=root,after=root,text=f"race {i}"),range(4)))
        self.assertEqual(sum(r["error"] is None for r in results),1)
        self.assertEqual(sum(r["error"]=="NEWER_MESSAGE" for r in results),3)
        self.assertEqual(self.sql("SELECT count(*) FROM messages"),[(2,)])
        rows=self.sql("SELECT kind,subject_id,data_json,policy_ref FROM events ORDER BY seq")
        self.assertEqual([r[0] for r in rows],["message.created","message.created","inbox.changed"])
        self.assertEqual(rows[2][3],owner["actor"])
        self.assertEqual(json.loads(rows[1][2])["parentId"],root)

if __name__ == "__main__":
    suite=unittest.TestSuite(NativeMessages(name) for name in (
        "test_creation_retry_thread_and_edit",
        "test_pages_permissions_and_revoked_replay",
        "test_atomic_retry_rollback_and_after_race",
    ))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())
