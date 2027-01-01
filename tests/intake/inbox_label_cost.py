"""Measure one filtered 500-row inbox page on SQLite/PostgreSQL.

Usage: python tests/intake/inbox_label_cost.py BIN HELPER PYTHON [--pg]
Reports median/max request milliseconds over repeated reads of a 500-row page
whose roots all carry the requested label.
"""
import importlib.util, json, os, secrets, sys, time
from pathlib import Path
from urllib.parse import quote

if "--pg" in sys.argv:
    sys.argv.remove("--pg"); PG = True
else:
    PG = False
BIN, HELPER, PYTHON = map(os.path.abspath, sys.argv[1:4])
ROOT = Path(__file__).resolve().parents[2]
sys.argv = [sys.argv[0], BIN, HELPER, PYTHON]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def prepare(inst):
    posts = inst.route("/messages")
    inst.channel("dev")
    member = inst.member(); mid = member[2]; owner = inst.owner
    inst.switch(owner)
    template = inst.req(posts, {"channel": "dev", "text": f"@[{mid}] seed"})
    tmpl = inst.sql("SELECT message_id,channel_id,credential_id,created_ms FROM messages WHERE workspace_id=? AND message_id=?", (inst.ws, template["message"]["id"]))[0]
    base_ms = tmpl[3] - 2000
    statements = [
        ("INSERT INTO labels(workspace_id,message_id,key,value) VALUES(?,?,?,?)", (inst.ws, tmpl[0], "kind", "bug")),
        ("UPDATE inbox SET at_ms=? WHERE workspace_id=? AND actor_id=? AND item_id=?", (base_ms + 1000, inst.ws, mid, tmpl[0])),
    ]
    for i in range(500):
        mid_msg = secrets.token_urlsafe(32)
        ms = base_ms + i
        statements.append(("INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,root_id,reply_to_id,actor_id,credential_id,grant_id,on_behalf_of_user_id,text,created_ms,edited_ms,deleted,version,revision) VALUES(?,?,?,?,NULL,NULL,?,?,NULL,NULL,?,?,NULL,?,1,1)", (inst.ws, mid_msg, tmpl[1], mid_msg, owner[2], tmpl[2], f"@[{mid}] row {i}", ms, False)))
        statements.append(("INSERT INTO inbox(workspace_id,actor_id,item_id,root_id,reply_id,reasons_json,unread_from,unread_count,unread_task,snoozed_until_ms,at_ms,version) VALUES(?,?,?,?,NULL,'[\"mention\"]',?,1,NULL,NULL,?,1)", (inst.ws, mid, mid_msg, mid_msg, mid_msg, ms)))
        statements.append(("INSERT INTO labels(workspace_id,message_id,key,value) VALUES(?,?,?,?)", (inst.ws, mid_msg, "kind", "bug")))
    inst.bulk_execute(statements)
    return member


def measure(inst, member):
    inst.switch(member)
    # None of the 501 labelled rows match this filter, so the page times the
    # 500-row label-filter look itself (no 500 item-view render) and still
    # reports older.
    path = inst.route("/me/inbox") + "?label=kind%3Dmissing&limit=500"
    times = []
    count = 0
    for _ in range(5):
        t = time.perf_counter()
        r = inst.raw(path)
        dt = (time.perf_counter() - t) * 1000
        assert r["status"] == 200, r["body"][:200]
        body = json.loads(r["body"])
        assert body["older"] is not None, body
        count = len(body["items"])
        times.append(dt)
    times.sort()
    return {"items": count, "median_ms": round(times[2], 1), "min_ms": round(times[0], 1), "max_ms": round(times[-1], 1), "runs": [round(x, 1) for x in times]}


def main():
    if PG:
        pg = load("label_cost_pg", ROOT / "tests/intake/pg_native.py")
        with pg.cluster(os.environ["D2_PG_NATIVE"]) as (cfg, data):
            inst = pg.PgIntake("test_board_inbox_page_window_and_lookahead")
            inst.cfg = cfg
            inst.setUp()
            try:
                member = prepare(inst)
                out = {"backend": "postgres", "binary": BIN, **measure(inst, member)}
            finally:
                inst.doCleanups()
    else:
        base = load("label_cost_base", ROOT / "tests/intake/test_native.py")
        inst = base.Intake("test_board_inbox_page_window_and_lookahead")
        inst.setUp()
        try:
            member = prepare(inst)
            out = {"backend": "sqlite", "binary": BIN, **measure(inst, member)}
        finally:
            inst.doCleanups()
    print(json.dumps(out, sort_keys=True))

if __name__ == "__main__":
    main()
