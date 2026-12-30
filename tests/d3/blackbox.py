"""Requires actual native test build; only disposable temporary SQLite DBs."""
import os
import pathlib
import select
import sqlite3
import subprocess
import sys
from provider_fixture import before_v4, after_v4
from can_fixture import before_v5, after_v5
from board_grant_fixture import before_v6, after_v6
from schema_fixture import after_v7, persisted_v7
from search_fixture import before_v8,repaired_v7,after_v8
from watch_schedule_fixture import after_v9
from profile_fixture import after_v10

binary, root = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
root.mkdir(mode=0o700)
os.umask(0o077)

def run(mode, path, expected=None):
    child = subprocess.run([binary, mode, path], capture_output=True, text=True, timeout=30)
    if expected is not None:
        assert child.returncode == 0 and child.stdout.strip() == expected, child
    else:
        assert child.returncode != 0, child
    return child

def connect(path):
    return sqlite3.connect(path, timeout=3)

def history(path):
    with connect(path) as db:
        return db.execute("SELECT version,driver,checksum FROM schema_migrations ORDER BY version").fetchall()

path = root / "board.sqlite"
run("check", path)
assert not path.exists()
run("auto", path, "ok 1 1")
assert path.stat().st_mode & 0o777 == 0o600
assert history(path) == [(1,"sqlite","100538f90a96369565862fc5ef6cea231b6675ed25b3b8687f8c988c415f5100")]
lock = root / "board.sqlite.board.lock"
lock_inode = lock.stat().st_ino
run("check", path, "ok 1 0")
run("auto", path, "ok 1 0")
assert lock.stat().st_ino == lock_inode
with connect(path) as db:
    db.execute("INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES('w','w','test',1)")

# A real second process races while the first has uncommitted DDL and marker.
# SIGKILL bypasses normal rollback/cleanup and SQLite must recover on reopen.
first = subprocess.Popen([binary,"pause",path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
try:
    readable,_,_ = select.select([first.stdout],[],[],30)
    assert readable and first.stdout.readline().strip() == "paused", "fixture failed to reach commit gate"
    assert first.poll() is None
    run("auto", path)
    assert len(history(path)) == 1
    with connect(path) as db:
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='d3_upgrade_fixture'").fetchall()
finally:
    if first.poll() is None:
        first.kill()
    first.communicate(timeout=10)
run("check", path, "ok 1 0")
assert lock.stat().st_ino == lock_inode
with connect(path) as db:
    assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='d3_upgrade_fixture'").fetchall()
    assert db.execute("SELECT display_name FROM workspaces WHERE workspace_id='w'").fetchone() == ("test",)
run("upgrade", path, "ok 2 1")
run("upgrade", path, "ok 2 0")
run("auto", path) # old binary cannot silently downgrade v2
assert history(path)[1] == (2,"sqlite","c9140c6835a1da6fef0611b22e220b12dd44274a55527afbf77f0b50a823abd5")
with connect(path) as db:
    assert db.execute("SELECT label FROM d3_upgrade_fixture").fetchone() == ("upgrade",)
    assert db.execute("SELECT display_name FROM workspaces WHERE workspace_id='w'").fetchone() == ("test",)

# Independent disposable installations to test every failure path.
def tamper(name, sql):
    dbpath = root / (name+".sqlite")
    run("auto",dbpath,"ok 1 1")
    with connect(dbpath) as db:
        db.execute(sql)
    run("check",dbpath)
    run("auto",dbpath)

tamper("checksum",
       "UPDATE schema_migrations SET checksum='"+"0"*64+"'")
tamper("missing","DELETE FROM schema_migrations")
tamper("newer","INSERT INTO schema_migrations VALUES(3,'sqlite','"+ "a"*64 +"',0)")
tamper("schema","CREATE TABLE unexpected(id INTEGER PRIMARY KEY)")
tamper("foreign_key","INSERT INTO stream_heads(workspace_id) VALUES('missing')")
unversioned=root/"unversioned.sqlite"
with connect(unversioned) as db:
    db.execute("CREATE TABLE user_data(x)")
    db.execute("INSERT INTO user_data VALUES('preserve')")
run("auto",unversioned)
with connect(unversioned) as db:
    assert db.execute("SELECT x FROM user_data").fetchone() == ("preserve",)
link=root/"symlink.sqlite"
link.symlink_to(path)
run("auto",link)
hard=root/"hardlink.sqlite"
hard.hardlink_to(path)
run("auto",hard)
hard.unlink()
unsafe=root/"unsafe.sqlite"
(root/"unsafe.sqlite.board.lock").symlink_to(lock)
run("auto",unsafe)
badwal=root/"badwal.sqlite"
(root/"badwal.sqlite-wal").mkdir()
run("auto",badwal)
print("D3 native clean install/reopen, real-process exclusion, SIGKILL rollback, data preservation, checksums/schema checks, and unsafe paths passed")

# Actual shipped v2 then v3 refresh upgrade, not the synthetic fixture.
v2 = root/"actual-v2.sqlite"
run("auto",v2,"ok 1 1")
with connect(v2) as db:
    db.execute("INSERT INTO workspaces VALUES('preserved','preserved','Preserved',1)")
run("v2-check",v2)
paused_v2=subprocess.Popen([binary,"v2-pause",v2],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
try:
    readable,_,_=select.select([paused_v2.stdout],[],[],30)
    assert readable and paused_v2.stdout.readline().strip()=="paused"
    assert len(history(v2))==1
    with connect(v2) as db:
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='mcp_oauth_clients'").fetchall()
finally:
    if paused_v2.poll() is None:paused_v2.kill()
    paused_v2.communicate(timeout=10)
run("check",v2,"ok 1 0")
run("v2",v2,"ok 2 1")
run("v2-check",v2,"ok 2 0")
old_history=[(1,"sqlite","100538f90a96369565862fc5ef6cea231b6675ed25b3b8687f8c988c415f5100"),(2,"sqlite","4637f4507f5761abaae8ff88b010a1cb1d7dad40c191429ca8c22b563f1ad843")]
assert history(v2)==old_history
run("production-check",v2)
paused=subprocess.Popen([binary,"production-pause",v2],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
try:
    readable,_,_=select.select([paused.stdout],[],[],30)
    assert readable and paused.stdout.readline().strip()=="paused"
    assert history(v2)==old_history
    with connect(v2) as db:
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='mcp_oauth_refresh_families'").fetchall()
finally:
    if paused.poll() is None: paused.kill()
    paused.communicate(timeout=10)
run("v2-check",v2,"ok 2 0")
run("v3",v2,"ok 3 1")
run("v3-check",v2,"ok 3 0")
run("v3",v2,"ok 3 0")
run("v2-check",v2) # old version cannot serve v3
assert history(v2)==old_history+[(3,"sqlite","46cce120d69900dc1abc683e7563c0210d4b43219053e86a99d06281a034889f")]
with connect(v2) as db:
    assert db.execute("SELECT display_name FROM workspaces WHERE workspace_id='preserved'").fetchone()==("Preserved",)
    assert db.execute("SELECT count(*) FROM mcp_oauth_refresh_families").fetchone()==(0,)
    db.execute("PRAGMA foreign_keys=ON")
    before_v4(db, sqlite3.IntegrityError)
run("v4-check",v2)  # v3 cannot serve until v4 is applied
run("v4",v2,"ok 4 1")
run("v4-check",v2,"ok 4 0")
run("v4",v2,"ok 4 0")
run("v3-check",v2)  # no downgrade
assert history(v2)[-1]==(4,"sqlite","d4a43679f3d0477e2e068cc887c510e6b286f987560b685f789ea4d75572b02c")
with connect(v2) as db:
    db.execute("PRAGMA foreign_keys=ON")
    after_v4(db, sqlite3.IntegrityError)
    before_v5(db)
    # This legacy shape was rejected by the v4 server, not a broad grant.
    db.execute("INSERT INTO delegation_channels VALUES('w5','open','old')")
run("v5",v2)
run("v4-check",v2,"ok 4 0")
with connect(v2) as db:
    assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='grant_can_rules'").fetchall()
    db.execute("DELETE FROM delegation_channels WHERE workspace_id='w5' AND grant_id='open'")
run("v5-check",v2)
run("v5",v2,"ok 5 1")
run("v4-check",v2)
run("v5-check",v2,"ok 5 0")
assert history(v2)[-1]==(5,"sqlite","4f60f34ebcc14a2eed846bc40b6092fba7eb5fd02317e4eff13b63089eefdae7")
with connect(v2) as db:
    db.execute("PRAGMA foreign_keys=ON")
    after_v5(db)
    before_v6(db)
# A v6 seed encountering an exhausted authorization epoch must roll back
# its DDL, inserted grants and history together.
run("v6",v2)
run("v5-check",v2,"ok 5 0")
with connect(v2) as db:
    assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='board_grants'").fetchall()
    db.execute("UPDATE stream_heads SET auth_epoch=9 WHERE workspace_id='w5'")
run("v6-check",v2)
run("v6",v2,"ok 6 1")
run("v5-check",v2)
run("v6-check",v2,"ok 6 0")
assert history(v2)[-1]==(6,"sqlite","43ae587c416775609ad023f267fcdd5b77bce4c6e6cc4c0ef3233cf9e534606c")
with connect(v2) as db:
    db.execute("PRAGMA foreign_keys=ON")
    after_v6(db)
    assert db.execute("PRAGMA foreign_key_check").fetchall()==[]
run("v7-check",v2)
run("v7",v2,"ok 7 1")
run("v6-check",v2)
run("v7-check",v2,"ok 7 0")
assert history(v2)[-1]==(7,"sqlite","a18b0cf93f39038c32c3941898187c372bad351a62c3c968e447c075950b1886")
with connect(v2) as db:
    db.execute("PRAGMA foreign_keys=ON")
    after_v7(db,sqlite3.IntegrityError)
    before_v8(db,False)
old_history=history(v2)
run("v8",v2)
assert history(v2)==old_history
run("v7-check",v2,"ok 7 0")
with connect(v2) as db:repaired_v7(db,False)
run("v8-check",v2)
run("v8",v2,"ok 8 1")
run("v7-check",v2)
run("v8-check",v2,"ok 8 0")
assert history(v2)[-1]==(8,"sqlite","cfbd2ce2aa31428ab43e55f7820a6acedeabf2fe5f1a0a258a73adf63b35a7de")
with connect(v2) as db:after_v8(db,False)
old_history=history(v2)
run("v8",v2,"ok 8 0")
assert history(v2)==old_history
with connect(v2) as db:
    persisted_v7(db)
    after_v8(db,False)
    assert db.execute("SELECT COUNT(*) FROM board_grants WHERE workspace_id='w5'").fetchone()==(0,)
old_history=history(v2)
run("v9-check",v2)
run("v9",v2,"ok 9 1")
assert history(v2)==old_history+[(9,"sqlite","8d05b37b1523c46b9fca948f076aeacc706c69329631ebc62831f5eaaef87b4f")]
run("v8-check",v2)
run("v9-check",v2,"ok 9 0")
with connect(v2) as db:
    after_v8(db,False)
    for table in ("watch_registrations","watch_specs","watch_matches","scheduled_posts","scheduled_messages"):
        assert db.execute("SELECT COUNT(*) FROM "+table).fetchone()==(0,)
    after_v9(db,sqlite3.IntegrityError,False)
old_history=history(v2)
run("production-check",v2)
run("production",v2,"ok 10 1")
assert history(v2)==old_history+[(10,"sqlite","1216c7b9e6cffaa9a1e35686916fc3200a03c01b0a667a54706d01e0f5506af6")]
run("v9-check",v2)
run("production-check",v2,"ok 10 0")
with connect(v2) as db:
    after_v10(db,sqlite3.IntegrityError,False)
    db.execute("DROP TABLE workspace_profiles")
run("production-check",v2)
run("production",v2)
print("D3 native SQLite v2→v3→v4→v5→v6→v7→v8→v9→v10 upgrade, atomic seed rollback, old binary rejection, durable seed removal, exact catalog tamper rejection PASS")

fresh6=root/"fresh-v6.sqlite"
run("production-check",fresh6)
run("production",fresh6,"ok 10 10")
run("production-check",fresh6,"ok 10 0")
with connect(fresh6) as db:
    assert db.execute("SELECT COUNT(*) FROM board_grants").fetchone()==(0,)
