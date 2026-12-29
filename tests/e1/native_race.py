"""Drive actual compiled E1 native process; inject SQLite engine failure."""
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

exe, db = map(Path, sys.argv[1:])
def call(action):
    subprocess.run([exe, action, db], check=True)

call("setup")
with sqlite3.connect(db) as conn:
    assert conn.execute("SELECT message_id FROM search_documents ORDER BY message_id").fetchall() == [("one",),("two",)]
    conn.execute(
        """CREATE TRIGGER fixture_fail_idempotency BEFORE INSERT ON idempotency
        WHEN NEW.idempotency_key='fail-idem'
        BEGIN SELECT RAISE(ABORT,'fixture failure after event append'); END"""
    )
call("idem-fail")
with sqlite3.connect(db) as conn:
    conn.execute("DROP TRIGGER fixture_fail_idempotency")
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE message_id='never'").fetchone() == (0,)
    assert conn.execute("SELECT COUNT(*) FROM events WHERE subject_id='never'").fetchone() == (0,)
    assert conn.execute("SELECT COUNT(*) FROM search_documents WHERE message_id='never'").fetchone() == (0,)
    assert conn.execute("SELECT last_seq, retention_floor FROM stream_heads WHERE workspace_id='alpha'").fetchone() == (2,1)
# Keep an actual competing database write lock while both native
# requests start; they must wait, not allocate a position independently.
with sqlite3.connect(db) as conn:
    conn.execute("BEGIN IMMEDIATE")
    a = subprocess.Popen([exe,"race-a",db])
    b = subprocess.Popen([exe,"race-b",db])
    time.sleep(0.05)
    assert a.poll() is None and b.poll() is None
assert a.wait(timeout=10) == 0
assert b.wait(timeout=10) == 0
call("inspect")
with sqlite3.connect(db) as conn:
    head, floor = conn.execute("SELECT last_seq, retention_floor FROM stream_heads WHERE workspace_id='alpha'").fetchone()
    assert (head, floor) == (3,1)
    events = conn.execute("SELECT seq,event_id,subject_id,data_json FROM events ORDER BY seq").fetchall()
    assert [row[0] for row in events] == [2,3]
    assert len({row[1] for row in events}) == 2
    for _, _, subject, payload in events:
        assert json.loads(payload) == {"rootId": subject, "parentId": None, "version": 1}
        assert conn.execute("SELECT count(*) FROM messages WHERE message_id=?",(subject,)).fetchone() == (1,)
    assert conn.execute("SELECT count(*) FROM messages WHERE message_id LIKE 'three-%'").fetchone() == (1,)
    assert conn.execute("SELECT count(*) FROM idempotency WHERE idempotency_key='race'").fetchone() == (1,)
    assert conn.execute("SELECT count(*) FROM search_documents WHERE message_id LIKE 'three-%'").fetchone() == (1,)
print("E1 native rollback/restart/contention pass")
