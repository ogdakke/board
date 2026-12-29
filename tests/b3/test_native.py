"""Actual native B3/D1/B2/E1/A2/A3/B1 signed human-principal fixtures."""
import concurrent.futures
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

class NativeReactions(fixture.NativeMessages):
    def react(self,p,ws,id,emoji,remove=False):
        return self.req("reaction",p,ws,id=id,emoji=emoji,remove=remove)

    def message(self,p,ws,id):
        return self.assert_ok(self.req("get_message",p,ws,id=id))["message"]

    def test_alias_exact_actor_and_version(self):
        owner,member,ws,ch,_=self.setup_board()
        id=self.assert_ok(self.post(owner,ws))["message_id"]
        self.assertTrue(self.assert_ok(self.react(owner,ws,id,"+1"))["changed"])
        self.assertFalse(self.assert_ok(self.react(owner,ws,id,"thumbsup"))["changed"])
        self.assertTrue(self.assert_ok(self.react(member,ws,id,"thumbs_up"))["changed"])
        self.assertEqual(self.sql("SELECT emoji,actor_id FROM reactions WHERE message_id=? ORDER BY emoji,actor_id",(id,)),
                         sorted([("thumbs_up",owner["actor"]),("thumbs_up",member["actor"])]))
        m=self.message(member,ws,id)
        self.assertEqual((m["version"],m["revision"]),(3,1))
        self.assertEqual(m["reactions"], [{"emoji":"thumbs_up","actor_id":a} for a in sorted([owner["actor"],member["actor"]])])
        self.assertEqual(self.event_count(),3)
        self.assertTrue(self.assert_ok(self.react(member,ws,id,"+1",True))["changed"])
        self.assertFalse(self.assert_ok(self.react(member,ws,id,"thumbsup",True))["changed"])
        self.assertEqual(self.message(owner,ws,id)["reactions"],[{"emoji":"thumbs_up","actor_id":owner["actor"]}])
        self.assertTrue(self.assert_ok(self.react(owner,ws,id,"white_check_mark"))["changed"])
        self.assertFalse(self.assert_ok(self.react(owner,ws,id,"check"))["changed"])
        self.assertTrue(self.assert_ok(self.react(owner,ws,id,"custom_emoji"))["changed"])
        self.assertTrue(self.assert_ok(self.react(owner,ws,id,"cry"))["changed"])
        self.assertFalse(self.assert_ok(self.react(owner,ws,id,"sob"))["changed"])
        for bad in ["","é","👍",":eyes:","UPPER","foo bar","a"*65,"constructor","__proto__","bad\x00emoji"]:
            self.assert_error(self.react(owner,ws,id,bad),"INVALID_EMOJI")
        self.assertEqual(self.event_count(),7)
        m=self.message(member,ws,id)
        self.assertEqual((m["version"],m["revision"]),(7,1))
        ev=self.sql("SELECT kind,actor_id,data_json FROM events ORDER BY seq")
        for i,row in enumerate(ev):
            self.assertEqual(json.loads(row[2])["version"],i+1)
            if i>0:self.assertEqual(row[0],"message.reaction.changed")
        self.assertEqual([x[1] for x in ev],[owner["actor"],owner["actor"],member["actor"],member["actor"],owner["actor"],owner["actor"],owner["actor"]])
        self.assert_ok(self.req("edit",owner,ws,id=id,text="edited",revision=1))
        m=self.message(member,ws,id)
        self.assertEqual((m["version"],m["revision"]),(8,2))
        self.assertEqual(len(m["reactions"]),4)
        self.assert_ok(self.req("delete",owner,ws,id=id,revision=2))
        self.assertEqual(self.message(member,ws,id)["reactions"],[])
        self.assertEqual(self.sql("SELECT count(*) FROM reactions"),[(0,)])
        self.assert_error(self.react(member,ws,id,"eyes"),"MESSAGE_DELETED")
        self.assert_error(self.react(member,ws,id,"eyes",True),"MESSAGE_DELETED")

    def test_permission_denials_and_revocation(self):
        owner,member,ws,ch,_=self.setup_board()
        id=self.assert_ok(self.post(owner,ws))["message_id"]
        self.sql("UPDATE memberships SET role='viewer' WHERE workspace_id=? AND user_id=?",(ws,member["user"]))
        self.assert_error(self.react(member,ws,id,"eyes"),"FORBIDDEN")
        self.sql("UPDATE memberships SET role='member' WHERE workspace_id=? AND user_id=?",(ws,member["user"]))
        self.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?",(ws,ch))
        self.assert_error(self.react(owner,ws,id,"eyes"),"NOT_FOUND")
        self.assert_error(self.react(member,ws,id,"eyes"),"NOT_FOUND")
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,ch,member["actor"]))
        self.assertTrue(self.assert_ok(self.react(member,ws,id,"eyes"))["changed"])
        self.assert_error(self.req("stale_reaction",member,ws,id=id,emoji="fire"),"REVOKED_CREDENTIAL")
        self.sql("INSERT INTO workspaces VALUES('foreign','foreign','Foreign',0)")
        self.sql("INSERT INTO stream_heads(workspace_id) VALUES('foreign')")
        self.assert_error(self.react(owner,"foreign",id,"eyes"),"NOT_FOUND")
        self.assertEqual(self.sql("SELECT count(*) FROM reactions"),[(1,)])
        self.assertEqual(self.event_count(),2)

    def test_atomic_event_rollback_and_concurrent_idempotency(self):
        owner,member,ws,ch,_=self.setup_board()
        id=self.assert_ok(self.post(owner,ws))["message_id"]
        self.sql("CREATE TRIGGER b3_abort_event BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'fixture'); END")
        self.assert_error(self.react(owner,ws,id,"eyes"),"AUTH_UNAVAILABLE")
        self.assertEqual(self.sql("SELECT count(*) FROM reactions"),[(0,)])
        self.assertEqual(self.sql("SELECT version,revision FROM messages"),[(1,1)])
        self.assertEqual(self.event_count(),1)
        self.sql("DROP TRIGGER b3_abort_event")
        with concurrent.futures.ThreadPoolExecutor(4) as ex:
            results=list(ex.map(lambda emoji:self.react(owner,ws,id,emoji),["+1","thumbsup","thumbs_up","+1"]))
        self.assertTrue(all(r["error"] is None for r in results))
        self.assertEqual(sum(r["changed"] for r in results),1)
        self.assertEqual(self.event_count(),2)
        self.assertEqual((self.message(member,ws,id)["version"],self.message(member,ws,id)["revision"]),(2,1))
        self.sql("CREATE TRIGGER b3_abort_remove BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'fixture'); END")
        self.assert_error(self.react(owner,ws,id,"thumbs_up",True),"AUTH_UNAVAILABLE")
        self.assertEqual(self.sql("SELECT count(*) FROM reactions"),[(1,)])
        self.assertEqual(self.sql("SELECT version,revision FROM messages"),[(2,1)])
        self.sql("DROP TRIGGER b3_abort_remove")
        self.assertTrue(self.assert_ok(self.react(owner,ws,id,"+1",True))["changed"])
        self.assertEqual(self.event_count(),3)

    def test_read_projection_keyset_no_500_ceiling(self):
        owner,member,ws,ch,_=self.setup_board()
        id=self.assert_ok(self.post(owner,ws))["message_id"]
        with sqlite3.connect(self.db) as c:
            c.executemany("INSERT INTO reactions VALUES(?,?,?,?)",[(ws,id,f"r{i:05}",owner["actor"]) for i in range(501)])
        actual=self.message(member,ws,id)["reactions"]
        self.assertEqual(len(actual),501)
        self.assertEqual(actual[-1]["emoji"],"r00500")
        listing=self.assert_ok(self.req("list",member,ws,path="general"))["page"]["messages"][0]
        self.assertEqual(listing["reactions"],actual)
        # Sparse fixture bypasses normal mutation bounds, proving an
        # oversized projection explicitly errors instead of hiding entries.
        with sqlite3.connect(self.db) as c:
            c.executemany("INSERT INTO reactions VALUES(?,?,?,?)",[(ws,id,f"r{i:05}",owner["actor"]) for i in range(501,5000)])
        self.assert_error(self.req("get_message",member,ws,id=id),"RESPONSE_TOO_LARGE")
        self.assert_error(self.req("list",member,ws,path="general"),"RESPONSE_TOO_LARGE")

if __name__=="__main__":
    suite=unittest.TestSuite(NativeReactions(name) for name in (
        "test_alias_exact_actor_and_version",
        "test_permission_denials_and_revocation",
        "test_atomic_event_rollback_and_concurrent_idempotency",
        "test_read_projection_keyset_no_500_ceiling",
    ))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())
