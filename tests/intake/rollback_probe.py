"""Rollback proof: new binary parks a hidden arrival, then main 92712d8 binary
posts, lists and marks against the same database on SQLite or PostgreSQL.

Usage: python tests/intake/rollback_probe.py NEW_BIN OLD_BIN HELPER PYTHON [--pg]
(OLD_BIN is an Intake fixture built from origin/main 92712d8.)
"""
import importlib.util, json, os, sys, unittest
from pathlib import Path

if "--pg" in sys.argv:
    sys.argv.remove("--pg")
    PG = True
else:
    PG = False
if len(sys.argv) != 5:
    raise SystemExit("usage: rollback_probe.py NEW_BIN OLD_BIN HELPER PYTHON [--pg]")
NEW, OLD, HELPER, PYTHON = map(os.path.abspath, sys.argv[1:5])
ROOT = Path(__file__).resolve().parents[2]
sys.argv = [sys.argv[0], NEW, HELPER, PYTHON]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def ok_post(case, target, body):
    r = case.raw(target, body)
    case.assertIn(r["status"], (200, 201), r["body"][:300])
    return json.loads(r["body"])


def probe(case):
    channels = case.route("/channels"); posts = case.route("/messages"); inbox = case.route("/me/inbox")
    ok_post(case, channels, {"path": "secret"}); ok_post(case, channels, {"path": "dev"})
    member = case.member(); mid = member[2]; owner = case.owner
    ch = case.sql("SELECT channel_id FROM channels WHERE workspace_id=? AND path=?", (case.ws, "secret"))[0][0]
    case.sql("UPDATE channels SET visibility='restricted' WHERE workspace_id=? AND channel_id=?", (case.ws, ch))
    case.sql("INSERT INTO channel_access VALUES(?,?,?)", (case.ws, ch, owner[2]))
    case.sql("INSERT INTO channel_access VALUES(?,?,?)", (case.ws, ch, mid))
    case.switch(owner)
    visible = ok_post(case, posts, {"channel": "dev", "text": f"@[{mid}] visible"})["message"]["id"]
    root = ok_post(case, posts, {"channel": "secret", "text": "root"})["message"]["id"]
    case.switch(member)
    case.req(inbox + "/follow", {"thread": root})
    # Keep a visible item around for the old binary to list and mark too.
    case.req(inbox + "/read", {"id": visible})
    case.sql("DELETE FROM channel_access WHERE workspace_id=? AND channel_id=? AND actor_id=?", (case.ws, ch, mid))
    case.switch(owner)
    hidden = ok_post(case, posts, {"re": root, "text": f"hidden @[{mid}]"})["message"]["id"]
    rows = case.sql("SELECT reasons_json,snoozed_until_ms FROM inbox WHERE workspace_id=? AND actor_id=? AND root_id=? AND reasons_json='[]'", (case.ws, mid, root))
    case.assertEqual(len(rows), 1, rows)
    case.assertEqual(rows[0][0], "[]")
    case.assertLess(rows[0][1], 0)

    # 92712d8 binary must handle the same database: list, mark, and post both
    # while the channel is hidden and after access returns before a read.
    case.binary = OLD
    case.switch(member)
    page = case.req(inbox)
    case.assertNotIn(root, [i["thread"] for i in page["items"]])
    marked = case.req(inbox + "/read", {"id": visible})["item"]
    case.assertEqual(marked["unread"], 0)
    case.switch(owner)
    denied = ok_post(case, posts, {"re": root, "text": "old hidden while denied"})["message"]["id"]
    case.assertIsNotNone(denied)
    case.sql("INSERT INTO channel_access VALUES(?,?,?)", (case.ws, ch, mid))
    after = ok_post(case, posts, {"re": root, "text": "old after restore"})["message"]["id"]
    case.switch(member)
    page = case.req(inbox)
    item = next(i for i in page["items"] if i["thread"] == root)
    case.assertEqual((item["unread"], item["last"]["id"]), (1, after))
    marked = case.req(inbox + "/read", {"id": root})["item"]
    case.assertEqual(marked["unread"], 0)

    # The new binary still reads the database after the old binary's writes.
    case.binary = NEW
    case.switch(member)
    page = case.req(inbox)
    item = next(i for i in page["items"] if i["thread"] == root)
    case.assertEqual((item["reasons"], item["unread"], item["unreadFrom"], item["last"]["id"]), (["mention", "thread"], 1, hidden, after))


def make_sqlite():
    base = load("rollback_base", ROOT / "tests/intake/test_native.py")
    class RollbackSqlite(base.Intake):
        def setUp(self):
            self.binary = NEW
            super().setUp()
        def test_rollback(self):
            probe(self)
    return RollbackSqlite


def run_sqlite():
    cls = make_sqlite()
    suite = unittest.TestSuite([cls("test_rollback")])
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)


def run_pg():
    # pg_native loads its own test_native module using the same argv fixture.
    pg = load("rollback_pg", ROOT / "tests/intake/pg_native.py")
    class RollbackPg(pg.PgIntake):
        def setUp(self):
            self.binary = NEW
            super().setUp()
        def test_rollback(self):
            probe(self)
    with pg.cluster(os.environ["D2_PG_NATIVE"]) as (cfg, data):
        RollbackPg.cfg = cfg; RollbackPg.data = Path(data)
        suite = unittest.TestSuite([RollbackPg("test_rollback")])
        raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)


if __name__ == "__main__":
    if PG:
        run_pg()
    else:
        run_sqlite()
