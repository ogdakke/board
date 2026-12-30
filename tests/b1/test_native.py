"""Real B1 native SQLite tests using A2's verified signed synthetic OIDC login.
No live credentials. Explicit fixture SQL is used only to create hidden and
foreign test resources or force revoked membership, never shipped code.
"""
import importlib.util
import sys
sys.dont_write_bytecode=True
import pathlib
import unittest
import concurrent.futures

path=pathlib.Path(__file__).resolve().parents[1]/"a2"/"test_native.py"
spec=importlib.util.spec_from_file_location("a2_fixture",path)
fixture=importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
ORIGIN=fixture.ORIGIN

class NativeWorkspaces(fixture.NativeAccounts):
    # Reuse helper methods and signed login fixture but run B1-specific tests.
    def req(self,action,p,ws="",**kwargs):
        return self.call(action,session=p["token"],csrf=p["csrf"],origin=ORIGIN,workspace=ws,**kwargs)

    def enroll_member(self,owner,ws):
        inv=self.invite(owner,ws,email="member@example.invalid")
        return self.assert_ok(self.finish(self.begin("invite",inv["token"],ws),"member"))

    def test_channels_explicit_create_roles_and_tenant(self):
        owner,ws=self.bootstrap()
        member=self.enroll_member(owner,ws)
        self.assertEqual(self.assert_ok(self.req("workspaces",owner))["workspace_ids"],[ws])
        self.assertEqual(self.assert_ok(self.req("workspace",member,ws))["role"],"member")
        self.assertCountEqual(self.assert_ok(self.req("memberships",owner,ws))["member_users"],[owner["user"],member["user"]])
        self.assert_error(self.req("memberships",member,ws),"FORBIDDEN")
        self.assertEqual(self.assert_ok(self.req("channels",owner,ws))["paths"],[])
        self.assert_error(self.req("read_channel",owner,ws,path="general"),"NOT_FOUND")
        # Upstream explicit creation needs read + post, not manage.
        created=self.assert_ok(self.req("create_channel",member,ws,path="general"))
        self.assertEqual(self.assert_ok(self.req("read_channel",member,ws,path="general"))["channel_id"],created["channel_id"])
        self.assertEqual(self.assert_ok(self.req("create_channel",owner,ws,path="general"))["channel_id"],created["channel_id"])
        self.assert_error(self.req("rename_channel",member,ws,path="general",new_path="other"),"FORBIDDEN")
        renamed=self.assert_ok(self.req("rename_channel",owner,ws,path="general",new_path="other"))
        self.assertEqual(renamed["channel_id"],created["channel_id"])
        self.assert_error(self.req("read_channel",member,ws,path="general"),"NOT_FOUND")
        for path in ["", "UPPER", ".", "a/../b", "/a", "a/", "a//b", "a.*", "é", "a"*2049]:
            self.assert_error(self.req("create_channel",owner,ws,path=path),"INVALID_PATH")
        # A foreign workspace is intentionally populated with identical path.
        self.sql("INSERT INTO workspaces VALUES('foreign','foreign','Foreign',0)")
        self.sql("INSERT INTO stream_heads(workspace_id) VALUES('foreign')")
        self.sql("INSERT INTO channels VALUES('foreign','foreign-channel','other',0,'workspace')")
        self.assert_error(self.req("read_channel",owner,"foreign",path="other"),"NOT_FOUND")
        self.assert_error(self.req("channels",owner,"foreign"),"NOT_FOUND")
        self.assert_error(self.req("workspace",owner,"foreign"),"NOT_FOUND")
        self.assertEqual(self.assert_ok(self.req("workspaces",owner))["workspace_ids"],[ws])
        self.assertEqual(self.sql("SELECT count(*) FROM events"),[(0,)]) # No C8 channel event key.
        self.assertEqual(self.sql("SELECT count(*) FROM channels"),[(2,)])

    def test_visible_pagination_and_revocation(self):
        owner,ws=self.bootstrap()
        member=self.enroll_member(owner,ws)
        # 501 private channels sort before public channels; filtering must
        # happen BEFORE external pagination. A3 denies even owner by default.
        import sqlite3
        with sqlite3.connect(self.db) as c:
            c.executemany("INSERT INTO channels VALUES(?,?,?,?,?)",[(ws,f"hidden-{i}",f"a{i:04}",0,"restricted") for i in range(501)])
            for path in ["b", "b/a", "b/b", "bb", "z"]:
                c.execute("INSERT INTO channels VALUES(?,?,?,?,?)",(ws,path,path,0,"workspace"))
        self.assert_error(self.req("read_channel",owner,ws,path="a0000"),"NOT_FOUND")
        first=self.assert_ok(self.req("channels",owner,ws,limit=2))
        self.assertEqual(first["paths"],["b","b/a"])
        self.assertEqual(first["next_path"],"b/a")
        second=self.assert_ok(self.req("channels",owner,ws,limit=2,after=first["next_path"]))
        self.assertEqual(second["paths"],["b/b","bb"])
        third=self.assert_ok(self.req("channels",owner,ws,limit=2,after=second["next_path"]))
        self.assertEqual(third["paths"],["z"])
        self.assertIsNone(third["next_path"])
        self.assertEqual(self.assert_ok(self.req("channels",owner,ws,prefix="b"))["paths"],["b","b/a","b/b","bb"])
        self.assertEqual(self.assert_ok(self.req("channels",owner,ws,prefix="b/"))["paths"],["b/a","b/b"])
        self.sql("INSERT INTO channel_access VALUES(?,?,?)",(ws,"hidden-0",member["actor"]))
        self.assertEqual(self.assert_ok(self.req("channels",member,ws,limit=1))["paths"],["a0000"])
        self.assert_error(self.req("rename_channel",owner,ws,path="a0000",new_path="secret"),"NOT_FOUND")
        self.sql("UPDATE memberships SET active=0 WHERE user_id=? AND workspace_id=?",(member["user"],ws))
        self.assert_error(self.req("channels",member,ws),"NOT_FOUND")
        self.assertEqual(self.assert_ok(self.req("workspaces",member))["workspace_ids"],[])
        self.assert_error(self.req("stale",owner,ws,path="stale"),"REVOKED_CREDENTIAL")
        self.assertEqual(self.sql("SELECT count(*) FROM channels WHERE path='stale'"),[(0,)])

    def test_channel_creation_race(self):
        owner,ws=self.bootstrap()
        with concurrent.futures.ThreadPoolExecutor(2) as ex:
            results=list(ex.map(lambda _:self.req("create_channel",owner,ws,path="race"),range(2)))
        self.assertEqual(sum(r["error"] is None for r in results),2)
        self.assertEqual(results[0]["channel_id"],results[1]["channel_id"])
        self.assertEqual(self.sql("SELECT count(*) FROM channels WHERE path='race'"),[(1,)])

if __name__=="__main__":
    suite=unittest.TestSuite(NativeWorkspaces(name) for name in (
        "test_channels_explicit_create_roles_and_tenant",
        "test_visible_pagination_and_revocation",
        "test_channel_creation_race",
        "test_invite_binding_atomic_use_and_no_email_linking",
    ))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(not result.wasSuccessful())
