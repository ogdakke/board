#!/usr/bin/env python3
"""SQLite safety-net checks for the trusted request-pool connection.

Disposable local databases only. No production files or credentials.
"""
import http.client
import json
import os
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EXE = Path(sys.argv[1]).resolve()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def request(port, route, method="GET", timeout=1):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request(method, route)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def migrated(root):
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(root),
        "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
        "BOARD_DATA_DIR": str(root / "data"),
        "BOARD_DB_DRIVER": "sqlite",
        "BOARD_MIGRATIONS": "auto",
    }
    result = subprocess.run(
        [EXE, "migrate"], cwd=root, env=env, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0 and "schema version 10" in result.stdout, result
    return root / "data" / "board.sqlite3"


def serve_env(root, port):
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(root),
        "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
        "BOARD_DATA_DIR": str(root / "data"),
        "BOARD_DB_DRIVER": "sqlite",
        "BOARD_STORAGE_DRIVER": "local",
        "BOARD_BIND": "127.0.0.1",
        "BOARD_PORT": str(port),
        "BOARD_PUBLIC_URL": f"http://127.0.0.1:{port}",
        "BOARD_AUTH_PROVIDER": "local",
        "BOARD_LOCAL_SIGN_IN_KEY": secrets.token_urlsafe(32),
        "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
        "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
        "BOARD_MIGRATIONS": "auto",
        "BOARD_REQUEST_TIMEOUT_SECONDS": "30",
        "BLOOD_WORKERS": "8",
    }


def checkpoint(db):
    with sqlite3.connect(db, timeout=5) as connection:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def index_leaf_pages(data, page_size, root):
    page_type = data[(root - 1) * page_size]
    if page_type == 0x0A:
        return [root]
    assert page_type == 0x02, hex(page_type)
    base = (root - 1) * page_size
    cells = int.from_bytes(data[base + 3:base + 5], "big")
    children = [int.from_bytes(data[base + 8:base + 12], "big")]
    for i in range(cells):
        cell = int.from_bytes(data[base + 12 + 2 * i:base + 14 + 2 * i], "big")
        children.append(int.from_bytes(data[base + cell:base + cell + 4], "big"))
    pages = []
    for child in children:
        pages.extend(index_leaf_pages(data, page_size, child))
    return pages


def patch_secondary_index(db, index, old, new):
    """Reword one secondary-index entry in place, leaving the table row intact."""
    assert len(old) == len(new) and old != new
    data = bytearray(db.read_bytes())
    page_size = int.from_bytes(data[16:18], "big")
    page_size = 65536 if page_size in (0, 1) else page_size
    with sqlite3.connect(db, timeout=5) as connection:
        root = connection.execute(
            "SELECT rootpage FROM sqlite_schema WHERE type='index' AND name=?", (index,)
        ).fetchone()[0]
    hits = []
    for page in index_leaf_pages(data, page_size, root):
        base = (page - 1) * page_size
        at = data.find(old, base, base + page_size)
        if at >= 0:
            hits.append((page, at))
    assert len(hits) == 1, hits
    page, at = hits[0]
    data[at:at + len(old)] = new
    base = (page - 1) * page_size
    with db.open("r+b") as handle:
        handle.seek(base)
        handle.write(data[base:base + page_size])
        handle.flush()
        os.fsync(handle.fileno())
    return page, at, root


def startup_refuses(root, env):
    port = int(env["BOARD_PORT"])
    process = subprocess.Popen(
        [EXE, "serve"], cwd=root, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        start_new_session=True,
    )
    accepted = False
    try:
        deadline = time.monotonic() + 15
        while process.poll() is None and time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.05):
                    accepted = True
            except OSError:
                pass
            time.sleep(0.01)
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
        stdout, stderr = process.communicate(timeout=5)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)
    assert not accepted, "listener accepted a request before schema refusal"
    assert process.returncode == 78, (process.returncode, stdout, stderr)
    assert stdout == "", stdout
    assert stderr.strip() == "serve: SCHEMA_MISMATCH", stderr
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))
    return {"exit": process.returncode, "code": stderr.strip(), "accepted": accepted}


def wait_ready(process, port, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"serve exited before ready: {process.returncode}")
        try:
            if request(port, "/health/ready") == (200, b'{"state":"ready"}'):
                return
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(0.02)
    raise TimeoutError("serve did not become ready")


def stop_server(process):
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=20)
    return process.returncode


def test_secondary_index_startup_refusal():
    with tempfile.TemporaryDirectory(prefix="sqlite-safety-index-") as raw:
        root = Path(raw)
        db = migrated(root)
        old = b"~safety-startup-index-marker"
        new = b"~safety-startup-index-markes"
        with sqlite3.connect(db, timeout=5) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(
                "INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) "
                "VALUES('safety-w','safety-w','Safety',1)"
            )
            connection.execute(
                "INSERT INTO stream_heads(workspace_id,last_seq,last_wall_ms) "
                "VALUES('safety-w',1,1)"
            )
            connection.execute(
                "INSERT INTO events(workspace_id,seq,event_id,kind,channel_id,actor_id,"
                "occurred_ms,subject_type,subject_id,data_json,policy_ref) "
                "VALUES('safety-w',1,'safety-startup-event',?,NULL,'actor',1,'thread','s','{}','p')",
                (old.decode(),),
            )
        checkpoint(db)
        with sqlite3.connect(db, timeout=5) as connection:
            assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        page, _, rootpage = patch_secondary_index(db, "events_kind", old, new)
        with sqlite3.connect(db, timeout=5) as connection:
            integrity = connection.execute("PRAGMA integrity_check").fetchall()
            stored_kind = connection.execute(
                "SELECT kind FROM events NOT INDEXED WHERE event_id='safety-startup-event'"
            ).fetchone()[0]
            missing = connection.execute(
                "SELECT seq FROM events INDEXED BY events_kind "
                "WHERE workspace_id='safety-w' AND kind=? AND seq=1",
                (old.decode(),),
            ).fetchall()
            extra = connection.execute(
                "SELECT seq FROM events INDEXED BY events_kind "
                "WHERE workspace_id='safety-w' AND kind=? AND seq=1",
                (new.decode(),),
            ).fetchall()
            not_in_table = connection.execute(
                "SELECT count(*) FROM events NOT INDEXED WHERE kind=?", (new.decode(),)
            ).fetchone()[0]
        assert integrity != [("ok",)] and any("events_kind" in row[0] for row in integrity)
        assert stored_kind == old.decode()
        # One original index entry is missing and one bogus entry is extra; row count is unchanged.
        assert missing == [] and extra == [(1,)] and not_in_table == 0, (missing, extra, not_in_table)
        port = free_port()
        refusal = startup_refuses(root, serve_env(root, port))
        return {**refusal, "index": "events_kind", "page": page, "rootpage": rootpage}


def test_foreign_key_startup_refusal():
    with tempfile.TemporaryDirectory(prefix="sqlite-safety-fk-") as raw:
        root = Path(raw)
        db = migrated(root)
        with sqlite3.connect(db, timeout=5) as connection:
            connection.execute(
                "INSERT INTO stream_heads(workspace_id,last_seq,last_wall_ms) "
                "VALUES('missing-workspace',1,1)"
            )
        checkpoint(db)
        with sqlite3.connect(db, timeout=5) as connection:
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        assert violations and violations[0][0] == "stream_heads", violations
        port = free_port()
        refusal = startup_refuses(root, serve_env(root, port))
        return {**refusal, "foreignKeyViolations": len(violations)}


def test_lifecycle_lock_overlap():
    with tempfile.TemporaryDirectory(prefix="sqlite-safety-lock-") as raw:
        root = Path(raw)
        migrated(root)
        port1, port2 = free_port(), free_port()
        env1 = serve_env(root, port1)
        env2 = dict(env1, BOARD_PORT=str(port2), BOARD_PUBLIC_URL=f"http://127.0.0.1:{port2}")
        first = subprocess.Popen(
            [EXE, "serve"], cwd=root, env=env1, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
        second = None
        replacement = None
        try:
            wait_ready(first, port1)
            assert request(port1, "/api/session")[0] == 200
            lock = root / "data" / "board.sqlite3.board.lock"
            inode = lock.stat().st_ino
            second = subprocess.Popen(
                [EXE, "serve"], cwd=root, env=env2, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                start_new_session=True,
            )
            accepted = False
            deadline = time.monotonic() + 10
            while second.poll() is None and time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", port2), timeout=0.05):
                        accepted = True
                except OSError:
                    pass
                time.sleep(0.01)
            if second.poll() is None:
                os.killpg(second.pid, signal.SIGKILL)
            stdout2, stderr2 = second.communicate(timeout=5)
            assert not accepted
            assert second.returncode == 75, (second.returncode, stdout2, stderr2)
            assert stdout2 == "" and stderr2.strip() == "serve: ALREADY_RUNNING", stderr2
            assert request(port1, "/health/ready") == (200, b'{"state":"ready"}')
            assert first.poll() is None and lock.stat().st_ino == inode
            assert stop_server(first) == 0
            assert lock.stat().st_ino == inode
            replacement = subprocess.Popen(
                [EXE, "serve"], cwd=root, env=env2, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
            )
            wait_ready(replacement, port2)
            assert lock.stat().st_ino == inode
            assert stop_server(replacement) == 0
            return {
                "secondExit": second.returncode,
                "secondCode": stderr2.strip(),
                "firstStayedReady": True,
                "replacementReadyAfterRelease": True,
                "lockInodeStable": True,
            }
        finally:
            for process in (replacement, second, first):
                if process is not None and process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)


def source_open_audit():
    opens = []
    for path in sorted((REPO / "src").rglob("*.blood")):
        relative = str(path.relative_to(REPO))
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "sql.sqlite.Open(" in line:
                opens.append({
                    "path": relative,
                    "line": line_number,
                    "trusted": "trusted:true" in line,
                    "source": line.strip(),
                })
    by_path = {}
    for entry in opens:
        by_path[entry["path"]] = by_path.get(entry["path"], 0) + 1
    assert by_path == {
        "src/main.blood": 1,
        "src/runtime/server.blood": 5,
        "src/runtime/stdio/stdio.blood": 1,
    }, by_path
    trusted = [entry for entry in opens if entry["trusted"]]
    assert len(trusted) == 1 and trusted[0]["path"] == "src/runtime/server.blood", trusted
    server_lines = (REPO / "src/runtime/server.blood").read_text(encoding="utf-8").splitlines()
    at = trusted[0]["line"] - 1
    assert "route_db(" in "\n".join(server_lines[at:at + 4])
    for entry in opens:
        if entry is not trusted[0]:
            assert "trusted" not in entry["source"], entry
    return opens


def main():
    os.umask(0o077)
    index = test_secondary_index_startup_refusal()
    fk = test_foreign_key_startup_refusal()
    overlap = test_lifecycle_lock_overlap()
    opens = source_open_audit()
    print(json.dumps({
        "sqliteSafety": "pass",
        "startupSecondaryIndex": index,
        "startupForeignKey": fk,
        "lifecycleLock": overlap,
        "sqliteOpenPaths": opens,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
