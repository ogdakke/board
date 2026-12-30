"""Actual SQLite signed A2 principal, A3 actor-list policy, typed B3 mentions."""
import importlib.util
import json
import pathlib
import sqlite3
import sys
import unittest

path=pathlib.Path(__file__).resolve().parents[1]/"b2"/"test_native.py"
spec=importlib.util.spec_from_file_location("b2_fixture",path)
fixture=importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)

class NativeMentions(fixture.NativeMessages):
    def board(self):
        owner,member,ws,ch,other=self.setup_board()
        self.sql("UPDATE actors SET handle='alice' WHERE actor_id=?",(owner["actor"],))
        self.sql("UPDATE actors SET handle='bob' WHERE actor_id=?",(member["actor"],))
        return owner,member,ws,ch,other

    def msg(self,p,ws,id):
        return self.assert_ok(self.req("get_message",p,ws,id=id))["message"]

    def actors(self,p,ws,**kwargs):
        return self.req("actors",p,ws,path="general",**kwargs)

    def test_exact_channel_actor_autocomplete(self):
        owner,member,ws,ch,_=self.board()
        first=self.assert_ok(self.actors(owner,ws,limit=1))["actors"]
        self.assertEqual([x["handle"] for x in first["actors"]],["alice"])
        self.assertIsNotNone(first["next"])
        second=self.assert_ok(self.actors(owner,ws,limit=1,actor_after=first["next"]))["actors"]
        self.assertEqual([x["handle"] for x in second["actors"]],["bob"])
        self.assertIsNone(second["next"])
        self.assertEqual([x["id"] for x in self.assert_ok(self.actors(owner,ws,prefix="MEM"))["actors"]["actors"]],[member["actor"]])
        self.assertTrue(second["actors"][0]["verified"])
        self.assertEqual(set(second["actors"][0]),{"id","name","handle","kind","avatar","verified"})
        self.assertEqual(self.assert_ok(self.req("actor",owner,ws,path="general",id=member["actor"]))["actor_view"]["id"],member["actor"])
        self.assertIsNone(self.assert_ok(self.req("actor",owner,ws,path="general",id="absent"))["actor_view"])
        # Filter candidate current membership/actor/user and exact restricted
        # channel before pagination; no hidden or foreign candidate counts.
        self.sql("INSERT INTO workspaces VALUES('foreign','foreign','Foreign',0)")
        self.sql("INSERT INTO stream_heads(workspace_id) VALUES('foreign')")
        self.sql("INSERT INTO channels VALUES('foreign','foreign-channel','general',0,'workspace')")
        self.assert_error(self.actors(owner,"foreign"),"NOT_FOUND")
        with sqlite3.connect(self.db) as c:
            c.execute("INSERT INTO users VALUES('foreign-user',1,'Foreign')")
            c.execute("INSERT INTO actors VALUES('foreign-actor','human','foreign-user','a-foreign','Foreign',NULL,1)")
            c.execute("INSERT INTO memberships VALUES('foreign','foreign-user','foreign-member','member',1)")
            c.execute("INSERT INTO actors VALUES('agent-only','agent',NULL,'a-agent','Agent',NULL,1)")
        self.assertEqual(len(self.assert_ok(self.actors(owner,ws))["actors"]["actors"]),2)
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(ws,ch))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,ch,owner["actor"]))
        self.assert_error(self.actors(member,ws),"NOT_FOUND")
        result=self.assert_ok(self.actors(owner,ws))["actors"]
        self.assertEqual([x["id"] for x in result["actors"]],[owner["actor"]])
        self.assertIsNone(self.assert_ok(self.req("actor",owner,ws,path="general",id=member["actor"]))["actor_view"])
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,ch,member["actor"]))
        self.sql("UPDATE memberships SET active=0 WHERE workspace_id=? AND user_id=?",(ws,member["user"]))
        self.assertEqual([x["id"] for x in self.assert_ok(self.actors(owner,ws))["actors"]["actors"]],[owner["actor"]])

    def test_settle_mentions_inbox_and_retry(self):
        owner,member,ws,ch,_=self.board()
        mention=f"@[{member['actor']}]"
        text=f"Hi @BOB {mention} @unknown email@bob \\@bob `@bob`\n```\n{mention}\n```"
        first=self.assert_ok(self.post(owner,ws,text=text,key="mention-once"))["message_id"]
        actual=self.msg(owner,ws,first)["text"]
        self.assertEqual(actual,text.replace("@BOB",mention))
        self.assertEqual(self.sql("SELECT message_id,actor_id FROM mentions"),[(first,member["actor"])])
        self.assertEqual(self.sql("SELECT actor_id,item_id,root_id,reply_id,reasons_json,unread_from,unread_count,version FROM inbox"),
                         [(member["actor"],first,first,None,'["mention"]',first,1,1)])
        # The author follows the thread too, without hearing of their own post.
        self.assertEqual(set(self.sql("SELECT actor_id,target_type,excluded FROM follows")),{(member["actor"],"thread",0),(owner["actor"],"thread",0)})
        rows=self.sql("SELECT kind,subject_type,subject_id,actor_id,policy_ref,data_json FROM events ORDER BY seq")
        self.assertEqual([r[0] for r in rows],["message.created","inbox.changed"])
        self.assertEqual(rows[1],("inbox.changed","inbox",first,owner["actor"],member["actor"],'{"version":1}'))
        self.assertEqual(self.assert_ok(self.post(owner,ws,text=text,key="mention-once"))["message_id"],first)
        self.assertEqual(self.event_count(),2)
        self.assert_ok(self.req("edit",owner,ws,id=first,text=f"Changed prose {mention}",revision=1))
        self.assertEqual(self.event_count(),3)
        self.assertEqual(self.sql("SELECT unread_count,version FROM inbox"),[(1,1)])
        self.assert_ok(self.req("edit",owner,ws,id=first,text="No mention now",revision=2))
        self.assertEqual(self.sql("SELECT count(*) FROM mentions"),[(0,)])
        self.assertEqual(self.event_count(),4)
        self.assert_ok(self.req("edit",owner,ws,id=first,text=f"Re-added {mention}",revision=3))
        self.assertEqual(self.sql("SELECT message_id,actor_id FROM mentions"),[(first,member["actor"])])
        self.assertEqual(self.sql("SELECT unread_count,version FROM inbox"),[(1,1)])
        self.assertEqual(self.event_count(),5)
        # Existing delivered notification remains historical, a fresh reply
        # clears snooze and increments recipient's own thread inbox.
        self.sql("UPDATE inbox SET snoozed_until_ms=9223372036854775807 WHERE actor_id=?",(member["actor"],))
        reply=self.assert_ok(self.req("reply",owner,ws,id=first,text="Reply @bob"))["message_id"]
        self.assertEqual(self.msg(owner,ws,reply)["text"],f"Reply {mention}")
        self.assertEqual(self.sql("SELECT unread_count,snoozed_until_ms,version FROM inbox"),[(2,None,2)])
        self.assertEqual(self.event_count(),7)
        self.assertEqual(self.sql("SELECT policy_ref FROM events WHERE kind='inbox.changed'"),[(member["actor"],),(member["actor"],)])

    def test_ambiguity_hidden_and_no_code_notifications(self):
        owner,member,ws,ch,_=self.board()
        self.sql("UPDATE actors SET handle='BOB' WHERE actor_id=?",(owner["actor"],))
        unresolved=self.assert_ok(self.post(owner,ws,text="Ambiguous @bob"))["message_id"]
        self.assertEqual(self.msg(owner,ws,unresolved)["text"],"Ambiguous @bob")
        self.assertEqual(self.sql("SELECT count(*) FROM mentions"),[(0,)])
        # Exact selected ID disambiguates but must still be visible.
        selected=f"@[{member['actor']}]"
        exact=self.assert_ok(self.post(owner,ws,text=f"Selected {selected}"))["message_id"]
        self.assertEqual(self.sql("SELECT message_id,actor_id FROM mentions"),[(exact,member["actor"])])
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(ws,ch))
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,ch,owner["actor"]))
        hidden=self.assert_ok(self.post(owner,ws,text=f"Hidden {selected}"))["message_id"]
        self.assertEqual(self.msg(owner,ws,hidden)["text"],f"Hidden {selected}")
        self.assertEqual(self.sql("SELECT count(*) FROM mentions WHERE message_id=?",(hidden,)),[(0,)])
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,ch,member["actor"]))
        code=self.assert_ok(self.post(owner,ws,text=f"`{selected}`\n```\n{selected}\n```\n\\{selected}"))["message_id"]
        self.assertEqual(self.sql("SELECT count(*) FROM mentions WHERE message_id=?",(code,)),[(0,)])
        before=self.event_count()
        self_mention=self.assert_ok(self.post(owner,ws,text=f"Self @[{owner['actor']}]"))["message_id"]
        self.assertEqual(self.sql("SELECT actor_id FROM mentions WHERE message_id=?",(self_mention,)),[(owner["actor"],)])
        self.assertEqual(self.event_count(),before+1)
        self.assert_error(self.post(owner,ws,text=" @unknown"*129),"TOO_MANY_MENTIONS")
        self.assertEqual(self.event_count(),before+1)

    def test_followers_hear_once_and_only_what_they_may_read(self):
        owner,member,ws,ch,_=self.board()
        reasons=lambda who:[json.loads(r[0]) for r in self.sql("SELECT reasons_json FROM inbox WHERE actor_id=? ORDER BY at_ms",(who["actor"],))]
        root=self.assert_ok(self.post(owner,ws,text="root"))["message_id"]
        self.assertEqual(reasons(member),[])
        self.assert_ok(self.req("reply",member,ws,id=root,text="I am in"))
        self.assertEqual(reasons(owner),[["thread"]])
        # A mention of someone who also follows is one item change with both reasons kept.
        before=self.event_count();self.assert_ok(self.req("reply",owner,ws,id=root,text="thanks @bob"))
        self.assertEqual(reasons(member),[["mention","thread"]]);self.assertEqual(self.event_count(),before+3)
        self.assert_ok(self.req("reply",owner,ws,id=root,text="and more"))
        self.assertEqual(self.sql("SELECT unread_count FROM inbox WHERE actor_id=?",(member["actor"],)),[(2,)])
        # Without access nothing new arrives; without membership neither.
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(ws,ch));self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,ch,owner["actor"]))
        self.assert_ok(self.req("reply",owner,ws,id=root,text="hidden"))
        self.assertEqual(self.sql("SELECT unread_count FROM inbox WHERE actor_id=?",(member["actor"],)),[(2,)])
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,ch,member["actor"]));self.sql("UPDATE memberships SET active=0 WHERE user_id=?",(member["user"],))
        self.assert_ok(self.req("reply",owner,ws,id=root,text="gone"))
        self.assertEqual(self.sql("SELECT unread_count FROM inbox WHERE actor_id=?",(member["actor"],)),[(2,)])

    def test_inbox_event_failure_rolls_back_whole_post(self):
        owner,member,ws,ch,_=self.board()
        self.sql("CREATE TRIGGER mention_abort BEFORE INSERT ON events WHEN NEW.kind='inbox.changed' BEGIN SELECT RAISE(ABORT,'fixture'); END")
        self.assert_error(self.post(owner,ws,text="Hey @bob",key="mention-rollback"),"AUTH_UNAVAILABLE")
        for table in ["messages","search_documents","mentions","inbox","follows","events","idempotency"]:
            self.assertEqual(self.sql(f"SELECT count(*) FROM {table}"),[(0,)])
        self.assertEqual(self.sql("SELECT last_seq FROM stream_heads WHERE workspace_id=?",(ws,)),[(0,)])
        self.sql("DROP TRIGGER mention_abort")
        id=self.assert_ok(self.post(owner,ws,text="Hey @bob",key="mention-rollback"))["message_id"]
        self.assertTrue(self.assert_ok(self.post(owner,ws,text="Hey @bob",key="mention-rollback"))["replayed"])
        self.assertEqual(self.event_count(),2)
        # 51 distinct potential visible recipients fail closed rather than
        # silently dropping the final recipient or leaving a partial post.
        with sqlite3.connect(self.db) as c:
            for i in range(51):
                u=f"u{i}";a=f"a{i}";h=f"m{i}"
                c.execute("INSERT INTO users VALUES(?,1,?)",(u,h))
                c.execute("INSERT INTO actors VALUES(?,'human',?,?,?,NULL,1)",(a,u,h,h))
                c.execute("INSERT INTO memberships VALUES(?,?,?,'member',1)",(ws,u,f"mem{i}"))
        self.assert_error(self.post(owner,ws,text=" ".join(f"@m{i}" for i in range(51))),"TOO_MANY_MENTIONS")
        self.assertEqual(self.event_count(),2)

if __name__=="__main__":
    suite=unittest.TestSuite(NativeMentions(name) for name in (
        "test_exact_channel_actor_autocomplete",
        "test_settle_mentions_inbox_and_retry",
        "test_ambiguity_hidden_and_no_code_notifications",
        "test_followers_hear_once_and_only_what_they_may_read",
        "test_inbox_event_failure_rolls_back_whole_post",
    ))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())
