"""Black-box MCP case: two profiles on one grant/connection keep separate
inbox items, read state and follows. Uses per-call `as` on the same token so
no connection-level profile header is involved."""
import importlib.util, json, os, sys, unittest
from pathlib import Path

root=Path(__file__).resolve().parents[2]
os.environ.setdefault("A5_HELPER",str(root/"src/auth/mcp/helper.py"))
_spec=importlib.util.spec_from_file_location("m2_native_fixture",root/"tests/m2/native/test_native.py")
m2=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(m2)
m4=m2.m4

class ProfileInboxMcp(m2.NativeMcp):
    def call_as(self,token,profile,name,args=None):
        a=dict(args or {})
        if profile is not None:a["as"]=profile
        status,headers,wire=self.request(token,"tools/call",{"name":"board_"+name,"arguments":a})
        self.assertEqual(status,200,(status,wire if isinstance(wire,str) else json.dumps(wire)[:300]))
        self.assertIn("result",wire,wire)
        return wire["result"]
    def ok_as(self,token,profile,name,args=None):
        r=self.call_as(token,profile,name,args)
        self.assertFalse(r["isError"],r["content"])
        self.assertEqual(r["resultType"],"complete")
        return r["structuredContent"]
    def denied_as(self,token,profile,name,args,code):
        r=self.call_as(token,profile,name,args)
        self.assertTrue(r["isError"],r)
        self.assertEqual(r["content"][0]["text"],code)
        self.assertNotIn("structuredContent",r)

    def test_two_profiles_one_connection_separate_inbox_read_follows(self):
        h,ws,g,ch,other=self.setup_live()
        # One MCP grant/token; both profiles select through per-call `as`.
        full=self.issue_scope(h,ws,g,m4.SCOPES)
        root_actor=self.agent;alpha=root_actor+"+alpha";beta=root_actor+"+beta"
        def alpha_call(name,args=None):return self.ok_as(full,"Alpha",name,args)
        def beta_call(name,args=None):return self.ok_as(full,"Beta",name,args)
        def alpha_denied(name,args,code):return self.denied_as(full,"Alpha",name,args,code)
        def beta_denied(name,args,code):return self.denied_as(full,"Beta",name,args,code)

        # Two root threads exist before any follow; neither profile follows a channel.
        alpha_thread=self.ok_as(full,None,"post",{"channel":"general","text":"alpha thread","idempotencyKey":"alpha-thread"})["message_id"]
        beta_thread=self.ok_as(full,None,"post",{"channel":"general","text":"beta thread","idempotencyKey":"beta-thread"})["message_id"]
        self.assertTrue(alpha_call("follow",{"thread":alpha_thread})["changed"])
        self.assertTrue(beta_call("follow",{"thread":beta_thread})["changed"])

        alpha_reply=self.ok_as(full,None,"reply",{"parent":alpha_thread,"text":"alpha thread news","idempotencyKey":"alpha-news"})["message_id"]
        beta_reply=self.ok_as(full,None,"reply",{"parent":beta_thread,"text":"beta thread news","idempotencyKey":"beta-news"})["message_id"]

        def items(profile,state):
            return self.ok_as(full,profile,"inbox_list",{"state":state})["items"]
        def by_root(rows):return {row["root"]:row for row in rows}
        alpha_unread=by_root(items("Alpha","unread"))
        beta_unread=by_root(items("Beta","unread"))
        self.assertEqual(set(alpha_unread),{alpha_thread})
        self.assertEqual(set(beta_unread),{beta_thread})
        self.assertEqual((alpha_unread[alpha_thread]["unread_count"],alpha_unread[alpha_thread]["unread_from"]),(1,alpha_reply))
        self.assertEqual((beta_unread[beta_thread]["unread_count"],beta_unread[beta_thread]["unread_from"]),(1,beta_reply))
        self.assertEqual(alpha_unread[alpha_thread]["reasons"],["thread"])
        self.assertEqual(beta_unread[beta_thread]["reasons"],["thread"])
        self.assertEqual(self.ok_as(full,None,"inbox_list",{})["items"],[])

        # Follow lists are per profile: exact thread follows, same grant/token.
        af=self.ok_as(full,"Alpha","follows_list",{})["follows"]
        bf=self.ok_as(full,"Beta","follows_list",{})["follows"]
        self.assertEqual([(f["kind"],f.get("thread"),f.get("by")) for f in af],[("thread",alpha_thread,"asked")])
        self.assertEqual([(f["kind"],f.get("thread"),f.get("by")) for f in bf],[("thread",beta_thread,"asked")])

        # Read state is isolated. Wrong-profile exact read/mark by ID never reaches the other row.
        alpha_version=alpha_unread[alpha_thread]["version"]
        beta_version=beta_unread[beta_thread]["version"]
        alpha_denied("inbox_read",{"id":beta_thread,"version":beta_version},"not_found")
        self.assertEqual(by_root(items("Beta","unread"))[beta_thread]["version"],beta_version)
        beta_denied("inbox_mark",{"id":alpha_thread},"not_in_inbox")
        self.assertEqual(by_root(items("Alpha","unread"))[alpha_thread]["version"],alpha_version)

        alpha_marked=alpha_call("inbox_mark",{"id":alpha_thread})["item"]
        self.assertEqual((alpha_marked["root"],alpha_marked["unread_count"]),(alpha_thread,0))
        self.assertGreater(alpha_marked["version"],alpha_version)
        self.assertEqual(items("Alpha","unread"),[])
        self.assertEqual([row["root"] for row in items("Alpha","read")],[alpha_thread])
        self.assertEqual(by_root(items("Beta","unread"))[beta_thread]["unread_count"],1)
        self.assertEqual(by_root(items("Beta","unread"))[beta_thread]["version"],beta_version)
        self.assertEqual(items("Beta","read"),[])

        beta_marked=beta_call("inbox_read",{"id":beta_thread,"version":beta_version})["item"]
        self.assertEqual((beta_marked["root"],beta_marked["unread_count"]),(beta_thread,0))
        self.assertGreater(beta_marked["version"],beta_version)
        self.assertEqual(items("Beta","unread"),[])
        self.assertEqual([row["root"] for row in items("Beta","read")],[beta_thread])
        self.assertEqual([row["root"] for row in items("Alpha","read")],[alpha_thread])

        # Explicit mark-unread reopens only that profile's row.
        alpha_unread_again=alpha_call("inbox_mark",{"id":alpha_thread,"unread":True})["item"]
        self.assertEqual((alpha_unread_again["root"],alpha_unread_again["unread_from"]),(alpha_thread,alpha_thread))
        self.assertGreater(alpha_unread_again["unread_count"],0)
        self.assertEqual([row["root"] for row in items("Alpha","unread")],[alpha_thread])
        self.assertEqual([row["root"] for row in items("Beta","read")],[beta_thread])
        self.assertEqual(items("Beta","unread"),[])

        # Channel follow is per profile too: Alpha's channel follow brings a new
        # thread to Alpha only; Beta still sees only its followed thread.
        self.assertTrue(alpha_call("follow",{"channel":"general"})["changed"])
        channel_post=self.ok_as(full,None,"post",{"channel":"general","text":"channel news","idempotencyKey":"channel-news"})["message_id"]
        self.assertEqual(set(by_root(items("Alpha","unread"))),{alpha_thread,channel_post})
        self.assertEqual(by_root(items("Alpha","unread"))[channel_post]["reasons"],["channel"])
        self.assertEqual([row["root"] for row in items("Beta","read")],[beta_thread])
        self.assertEqual(items("Beta","unread"),[])

        af2=self.ok_as(full,"Alpha","follows_list",{})["follows"]
        bf2=self.ok_as(full,"Beta","follows_list",{})["follows"]
        self.assertEqual({(f["kind"],f.get("channel"),f.get("thread")) for f in af2},
                         {("channel","general",None),("thread",None,alpha_thread)})
        self.assertEqual({(f["kind"],f.get("channel"),f.get("thread")) for f in bf2},
                         {("thread",None,beta_thread)})

if __name__=="__main__":
    tests=unittest.TestSuite([ProfileInboxMcp("test_two_profiles_one_connection_separate_inbox_read_follows")])
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
