"""Actual root migrate command against a disposable single-user SQLite DB."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

exe = Path(sys.argv[1]).absolute()
os.umask(0o077)
with tempfile.TemporaryDirectory() as raw:
    root = Path(raw)
    db = root / "data" / "board.sqlite3"
    def run(mode, ok):
        res = subprocess.run([exe, "migrate"], cwd=root, env={"BOARD_DATA_DIR": str(root/"data"), "BOARD_MIGRATIONS": mode, "LD_LIBRARY_PATH":os.environ.get("LD_LIBRARY_PATH","")}, capture_output=True, timeout=60, text=True)
        assert (res.returncode == 0) == ok, (mode, res.returncode, res.stderr)
        assert str(root) not in res.stdout+res.stderr
        return res
    run("check",False)
    assert not db.exists()
    assert "applied 11" in run("auto", True).stdout
    assert db.is_file()
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT version,driver FROM schema_migrations").fetchall()==[(1,"sqlite"),(2,"sqlite"),(3,"sqlite"),(4,"sqlite"),(5,"sqlite"),(6,"sqlite"),(7,"sqlite"),(8,"sqlite"),(9,"sqlite"),(10,"sqlite"),(11,"sqlite")]
        c.execute("INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES('fixture-w','fixture','Fixture',1)")
    assert "applied 0" in run("check", True).stdout
    assert "applied 0" in run("auto", True).stdout
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT display_name FROM workspaces WHERE workspace_id='fixture-w'").fetchall()==[("Fixture",)]
        c.execute("UPDATE schema_migrations SET checksum=? WHERE version=1",("0"*64,))
    run("check",False)
    run("auto",False)
print("root SQLite migrate: clean install, check, idempotency, persisted row, tamper rejection PASS")
