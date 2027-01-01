#!/usr/bin/env python3
"""Disposable migration-12 design checks for SQLite and PostgreSQL 18.7.

Nothing here applies to a user database or changes product migration code.
The SQL lives under docs/bridge/migration-v12/ as the design package.  This
probe proves additive SQL, independence from Relay 11, repeat/interrupted apply
safety, and records what the live 0a0a9d7 binary does on the result.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time

REPO = Path(__file__).resolve().parents[3]
SQL_DIR = REPO / "docs" / "bridge" / "migration-v12"
SQLITE_SQL = SQL_DIR / "sqlite.sql"
POSTGRES_SQL = SQL_DIR / "postgres.sql"

RELAY11_SQLITE = "ALTER TABLE messages ADD COLUMN blind INTEGER NOT NULL DEFAULT 0 CHECK(blind IN (0,1))"
RELAY11_POSTGRES = "ALTER TABLE messages ADD COLUMN blind BOOLEAN NOT NULL DEFAULT FALSE"

SEED_SQLITE = [
    "INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES('w1','fixture','Fixture',1)",
    "INSERT INTO stream_heads(workspace_id) VALUES('w1')",
    "INSERT INTO users(user_id,active,display_name) VALUES('u1',1,'Owner')",
    "INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES('a1','human','u1','owner','Owner',NULL,1)",
    "INSERT INTO channels(workspace_id,channel_id,path,created_ms,visibility) VALUES('w1','c1','general',1,'workspace')",
    "INSERT INTO credentials(credential_id,actor_id,kind,audience,scopes_json,expires_ms,revoked_ms,digest_or_issuer_ref,workspace_id,grant_id) VALUES('cred1','a1','board-access','fixture','[]',9999999999999,NULL,'fixture-digest','w1',NULL)",
    "INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,root_id,reply_to_id,actor_id,credential_id,grant_id,on_behalf_of_user_id,text,created_ms,edited_ms,deleted,version,revision) VALUES('w1','m1','c1','t1',NULL,NULL,'a1','cred1',NULL,NULL,'before migration',1,NULL,0,1,1)",
]

SEED_POSTGRES = [
    "INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES('w1','fixture','Fixture',1)",
    "INSERT INTO stream_heads(workspace_id) VALUES('w1')",
    "INSERT INTO users(user_id,active,display_name) VALUES('u1',TRUE,'Owner')",
    "INSERT INTO actors(actor_id,kind,user_id,handle,display_name,avatar,active) VALUES('a1','human','u1','owner','Owner',NULL,TRUE)",
    "INSERT INTO channels(workspace_id,channel_id,path,created_ms,visibility) VALUES('w1','c1','general',1,'workspace')",
    "INSERT INTO credentials(credential_id,actor_id,kind,audience,scopes_json,expires_ms,revoked_ms,digest_or_issuer_ref,workspace_id,grant_id) VALUES('cred1','a1','board-access','fixture','[]',9999999999999,NULL,'fixture-digest','w1',NULL)",
    "INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,root_id,reply_to_id,actor_id,credential_id,grant_id,on_behalf_of_user_id,text,created_ms,edited_ms,deleted,version,revision) VALUES('w1','m1','c1','t1',NULL,NULL,'a1','cred1',NULL,NULL,'before migration',1,NULL,FALSE,1,1)",
]

BASE_SNAPSHOT_TABLES = [
    "workspaces", "stream_heads", "users", "actors", "channels", "credentials",
    "messages", "labels", "reactions", "attachments", "events", "idempotency",
    "memberships", "delegations",
]


def statements(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("--")]
    found = [part.strip() for part in "\n".join(lines).split(";") if part.strip()]
    assert found, path
    return found


def script_checksum(stmts: list[str], engine: str) -> str:
    buf = bytearray(f"board-migration/{engine}/v1".encode())
    buf.append(0)
    for st in stmts:
        b = st.encode()
        buf.extend(struct.pack(">Q", len(b)))
        buf.extend(b)
    return hashlib.sha256(buf).hexdigest()


SYNC_TABLES = {
    "sync_sources", "sync_channels", "sync_threads", "sync_targets",
    "sync_message_meta", "sync_links", "sync_actors", "sync_imports",
    "sync_inbound", "sync_outbound", "sync_cursors",
}


def expected_sync_objects(sqlite: bool) -> set[str]:
    assert sqlite
    return SYNC_TABLES | {
        "sync_channels_board", "sync_threads_board", "sync_targets_target",
        "sync_links_message", "sync_links_origin", "sync_links_copy",
        "sync_inbound_lane", "sync_outbound_ready",
    }


def sqlite_schema_objects(path: Path) -> set[str]:
    with sqlite3.connect(path) as db:
        return {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'")}


def sqlite_base_snapshot(path: Path) -> dict[str, object]:
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        schema = list(db.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_schema "
            "WHERE name NOT LIKE 'sqlite_%' AND name NOT LIKE 'sync_%' ORDER BY type,name,tbl_name"
        ))
        rows = {}
        for table in BASE_SNAPSHOT_TABLES:
            try:
                values = list(db.execute(f'SELECT * FROM "{table}" ORDER BY 1'))
            except sqlite3.OperationalError:
                values = []
            rows[table] = sorted([repr(v) for v in values])
        history = list(db.execute("SELECT version,driver,checksum FROM schema_migrations ORDER BY version"))
    return {"schema": schema, "rows": rows, "history": history}


def run_binary(binary: Path, action: str, cwd: Path, env: dict[str, str], timeout: int = 60) -> tuple[int, str, str]:
    p = subprocess.run([str(binary), action], cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def sqlite_env(root: Path, mode: str) -> dict[str, str]:
    return {
        "BOARD_DATA_DIR": str(root / "data"),
        "BOARD_MIGRATIONS": mode,
        "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
    }


def sqlite_seed_and_schema10(old_binary: Path, root: Path) -> tuple[Path, int]:
    root.mkdir(parents=True, exist_ok=True)
    rc, out, err = run_binary(old_binary, "migrate", root, sqlite_env(root, "auto"))
    assert rc == 0, (rc, out, err)
    assert "schema version 10" in out, out
    db = root / "data" / "board.sqlite3"
    with sqlite3.connect(db) as c:
        c.execute("PRAGMA foreign_keys=ON")
        for sql in SEED_SQLITE:
            c.execute(sql)
    return db, rc


def sqlite_apply_v12(db: Path, stmts: list[str], checksum: str, history: bool = True) -> bool:
    """Apply DDL and marker in one transaction. Return False when already at 12."""
    conn = sqlite3.connect(db, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        if history and conn.execute(
            "SELECT count(*) FROM schema_migrations WHERE version=12 AND driver='sqlite' AND checksum=?",
            (checksum,),
        ).fetchone()[0] == 1:
            return False
        conn.execute("BEGIN IMMEDIATE")
        try:
            for st in stmts:
                conn.execute(st)
            if history:
                conn.execute(
                    "INSERT INTO schema_migrations(version,driver,checksum,applied_ms) VALUES(12,'sqlite',?,0)",
                    (checksum,),
                )
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        return True
    finally:
        conn.close()


def sqlite_interrupt(db: Path, stmts: list[str]) -> tuple[int, str, str]:
    code = r'''
import json, os, sqlite3, sys
path, encoded = sys.argv[1], sys.argv[2]
stmts = json.loads(encoded)
c = sqlite3.connect(path, isolation_level=None)
c.execute("PRAGMA foreign_keys=ON")
c.execute("BEGIN IMMEDIATE")
for st in stmts[:6]:
    c.execute(st)
os._exit(23)
'''
    p = subprocess.run(
        [sys.executable, "-c", code, str(db), json.dumps(stmts[:6])],
        capture_output=True, text=True, timeout=30,
    )
    return p.returncode, p.stdout, p.stderr


def run_live_probe(binary: Path, cwd: Path, env: dict[str, str]) -> dict[str, object]:
    rc, out, err = run_binary(binary, "migrate", cwd, env)
    text = (out + err).strip()
    return {"exit": rc, "output": text}


def test_sqlite(old_binary: Path, work: Path, require_live_compatible: bool) -> dict[str, object]:
    stmts = statements(SQLITE_SQL)
    checksum = script_checksum(stmts, "sqlite")
    assert len(stmts) == 19, len(stmts)
    assert not any("blind" in s.lower() for s in stmts)
    assert all(s.lstrip().upper().startswith(("CREATE TABLE", "CREATE INDEX", "CREATE UNIQUE INDEX")) for s in stmts)

    result: dict[str, object] = {"engine": "sqlite", "statements": len(stmts), "script_checksum": checksum}

    # 1. Purely additive and independent of Relay 11.
    db, _ = sqlite_seed_and_schema10(old_binary, work / "sqlite-base")
    base_before = sqlite_base_snapshot(db)
    old_objects = sqlite_schema_objects(db)
    assert old_objects >= {"messages", "channels", "workspaces"}
    assert sqlite_apply_v12(db, stmts, checksum)
    base_after = sqlite_base_snapshot(db)
    assert base_after["schema"] == base_before["schema"], "existing schema objects changed"
    assert base_after["rows"] == base_before["rows"], "existing rows changed"
    assert base_after["history"][:10] == base_before["history"][:10]
    assert base_after["history"][-1][0] == 12
    new_objects = sqlite_schema_objects(db) - old_objects
    assert new_objects == expected_sync_objects(True), sorted(new_objects ^ expected_sync_objects(True))
    result["additive"] = True
    result["new_objects"] = len(new_objects)

    # 2. Idempotent history-aware apply; raw replay fails safely inside a transaction.
    before_repeat = sqlite_base_snapshot(db)
    assert sqlite_apply_v12(db, stmts, checksum) is False
    assert sqlite_base_snapshot(db) == before_repeat
    try:
        conn = sqlite3.connect(db, isolation_level=None)
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            for st in stmts:
                conn.execute(st)
            raise AssertionError("raw replay unexpectedly succeeded")
        except sqlite3.OperationalError:
            conn.execute("ROLLBACK")
        finally:
            conn.close()
    finally:
        assert sqlite_base_snapshot(db) == before_repeat
    result["repeat_safe"] = True

    # 3. Interrupted apply rolls back atomically and can be applied afterwards.
    db2, _ = sqlite_seed_and_schema10(old_binary, work / "sqlite-interrupt")
    before = sqlite_base_snapshot(db2)
    rc, _, _ = sqlite_interrupt(db2, stmts)
    assert rc == 23, rc
    assert sqlite_schema_objects(db2) == {r[1] for r in before["schema"]}  # no sync objects survived
    assert "sync_sources" not in sqlite_schema_objects(db2)
    assert sqlite_base_snapshot(db2) == before
    assert sqlite_apply_v12(db2, stmts, checksum)
    result["interrupt_safe"] = True

    # 4. Relay 11 applied first: same additive v12 succeeds and preserves Relay's column.
    db3, _ = sqlite_seed_and_schema10(old_binary, work / "sqlite-relay11")
    with sqlite3.connect(db3) as c:
        c.execute("PRAGMA foreign_keys=ON")
        c.execute(RELAY11_SQLITE)
        c.execute("INSERT INTO schema_migrations(version,driver,checksum,applied_ms) VALUES(11,'sqlite',?,0)", ("4" * 64,))
    assert sqlite_apply_v12(db3, stmts, checksum)
    with sqlite3.connect(db3) as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(messages)")]
        assert "blind" in cols
        assert c.execute("SELECT text FROM messages WHERE message_id='m1'").fetchone() == ("before migration",)
    result["after_relay11"] = True

    # 5. Live 0a0a9d7 probe on schema 12.
    live = run_live_probe(old_binary, work / "sqlite-base", sqlite_env(work / "sqlite-base", "check"))
    result["live_0a0a9d7"] = live
    result["live_0a0a9d7_compatible"] = live["exit"] == 0
    if require_live_compatible and live["exit"] != 0:
        raise AssertionError(f"live 0a0a9d7 refused schema 12: {live}")
    return result


def pg_env_from_config(root: Path, config: dict[str, str], dsn: str, mode: str) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(root),
        "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
        "BOARD_DATA_DIR": str(root / "data"),
        "BOARD_DB_DRIVER": "postgres",
        "BOARD_DB_URL": dsn,
        "BOARD_MIGRATIONS": mode,
    }


def pg_connect(cfg: dict[str, str], dbname: str | None = None):
    import psycopg
    return psycopg.connect(
        host=cfg["hostdir"] if "hostdir" in cfg else cfg["host"],
        hostaddr=cfg["hostaddr"], port=cfg["port"],
        dbname=dbname or cfg["database"], user=cfg["user"], password=cfg["password"],
        sslmode="verify-full", sslrootcert=cfg["ca"], channel_binding="require",
        autocommit=True, connect_timeout=5,
    )


def pg_catalog_snapshot(cfg: dict[str, str]) -> list[tuple]:
    with pg_connect(cfg) as db:
        rows = db.execute(
            "SELECT c.relkind,c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='public' AND c.relname NOT LIKE 'sync_%' ORDER BY c.relkind,c.relname"
        ).fetchall()
        schema = [tuple(r) for r in rows]
        return schema


def pg_base_snapshot(cfg: dict[str, str]) -> dict[str, object]:
    with pg_connect(cfg) as db:
        rows = {}
        for table in BASE_SNAPSHOT_TABLES:
            try:
                values = db.execute(f'SELECT * FROM public."{table}" ORDER BY 1').fetchall()
            except Exception:
                values = []
            rows[table] = sorted(repr(v) for v in values)
        history = db.execute(
            "SELECT version,driver,checksum FROM public.schema_migrations ORDER BY version"
        ).fetchall()
    return {"schema": pg_catalog_snapshot(cfg), "rows": rows, "history": history}


def pg_sync_relations(cfg: dict[str, str]) -> set[str]:
    with pg_connect(cfg) as db:
        rows = db.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='public' AND c.relkind='r' AND c.relname LIKE 'sync_%'"
        ).fetchall()
    return {r[0] for r in rows}


def pg_apply_v12(cfg: dict[str, str], stmts: list[str], checksum: str, history: bool = True) -> bool:
    with pg_connect(cfg) as db:
        db.autocommit = False
        # psycopg starts a transaction on first execute; commit/rollback explicitly.
        try:
            if history:
                row = db.execute(
                    "SELECT count(*) FROM public.schema_migrations WHERE version=12 AND driver='postgres' AND checksum=%s",
                    (checksum,),
                ).fetchone()
                if row[0] == 1:
                    db.rollback()
                    return False
            for st in stmts:
                db.execute(st)
            if history:
                db.execute(
                    "INSERT INTO public.schema_migrations(version,driver,checksum,applied_ms) VALUES(12,'postgres',%s,0)",
                    (checksum,),
                )
            db.commit()
            return True
        except BaseException:
            db.rollback()
            raise


def pg_interrupt(cfg: dict[str, str], stmts: list[str]) -> tuple[int, str, str]:
    code = r'''
import json, os, sys
import psycopg
cfg = json.loads(sys.argv[1])
stmts = json.loads(sys.argv[2])
with psycopg.connect(host=cfg["host"], hostaddr=cfg["hostaddr"], port=cfg["port"],
    dbname=cfg["database"], user=cfg["user"], password=cfg["password"],
    sslmode="verify-full", sslrootcert=cfg["ca"], channel_binding="require",
    autocommit=False, connect_timeout=5) as db:
    for st in stmts[:6]:
        db.execute(st)
    os._exit(23)
'''
    safe_cfg = {k: cfg[k] for k in ("host", "hostaddr", "port", "database", "user", "password", "ca")}
    env = os.environ.copy()
    p = subprocess.run(
        [sys.executable, "-c", code, json.dumps(safe_cfg), json.dumps(stmts[:6])],
        capture_output=True, text=True, timeout=30, env=env,
    )
    return p.returncode, p.stdout, p.stderr


def test_postgres(old_binary: Path, pg_native: Path, work: Path, require_live_compatible: bool) -> dict[str, object]:
    import psycopg
    from psycopg import sql as pgsql
    sys.path.insert(0, str(REPO / "tests" / "d2"))
    from fixture import cluster

    stmts = statements(POSTGRES_SQL)
    checksum = script_checksum(stmts, "postgres")
    assert len(stmts) == 19
    assert all(s.lstrip().upper().startswith(("CREATE TABLE", "CREATE INDEX", "CREATE UNIQUE INDEX")) for s in stmts)
    result: dict[str, object] = {"engine": "postgres", "statements": len(stmts), "script_checksum": checksum}

    with cluster(pg_native) as (admin, data):
        runtime = dict(admin, user="mig_runtime", database="mig_fixture", password=secrets.token_urlsafe(36))
        with psycopg.connect(
            host=admin["host"], hostaddr=admin["hostaddr"], port=admin["port"],
            dbname=admin["database"], user=admin["user"], password=admin["password"],
            sslmode="verify-full", sslrootcert=admin["ca"], channel_binding="require", autocommit=True,
        ) as db:
            db.execute(pgsql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                pgsql.Identifier(runtime["user"]), pgsql.Literal(runtime["password"])))
            db.execute(pgsql.SQL("CREATE DATABASE {} OWNER {}").format(
                pgsql.Identifier(runtime["database"]), pgsql.Identifier(runtime["user"])))
            db.execute(pgsql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(pgsql.Identifier(runtime["database"])))

        from urllib.parse import quote, urlencode
        dsn = (
            "postgresql://" + quote(runtime["user"], safe="") + ":" + quote(runtime["password"], safe="")
            + "@" + runtime["host"] + ":" + str(runtime["port"]) + "/" + runtime["database"]
            + "?" + urlencode({"hostaddr": runtime["hostaddr"], "sslmode": "verify-full", "sslrootcert": runtime["ca"]})
        )
        cfg = {k: runtime[k] for k in ("host", "hostaddr", "port", "database", "user", "password", "ca")}
        cfg["port"] = str(cfg["port"])

        # Create schema 10 with the live binary itself.
        root = work / "postgres-base"
        root.mkdir(parents=True, exist_ok=True)
        rc, out, err = run_binary(old_binary, "migrate", root, pg_env_from_config(root, cfg, dsn, "auto"))
        assert rc == 0, (rc, out, err)
        assert "schema version 10" in out, out
        with pg_connect(cfg) as db:
            for st in SEED_POSTGRES:
                db.execute(st)

        before_schema = pg_catalog_snapshot(cfg)
        before = pg_base_snapshot(cfg)
        assert pg_apply_v12(cfg, stmts, checksum)
        after = pg_base_snapshot(cfg)
        assert after["schema"] == before_schema, "existing PostgreSQL catalog objects changed"
        assert after["rows"] == before["rows"], "existing PostgreSQL rows changed"
        assert after["history"][:10] == before["history"][:10]
        assert after["history"][-1][0] == 12
        sync_rels = pg_sync_relations(cfg)
        assert sync_rels == SYNC_TABLES, sorted(sync_rels ^ SYNC_TABLES)
        result["additive"] = True
        result["new_relations"] = len(sync_rels)

        # Repeat: history-aware apply no-op; raw replay fails and rolls back unchanged.
        before_repeat = pg_base_snapshot(cfg)
        assert pg_apply_v12(cfg, stmts, checksum) is False
        assert pg_base_snapshot(cfg) == before_repeat
        rejected = False
        with pg_connect(cfg) as db:
            db.autocommit = False
            try:
                for st in stmts:
                    db.execute(st)
            except Exception:
                rejected = True
                db.rollback()
            else:
                db.rollback()
        assert rejected
        assert pg_base_snapshot(cfg) == before_repeat
        result["repeat_safe"] = True

        # Interrupted transaction rolls back; later full apply succeeds.
        # Use a fresh database in the same cluster for the interruption fixture.
        with psycopg.connect(
            host=admin["host"], hostaddr=admin["hostaddr"], port=admin["port"],
            dbname=admin["database"], user=admin["user"], password=admin["password"],
            sslmode="verify-full", sslrootcert=admin["ca"], channel_binding="require", autocommit=True,
        ) as db:
            db.execute(pgsql.SQL("CREATE DATABASE mig_interrupt OWNER {}").format(pgsql.Identifier(runtime["user"])))
            db.execute(pgsql.SQL("REVOKE ALL ON DATABASE mig_interrupt FROM PUBLIC"))
        cfg2 = dict(cfg, database="mig_interrupt")
        dsn2 = dsn.replace("/" + runtime["database"] + "?", "/mig_interrupt?")
        root2 = work / "postgres-interrupt"
        root2.mkdir(parents=True, exist_ok=True)
        rc, out, err = run_binary(old_binary, "migrate", root2, pg_env_from_config(root2, cfg2, dsn2, "auto"))
        assert rc == 0, (rc, out, err)
        with pg_connect(cfg2) as db:
            for st in SEED_POSTGRES:
                db.execute(st)
        before2 = pg_base_snapshot(cfg2)
        rc, _, _ = pg_interrupt(cfg2, stmts)
        assert rc == 23, rc
        assert pg_sync_relations(cfg2) == set()
        assert pg_base_snapshot(cfg2) == before2
        assert pg_apply_v12(cfg2, stmts, checksum)
        result["interrupt_safe"] = True

        # Relay 11 applied first (separate database).
        with psycopg.connect(
            host=admin["host"], hostaddr=admin["hostaddr"], port=admin["port"],
            dbname=admin["database"], user=admin["user"], password=admin["password"],
            sslmode="verify-full", sslrootcert=admin["ca"], channel_binding="require", autocommit=True,
        ) as db:
            db.execute(pgsql.SQL("CREATE DATABASE mig_relay11 OWNER {}").format(pgsql.Identifier(runtime["user"])))
            db.execute(pgsql.SQL("REVOKE ALL ON DATABASE mig_relay11 FROM PUBLIC"))
        cfg3 = dict(cfg, database="mig_relay11")
        dsn3 = dsn.replace("/" + runtime["database"] + "?", "/mig_relay11?")
        root3 = work / "postgres-relay11"
        root3.mkdir(parents=True, exist_ok=True)
        rc, out, err = run_binary(old_binary, "migrate", root3, pg_env_from_config(root3, cfg3, dsn3, "auto"))
        assert rc == 0, (rc, out, err)
        with pg_connect(cfg3) as db:
            for st in SEED_POSTGRES:
                db.execute(st)
            db.execute(RELAY11_POSTGRES)
            db.execute("INSERT INTO public.schema_migrations(version,driver,checksum,applied_ms) VALUES(11,'postgres',%s,0)", ("4" * 64,))
        assert pg_apply_v12(cfg3, stmts, checksum)
        with pg_connect(cfg3) as db:
            cols = [r[0] for r in db.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='messages' ORDER BY ordinal_position"
            ).fetchall()]
            assert "blind" in cols
            assert db.execute("SELECT text FROM public.messages WHERE message_id='m1'").fetchone() == ("before migration",)
        result["after_relay11"] = True

        # Live 0a0a9d7 on schema 12.
        live_env = pg_env_from_config(root, cfg, dsn, "check")
        live = run_live_probe(old_binary, root, live_env)
        result["live_0a0a9d7"] = live
        result["live_0a0a9d7_compatible"] = live["exit"] == 0
        if require_live_compatible and live["exit"] != 0:
            raise AssertionError(f"live 0a0a9d7 refused schema 12: {live}")
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--old-binary", type=Path, default=Path(os.environ.get("BRIDGE_LIVE_BINARY", "")))
    ap.add_argument("--pg-native", type=Path, default=Path(os.environ.get("D2_PG_NATIVE", "")))
    ap.add_argument("--engine", choices=["sqlite", "postgres", "both"], default="both")
    ap.add_argument("--scratch", type=Path, default=None)
    ap.add_argument("--require-live-compatible", action="store_true")
    args = ap.parse_args()
    if not args.old_binary or not str(args.old_binary):
        ap.error("--old-binary or BRIDGE_LIVE_BINARY is required")
    old_binary = args.old_binary.resolve()
    if not old_binary.is_file():
        ap.error(f"old binary not found: {old_binary}")
    if args.engine in ("postgres", "both"):
        if not args.pg_native or not str(args.pg_native):
            ap.error("--pg-native or D2_PG_NATIVE is required for PostgreSQL")
        if not Path(args.pg_native).is_dir():
            ap.error(f"pg native directory not found: {args.pg_native}")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=args.scratch, prefix="bridge-mig12-") as raw:
        work = Path(raw)
        reports = []
        if args.engine in ("sqlite", "both"):
            reports.append(test_sqlite(old_binary, work, args.require_live_compatible))
        if args.engine in ("postgres", "both"):
            reports.append(test_postgres(old_binary, Path(args.pg_native).resolve(), work, args.require_live_compatible))
    for report in reports:
        print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
