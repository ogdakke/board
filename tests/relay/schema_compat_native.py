#!/usr/bin/env python3
"""Schema-10 compatibility release checks against disposable SQLite/PostgreSQL.

This candidate remains schema 10. It accepts only the two named additive
future schemas (11 messages.blind, 12 Bridge sync records) by exact recorded
checksum and exact final catalog fingerprint; every other newer schema, any
checksum drift, or any catalog drift must fail before serving. The future DDL
below exists only as disposable test-fixture setup, never in this release's
migration manifest. No production database or credential is used.
"""
import argparse
import hashlib
import json
import os
import secrets
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urlencode

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/d2"))
import bench

SQLITE_V11 = ["ALTER TABLE messages ADD COLUMN blind INTEGER NOT NULL DEFAULT 0 CHECK(blind IN (0,1))"]
PG_V11 = ["ALTER TABLE messages ADD COLUMN blind BOOLEAN NOT NULL DEFAULT FALSE"]
SQLITE_V13 = ["CREATE TABLE direct_uploads(workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id), upload_id TEXT NOT NULL, owner_actor_id TEXT NOT NULL REFERENCES actors(actor_id), object_key TEXT NOT NULL UNIQUE, name TEXT NOT NULL, media_type TEXT NOT NULL, expected_size INTEGER NOT NULL CHECK(expected_size>0), expected_checksum TEXT CHECK(length(expected_checksum)=64), size INTEGER CHECK(size>=0), checksum TEXT CHECK(length(checksum)=64), status TEXT NOT NULL CHECK(status IN ('pending','finished','linked','orphan','deleted')), expires_ms INTEGER NOT NULL, created_ms INTEGER NOT NULL, PRIMARY KEY(workspace_id,upload_id))"]
PG_V13 = ['CREATE TABLE direct_uploads(workspace_id TEXT COLLATE "C" NOT NULL REFERENCES workspaces(workspace_id), upload_id TEXT COLLATE "C" NOT NULL, owner_actor_id TEXT COLLATE "C" NOT NULL REFERENCES actors(actor_id), object_key TEXT COLLATE "C" NOT NULL UNIQUE, name TEXT COLLATE "C" NOT NULL, media_type TEXT COLLATE "C" NOT NULL, expected_size BIGINT NOT NULL CHECK(expected_size>0), expected_checksum TEXT COLLATE "C" CHECK(length(expected_checksum)=64), size BIGINT CHECK(size>=0), checksum TEXT COLLATE "C" CHECK(length(checksum)=64), status TEXT COLLATE "C" NOT NULL CHECK(status IN (\'pending\',\'finished\',\'linked\',\'orphan\',\'deleted\')), expires_ms BIGINT NOT NULL, created_ms BIGINT NOT NULL, PRIMARY KEY(workspace_id,upload_id))']
CHECKS = {
    "sqlite": {
        11: ("4d4205ba9731afe843311efe84b3c9cb5e1012a3bbc19029f8f2c67f524bb70a", "9f6eb2e6dacf845d9103223819e0de074f3ad751c820ec2a7897abfb768c1099"),
        12: ("968050df6ace88bd143c87fc16ba96e3be269f6108e5786502e4eb2a8d940b5e", "31bc02386d7ec01482469143f6ab87226773e7c1a5e021ac6db15bc5ee2663cb"),
        13: ("9b42a8de368c2afc81923120edac9248a6290c812cd3129d8fc5d42e4a44b5ec", "622e85cf382dc01eb68c1123f73f7f66b3d709726702d45d7183e85a0a02341c"),
    },
    "postgres": {
        11: ("cdbd0be3a3174407c03d2bba09a3d600ab18a218e6ccaa75cd37074441722c92", "5058b52a0b12934c765c7755ea037b0841d9f35d122d06219a05751d8c615532"),
        12: ("c11fab7ca4c16d486a7cf32a07cc7f084eb3eb8b86160c5cb37bd6f8b459f661", "18b3dff6d636e95757073e463a07c33986b2a09a4a090ae2f0bb78a4152dcb98"),
        13: ("2e1b5d1e2d43fdd5dc43e855488b251372c29d2557a8375212938c7e5e93489c", "47522cf6d8cd484657f64442896773ee0a536e9c485110ab467f0ef59bb46057"),
    },
}

SQLITE_V12 = [
    'CREATE TABLE sync_entries(workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id), principal_id TEXT NOT NULL, key TEXT NOT NULL, platform TEXT NOT NULL, PRIMARY KEY(workspace_id,principal_id,key))',
    'CREATE TABLE sync_registrations(workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id), principal_id TEXT NOT NULL, url TEXT, watch_json TEXT NOT NULL, sync_json TEXT NOT NULL, hash TEXT NOT NULL, PRIMARY KEY(workspace_id,principal_id))',
    "CREATE TABLE sync_message_meta(workspace_id TEXT NOT NULL, message_id TEXT NOT NULL, no_sync INTEGER NOT NULL DEFAULT 0 CHECK(no_sync IN (0,1)), origin_json TEXT, from_key TEXT, imported_by TEXT, links_json TEXT NOT NULL DEFAULT '[]', PRIMARY KEY(workspace_id,message_id), FOREIGN KEY(workspace_id,message_id) REFERENCES messages(workspace_id,message_id))",
    'CREATE TABLE sync_external_actors(workspace_id TEXT NOT NULL, actor_id TEXT NOT NULL, principal_id TEXT NOT NULL, external_id TEXT NOT NULL, platform TEXT NOT NULL, person TEXT, handle TEXT NOT NULL, name TEXT NOT NULL, avatar TEXT, via_name TEXT NOT NULL, is_bot INTEGER NOT NULL DEFAULT 0 CHECK(is_bot IN (0,1)), PRIMARY KEY(workspace_id,actor_id))',
    "CREATE TABLE sync_targets(workspace_id TEXT NOT NULL, board_thread TEXT NOT NULL, target TEXT NOT NULL, target_kind TEXT NOT NULL CHECK(target_kind IN ('channel','thread')), external_thread TEXT, owner_principal TEXT NOT NULL, created_ms INTEGER NOT NULL CHECK(created_ms>=0), PRIMARY KEY(workspace_id,board_thread,target))",
    'CREATE INDEX sync_targets_target ON sync_targets(workspace_id,target)',
    'CREATE TABLE sync_external_threads(workspace_id TEXT NOT NULL, external_thread TEXT NOT NULL, board_thread TEXT NOT NULL, owner_principal TEXT NOT NULL, PRIMARY KEY(workspace_id,external_thread))',
    'CREATE TABLE sync_external_messages(workspace_id TEXT NOT NULL, external_thread TEXT NOT NULL, external_message TEXT NOT NULL, message_id TEXT NOT NULL, PRIMARY KEY(workspace_id,external_thread,external_message), FOREIGN KEY(workspace_id,message_id) REFERENCES messages(workspace_id,message_id))',
    "CREATE TABLE sync_copies(workspace_id TEXT NOT NULL, message_id TEXT NOT NULL, target TEXT NOT NULL, owner_principal TEXT NOT NULL, external_thread TEXT NOT NULL, external_message TEXT NOT NULL, files_state TEXT NOT NULL DEFAULT 'unknown' CHECK(files_state IN ('unknown','refused','stored')), files_json TEXT NOT NULL DEFAULT '[]', PRIMARY KEY(workspace_id,message_id,target), FOREIGN KEY(workspace_id,message_id) REFERENCES messages(workspace_id,message_id))",
    'CREATE TABLE sync_failures(workspace_id TEXT NOT NULL, message_id TEXT NOT NULL, target TEXT NOT NULL, error TEXT NOT NULL, PRIMARY KEY(workspace_id,message_id,target), FOREIGN KEY(workspace_id,message_id) REFERENCES messages(workspace_id,message_id))',
    'CREATE TABLE sync_imports(workspace_id TEXT NOT NULL, principal_id TEXT NOT NULL, client_id TEXT NOT NULL, message_id TEXT NOT NULL, author_actor TEXT NOT NULL, channel_id TEXT NOT NULL, root_id TEXT, reply_to_id TEXT, PRIMARY KEY(workspace_id,principal_id,client_id), FOREIGN KEY(workspace_id,message_id) REFERENCES messages(workspace_id,message_id))',
    'CREATE TABLE sync_inbox_events(workspace_id TEXT NOT NULL, owner_principal TEXT NOT NULL, key TEXT NOT NULL, event_id TEXT NOT NULL, channel TEXT NOT NULL, thread TEXT NOT NULL, subthread TEXT, event_json TEXT NOT NULL, raw_json TEXT NOT NULL, created_ms INTEGER NOT NULL CHECK(created_ms>=0), acked_ms INTEGER, failed INTEGER NOT NULL DEFAULT 0 CHECK(failed IN (0,1)), lease_token TEXT, lease_until_ms INTEGER, attempt INTEGER NOT NULL DEFAULT 0 CHECK(attempt>=0), available_ms INTEGER NOT NULL CHECK(available_ms>=0), PRIMARY KEY(workspace_id,owner_principal,key,event_id))',
    'CREATE INDEX sync_inbox_lane ON sync_inbox_events(workspace_id,owner_principal,key,thread,created_ms,event_id)',
]

PG_V12 = [
    'CREATE TABLE sync_entries(workspace_id TEXT COLLATE "C" NOT NULL REFERENCES workspaces(workspace_id), principal_id TEXT COLLATE "C" NOT NULL, key TEXT COLLATE "C" NOT NULL, platform TEXT COLLATE "C" NOT NULL, PRIMARY KEY(workspace_id,principal_id,key))',
    'CREATE TABLE sync_registrations(workspace_id TEXT COLLATE "C" NOT NULL REFERENCES workspaces(workspace_id), principal_id TEXT COLLATE "C" NOT NULL, url TEXT COLLATE "C", watch_json TEXT COLLATE "C" NOT NULL, sync_json TEXT COLLATE "C" NOT NULL, hash TEXT COLLATE "C" NOT NULL, PRIMARY KEY(workspace_id,principal_id))',
    'CREATE TABLE sync_message_meta(workspace_id TEXT COLLATE "C" NOT NULL, message_id TEXT COLLATE "C" NOT NULL, no_sync BOOLEAN NOT NULL DEFAULT FALSE, origin_json TEXT COLLATE "C", from_key TEXT COLLATE "C", imported_by TEXT COLLATE "C", links_json TEXT COLLATE "C" NOT NULL DEFAULT \'[]\', PRIMARY KEY(workspace_id,message_id), FOREIGN KEY(workspace_id,message_id) REFERENCES messages(workspace_id,message_id))',
    'CREATE TABLE sync_external_actors(workspace_id TEXT COLLATE "C" NOT NULL, actor_id TEXT COLLATE "C" NOT NULL, principal_id TEXT COLLATE "C" NOT NULL, external_id TEXT COLLATE "C" NOT NULL, platform TEXT COLLATE "C" NOT NULL, person TEXT COLLATE "C", handle TEXT COLLATE "C" NOT NULL, name TEXT COLLATE "C" NOT NULL, avatar TEXT COLLATE "C", via_name TEXT COLLATE "C" NOT NULL, is_bot BOOLEAN NOT NULL DEFAULT FALSE, PRIMARY KEY(workspace_id,actor_id))',
    'CREATE TABLE sync_targets(workspace_id TEXT COLLATE "C" NOT NULL, board_thread TEXT COLLATE "C" NOT NULL, target TEXT COLLATE "C" NOT NULL, target_kind TEXT COLLATE "C" NOT NULL CHECK(target_kind IN (\'channel\',\'thread\')), external_thread TEXT COLLATE "C", owner_principal TEXT COLLATE "C" NOT NULL, created_ms BIGINT NOT NULL CHECK(created_ms>=0), PRIMARY KEY(workspace_id,board_thread,target))',
    'CREATE INDEX sync_targets_target ON sync_targets(workspace_id,target)',
    'CREATE TABLE sync_external_threads(workspace_id TEXT COLLATE "C" NOT NULL, external_thread TEXT COLLATE "C" NOT NULL, board_thread TEXT COLLATE "C" NOT NULL, owner_principal TEXT COLLATE "C" NOT NULL, PRIMARY KEY(workspace_id,external_thread))',
    'CREATE TABLE sync_external_messages(workspace_id TEXT COLLATE "C" NOT NULL, external_thread TEXT COLLATE "C" NOT NULL, external_message TEXT COLLATE "C" NOT NULL, message_id TEXT COLLATE "C" NOT NULL, PRIMARY KEY(workspace_id,external_thread,external_message), FOREIGN KEY(workspace_id,message_id) REFERENCES messages(workspace_id,message_id))',
    'CREATE TABLE sync_copies(workspace_id TEXT COLLATE "C" NOT NULL, message_id TEXT COLLATE "C" NOT NULL, target TEXT COLLATE "C" NOT NULL, owner_principal TEXT COLLATE "C" NOT NULL, external_thread TEXT COLLATE "C" NOT NULL, external_message TEXT COLLATE "C" NOT NULL, files_state TEXT COLLATE "C" NOT NULL DEFAULT \'unknown\' CHECK(files_state IN (\'unknown\',\'refused\',\'stored\')), files_json TEXT COLLATE "C" NOT NULL DEFAULT \'[]\', PRIMARY KEY(workspace_id,message_id,target), FOREIGN KEY(workspace_id,message_id) REFERENCES messages(workspace_id,message_id))',
    'CREATE TABLE sync_failures(workspace_id TEXT COLLATE "C" NOT NULL, message_id TEXT COLLATE "C" NOT NULL, target TEXT COLLATE "C" NOT NULL, error TEXT COLLATE "C" NOT NULL, PRIMARY KEY(workspace_id,message_id,target), FOREIGN KEY(workspace_id,message_id) REFERENCES messages(workspace_id,message_id))',
    'CREATE TABLE sync_imports(workspace_id TEXT COLLATE "C" NOT NULL, principal_id TEXT COLLATE "C" NOT NULL, client_id TEXT COLLATE "C" NOT NULL, message_id TEXT COLLATE "C" NOT NULL, author_actor TEXT COLLATE "C" NOT NULL, channel_id TEXT COLLATE "C" NOT NULL, root_id TEXT COLLATE "C", reply_to_id TEXT COLLATE "C", PRIMARY KEY(workspace_id,principal_id,client_id), FOREIGN KEY(workspace_id,message_id) REFERENCES messages(workspace_id,message_id))',
    'CREATE TABLE sync_inbox_events(workspace_id TEXT COLLATE "C" NOT NULL, owner_principal TEXT COLLATE "C" NOT NULL, key TEXT COLLATE "C" NOT NULL, event_id TEXT COLLATE "C" NOT NULL, channel TEXT COLLATE "C" NOT NULL, thread TEXT COLLATE "C" NOT NULL, subthread TEXT COLLATE "C", event_json TEXT COLLATE "C" NOT NULL, raw_json TEXT COLLATE "C" NOT NULL, created_ms BIGINT NOT NULL CHECK(created_ms>=0), acked_ms BIGINT, failed BOOLEAN NOT NULL DEFAULT FALSE, lease_token TEXT COLLATE "C", lease_until_ms BIGINT, attempt BIGINT NOT NULL DEFAULT 0 CHECK(attempt>=0), available_ms BIGINT NOT NULL CHECK(available_ms>=0), PRIMARY KEY(workspace_id,owner_principal,key,event_id))',
    'CREATE INDEX sync_inbox_lane ON sync_inbox_events(workspace_id,owner_principal,key,thread,created_ms,event_id)',
]


def digest(domain, values):
    h = hashlib.sha256(domain.encode() + b"\0")
    for value in values:
        b = value.encode()
        h.update(struct.pack(">Q", len(b)))
        h.update(b)
    return h.hexdigest()


def assert_fixture_hashes():
    for driver in ("sqlite", "postgres"):
        assert digest(f"board-migration/{driver}/v1", SQLITE_V11 if driver == "sqlite" else PG_V11) == CHECKS[driver][11][0]
        assert digest(f"board-migration/{driver}/v1", SQLITE_V12 if driver == "sqlite" else PG_V12) == CHECKS[driver][12][0]
        assert digest(f"board-migration/{driver}/v1", SQLITE_V13 if driver == "sqlite" else PG_V13) == CHECKS[driver][13][0]


def literal(value):
    return "'" + str(value).replace("'", "''") + "'"


@contextmanager
def pg_cluster(base):
    from fixture import cluster
    from psycopg import sql
    import psycopg

    with cluster(base) as (admin, _):
        def admin_conn():
            return psycopg.connect(host=admin["host"], hostaddr=admin["hostaddr"], port=admin["port"],
                dbname=admin["database"], user=admin["user"], password=admin["password"],
                sslmode="verify-full", sslrootcert=admin["ca"], channel_binding="require", autocommit=True)

        runtime = dict(admin, user="plasma_runtime", password=secrets.token_urlsafe(36))
        with admin_conn() as db:
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(runtime["user"]), sql.Literal(runtime["password"])))

        def create_db(name):
            with admin_conn() as db:
                db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(name), sql.Identifier(runtime["user"])))
                db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
            dsn = ("postgresql://" + quote(runtime["user"], safe="") + ":" +
                quote(runtime["password"], safe="") + "@" + runtime["host"] + ":" +
                str(runtime["port"]) + "/" + name + "?" + urlencode({
                    "hostaddr": runtime["hostaddr"], "sslmode": "verify-full",
                    "sslrootcert": runtime["ca"],
                }))
            return {"BOARD_DB_DRIVER": "postgres", "BOARD_DB_URL": dsn}

        def connect_db(name):
            cfg = dict(runtime, database=name)
            return psycopg.connect(host=cfg["host"], hostaddr=cfg["hostaddr"], port=cfg["port"],
                dbname=name, user=cfg["user"], password=cfg["password"],
                sslmode="verify-full", sslrootcert=cfg["ca"], channel_binding="require", autocommit=True)

        yield create_db, connect_db


class Fixture:
    def __init__(self, kind, binary, provider, root, envdb, pg_connect=None, pg_name=None):
        self.kind = kind
        self.binary = Path(binary)
        self.provider = Path(provider)
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.envdb = dict(envdb)
        self.pg_connect = pg_connect
        self.pg_name = pg_name
        self.port = bench.free_port()
        self.dbpath = self.root / "data" / "board.sqlite3"
        self.google_secret = secrets.token_urlsafe(32)
        self.session_key = secrets.token_urlsafe(32)
        self.cursor_key = secrets.token_urlsafe(32)

    def env(self, mode="auto"):
        return {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.root),
            "BOARD_DATA_DIR": str(self.root / "data"), **self.envdb,
            "BOARD_STORAGE_DRIVER": "local", "BOARD_BIND": "127.0.0.1",
            "BOARD_PORT": str(self.port), "BOARD_PUBLIC_URL": f"http://127.0.0.1:{self.port}",
            "BOARD_AUTH_PROVIDER_ROOT": str(self.provider),
            "BOARD_GOOGLE_CLIENT_ID": "compat-fixture",
            "BOARD_GOOGLE_CLIENT_SECRET": self.google_secret,
            "BOARD_AUTH_SESSION_KEY": self.session_key, "BOARD_AUTH_CURSOR_KEY": self.cursor_key,
            "BOARD_MIGRATIONS": mode, "BOARD_REQUEST_TIMEOUT_SECONDS": "30", "BLOOD_WORKERS": "8",
        }

    @contextmanager
    def connection(self):
        if self.kind == "sqlite":
            con = sqlite3.connect(self.dbpath, timeout=5)
            try:
                yield con
                con.commit()
            finally:
                con.close()
        else:
            con = self.pg_connect(self.pg_name)
            try:
                yield con
            finally:
                con.close()

    def init(self):
        result = self.run_migrate("auto")
        assert result.returncode == 0 and result.stdout.strip() == "migration: schema version 10, applied 10", (
            result.returncode, result.stdout, result.stderr)

    def run_migrate(self, mode):
        return subprocess.run([str(self.binary), "migrate"], cwd=self.root, env=self.env(mode),
            capture_output=True, text=True, timeout=60)

    def assert_migrate(self, mode, version):
        result = self.run_migrate(mode)
        assert result.returncode == 0 and result.stdout.strip() == f"migration: schema version {version}, applied 0", (
            mode, result.returncode, result.stdout, result.stderr)

    def apply_statements(self, statements, version, checksum, driver=None):
        driver = driver or self.kind
        with self.connection() as con:
            for statement in statements:
                con.execute(statement)
            self.insert_history_with(con, version, checksum, driver)

    def insert_history(self, version, checksum, driver=None):
        with self.connection() as con:
            self.insert_history_with(con, version, checksum, driver or self.kind)

    def insert_history_with(self, con, version, checksum, driver):
        con.execute("INSERT INTO schema_migrations(version,driver,checksum,applied_ms) VALUES(" +
            f"{int(version)},{literal(driver)},{literal(checksum)},{int(time.time()*1000)})")

    def apply_v11(self):
        self.apply_statements(SQLITE_V11 if self.kind == "sqlite" else PG_V11, 11, CHECKS[self.kind][11][0])

    def apply_v12(self, statements=None):
        if statements is None:
            statements = SQLITE_V12 if self.kind == "sqlite" else PG_V12
        self.apply_statements(statements, 12, CHECKS[self.kind][12][0])

    def apply_v13(self, statements=None):
        if statements is None:
            statements = SQLITE_V13 if self.kind == "sqlite" else PG_V13
        self.apply_statements(statements, 13, CHECKS[self.kind][13][0])

    def blind(self, message_id):
        with self.connection() as con:
            row = con.execute("SELECT blind FROM messages WHERE message_id=" + literal(message_id)).fetchone()
        assert row is not None, "fixture message not found"
        return bool(int(row[0]))

    @contextmanager
    def serving(self, mode):
        with bench.process([self.binary, "serve"], self.root, self.env(mode), self.port, 60, grace=25) as (proc, *_):
            yield proc
        assert proc.returncode == 0, proc.returncode

    def assert_server_rejected(self, mode="auto"):
        try:
            result = subprocess.run([str(self.binary), "serve"], cwd=self.root, env=self.env(mode),
                capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            raise AssertionError("server accepted an incompatible schema and stayed up") from None
        if self.kind == "sqlite":
            assert result.returncode == 78 and "serve: SCHEMA_MISMATCH" in result.stderr, (
                mode, result.returncode, result.stdout, result.stderr)
        else:
            assert result.returncode in (70, 78) and (
                "serve: SCHEMA_MISMATCH" in result.stderr or
                "serve: POSTGRES_GUARD_START_FAILED" in result.stderr or
                "serve: POSTGRES_GUARD_FAILED" in result.stderr), (
                mode, result.returncode, result.stdout, result.stderr)

    def assert_rejected(self, mode, stdout=None, stderr=None):
        result = self.run_migrate(mode)
        assert result.returncode == 78, (mode, result.returncode, result.stdout, result.stderr)
        if stdout is not None:
            assert stdout in result.stdout, (mode, result.stdout, result.stderr)
        if stderr is not None:
            assert stderr in result.stderr, (mode, result.stdout, result.stderr)


def bootstrap(fixture):
    return bench.operator(fixture.binary, "bootstrap-owner", fixture.root, fixture.env("auto"), 60).decode().strip()


def positive(kind, fixture, browser=None):
    fixture.init()
    fixture.assert_migrate("check", 10)
    proof = bootstrap(fixture)
    with fixture.serving("auto"):
        browser = bench.Browser(fixture.port)
        base, _ = browser.login(proof, 60)
        base_chans = base + "/channels"
        posts = base + "/messages"
        browser.json_call(base_chans, "POST", {"path": "compat"})
        seed = browser.json_call(posts, "POST", {
            "channel": "compat", "text": "seed-v10", "id": "seed-v10"})["message"]
        assert seed["id"] and "blind" not in seed
    # Named additive schema 11: messages.blind.
    fixture.apply_v11()
    fixture.assert_migrate("check", 11)
    fixture.assert_migrate("auto", 11)
    with fixture.serving("check"):
        old = browser.json_call(base + "/messages/" + quote(seed["id"], safe=""))
        assert old["message"]["text"] == "seed-v10"
        listed = browser.json_call(posts + "?channel=compat")
        assert any(m["id"] == seed["id"] for m in listed["messages"])
        written11 = browser.json_call(posts, "POST", {
            "channel": "compat", "text": "v11-write", "id": "compat-v11"})["message"]
        assert written11["id"]
        assert fixture.blind(seed["id"]) is False
        assert fixture.blind(written11["id"]) is False
    # Named additive schema 12: Bridge sync records after schema 11.
    fixture.apply_v12()
    fixture.assert_migrate("check", 12)
    fixture.assert_migrate("auto", 12)
    with fixture.connection() as con:
        assert con.execute("SELECT count(*) FROM sync_entries").fetchone()[0] == 0
    with fixture.serving("auto"):
        assert browser.json_call(base + "/messages/" + quote(seed["id"], safe=""))["message"]["text"] == "seed-v10"
        assert browser.json_call(base + "/messages/" + quote(written11["id"], safe=""))["message"]["text"] == "v11-write"
        written12 = browser.json_call(posts, "POST", {
            "channel": "compat", "text": "v12-write", "id": "compat-v12"})["message"]
        assert written12["id"]
        assert fixture.blind(seed["id"]) is False
        assert fixture.blind(written11["id"]) is False
        assert fixture.blind(written12["id"]) is False
    # Named additive schema 13: Catalog direct_uploads quarantine.
    fixture.apply_v13()
    fixture.assert_migrate("check", 13)
    fixture.assert_migrate("auto", 13)
    with fixture.connection() as con:
        assert con.execute("SELECT count(*) FROM direct_uploads").fetchone()[0] == 0
    with fixture.serving("auto"):
        assert browser.json_call(base + "/messages/" + quote(seed["id"], safe=""))["message"]["text"] == "seed-v10"
        assert browser.json_call(base + "/messages/" + quote(written11["id"], safe=""))["message"]["text"] == "v11-write"
        assert browser.json_call(base + "/messages/" + quote(written12["id"], safe=""))["message"]["text"] == "v12-write"
        written13 = browser.json_call(posts, "POST", {
            "channel": "compat", "text": "v13-write", "id": "compat-v13"})["message"]
        assert written13["id"]
        assert fixture.blind(seed["id"]) is False
        assert fixture.blind(written11["id"]) is False
        assert fixture.blind(written12["id"]) is False
        assert fixture.blind(written13["id"]) is False
    with fixture.serving("check"):
        listed = browser.json_call(posts + "?channel=compat")
        assert {m["id"] for m in listed["messages"]} == {seed["id"], written11["id"], written12["id"], written13["id"]}
        assert all("blind" not in m for m in listed["messages"])
    return {"schema10_seed_blind": False, "schema11_write_blind": False, "schema12_write_blind": False, "schema13_write_blind": False}


def negatives(kind, new_fixture):
    results = []
    def fresh(name):
        case = new_fixture(name)
        case.init()
        return case

    # Unknown schema 14 is never treated as a generic newer database.
    case = fresh("negative-unknown-14")
    case.apply_v11(); case.apply_v12(); case.apply_v13(); case.insert_history(14, "a" * 64)
    case.assert_rejected("check", stdout="migration: NEWER_SCHEMA current 14 app 13")
    case.assert_rejected("auto", stdout="migration: NEWER_SCHEMA current 14 app 13")
    case.assert_server_rejected("auto")
    results.append("unknown14")

    # Recorded checksum drift for named schema 11 fails without catalog trust.
    case = fresh("negative-checksum-11")
    with case.connection() as con:
        for statement in (SQLITE_V11 if kind == "sqlite" else PG_V11):
            con.execute(statement)
    case.insert_history(11, "0" * 64)
    case.assert_rejected("check", stderr="migration: SCHEMA_MISMATCH")
    case.assert_rejected("auto", stderr="migration: SCHEMA_MISMATCH")
    results.append("checksum11")

    # Exact recorded checksum cannot substitute for the exact v11 catalog.
    case = fresh("negative-missing-ddl-11")
    case.insert_history(11, CHECKS[kind][11][0])
    case.assert_rejected("check", stderr="migration: SCHEMA_MISMATCH")
    case.assert_server_rejected("auto")
    results.append("missing_ddl11")

    # Named v12 requires all sync statements; partial DDL changes the catalog.
    case = fresh("negative-missing-ddl-12")
    case.apply_v11()
    v12 = SQLITE_V12 if kind == "sqlite" else PG_V12
    case.apply_v12(v12[:-1])
    case.assert_rejected("check", stderr="migration: SCHEMA_MISMATCH")
    case.assert_rejected("auto", stderr="migration: SCHEMA_MISMATCH")
    results.append("missing_ddl12")

    # Named v13 requires direct_uploads; omitting it changes the catalog.
    case = fresh("negative-missing-ddl-13")
    case.apply_v11(); case.apply_v12(); case.insert_history(13, CHECKS[kind][13][0])
    case.assert_rejected("check", stderr="migration: SCHEMA_MISMATCH")
    case.assert_rejected("auto", stderr="migration: SCHEMA_MISMATCH")
    results.append("missing_ddl13")

    # Even after exact v11/v12/v13 fixtures, an extra catalog object is rejected.
    case = fresh("negative-extra-object-13")
    case.apply_v11(); case.apply_v12(); case.apply_v13()
    with case.connection() as con:
        con.execute("CREATE TABLE unexpected_compat_object(id INTEGER PRIMARY KEY)")
    case.assert_rejected("check", stderr="migration: SCHEMA_MISMATCH")
    case.assert_rejected("auto", stderr="migration: SCHEMA_MISMATCH")
    results.append("extra_object13")

    # Version gaps are rejected rather than filled or treated as newer.
    case = fresh("negative-gap-12")
    case.apply_v11(); case.insert_history(13, CHECKS[kind][13][0])
    case.assert_rejected("check", stderr="migration: SCHEMA_MISMATCH")
    case.assert_rejected("auto", stderr="migration: SCHEMA_MISMATCH")
    results.append("gap12")
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--venv", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--pg", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    assert_fixture_hashes()
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw)
        provider = base / "provider"
        provider.mkdir(mode=0o700)
        bench.create_fixture_provider(SimpleNamespace(
            fixture_repo=repo, fixture_venv=args.venv.resolve(), revision=args.revision), provider)
        sqlite_root = base / "sqlite"
        driver_cases = [("sqlite", None, None)]
        if args.pg:
            pg_context = pg_cluster(args.pg.resolve())
            create_pg_db, connect_pg_db = pg_context.__enter__()
            driver_cases.append(("postgres", create_pg_db, connect_pg_db))
        else:
            pg_context = None
            create_pg_db = connect_pg_db = None
        try:
            for kind, create_db, connect_db in driver_cases:
                def new_fixture(name):
                    root = base / kind / name
                    root.mkdir(mode=0o700, parents=True, exist_ok=True)
                    if kind == "sqlite":
                        return Fixture(kind, args.binary, provider, root, {"BOARD_DB_DRIVER": "sqlite"})
                    dbname = "compat_" + name.replace("-", "_")
                    envdb = create_db(dbname)
                    return Fixture(kind, args.binary, provider, root, envdb, connect_db, dbname)

                main_case = new_fixture("positive")
                evidence = positive(kind, main_case)
                rejected = negatives(kind, new_fixture)
                print(json.dumps({"schemaCompat": kind, "writes": evidence, "rejected": rejected}), flush=True)
        finally:
            if pg_context is not None:
                pg_context.__exit__(None, None, None)


if __name__ == "__main__":
    main()
