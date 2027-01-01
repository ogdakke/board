#!/usr/bin/env python3
"""Schema-10 compatibility checks against disposable SQLite/PostgreSQL.

The compatible binary remains schema 10 and applies zero migrations. It may
start on the single named additive future schema 11 (messages.blind) only when
the recorded checksum and final catalog fingerprint both match exactly. Every
other newer version, checksum alteration, catalog drift or history gap fails
before serving. No production database or credential is used.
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
CHECKS = {
    "sqlite": (11, "4d4205ba9731afe843311efe84b3c9cb5e1012a3bbc19029f8f2c67f524bb70a",
               "9f6eb2e6dacf845d9103223819e0de074f3ad751c820ec2a7897abfb768c1099"),
    "postgres": (11, "cdbd0be3a3174407c03d2bba09a3d600ab18a218e6ccaa75cd37074441722c92",
                 "5058b52a0b12934c765c7755ea037b0841d9f35d122d06219a05751d8c615532"),
}


def digest(domain, values):
    h = hashlib.sha256(domain.encode() + b"\0")
    for value in values:
        b = value.encode()
        h.update(struct.pack(">Q", len(b)))
        h.update(b)
    return h.hexdigest()


def assert_fixture_hashes():
    for driver in ("sqlite", "postgres"):
        statements = SQLITE_V11 if driver == "sqlite" else PG_V11
        assert digest(f"board-migration/{driver}/v1", statements) == CHECKS[driver][1]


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

    def run_migrate(self, mode):
        return subprocess.run([str(self.binary), "migrate"], cwd=self.root, env=self.env(mode),
            capture_output=True, text=True, timeout=60)

    def run_binary_migrate(self, binary, mode):
        return subprocess.run([str(binary), "migrate"], cwd=self.root, env=self.env(mode),
            capture_output=True, text=True, timeout=60)

    def init(self):
        result = self.run_migrate("auto")
        assert result.returncode == 0 and result.stdout.strip() == "migration: schema version 10, applied 10", (
            result.returncode, result.stdout, result.stderr)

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
        self.apply_statements(SQLITE_V11 if self.kind == "sqlite" else PG_V11, 11, CHECKS[self.kind][1])

    def blind(self, message_id):
        with self.connection() as con:
            row = con.execute("SELECT blind FROM messages WHERE message_id=" + literal(message_id)).fetchone()
        assert row is not None, "fixture message not found"
        return bool(int(row[0]))

    @contextmanager
    def serving(self, mode, binary=None):
        binary = Path(binary or self.binary)
        with bench.process([binary, "serve"], self.root, self.env(mode), self.port, 60, grace=25) as (proc, *_):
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


def read_message(browser, base, mid):
    return browser.json_call(base + "/messages/" + quote(mid, safe=""))["message"]


def post_message(browser, base, channel, text, key):
    return browser.json_call(base + "/messages", "POST", {
        "channel": channel, "text": text, "id": key})["message"]


def positive(kind, fixture, old_binary=None, newer_binary=None):
    fixture.init()
    fixture.assert_migrate("check", 10)
    proof = bootstrap(fixture)
    browser = bench.Browser(fixture.port)
    base = None
    ids = {}

    # Schema 10: start, write, read, restart, read again.
    with fixture.serving("auto"):
        base, _ = browser.login(proof, 60)
        browser.json_call(base + "/channels", "POST", {"path": "compat"})
        ids["seed"] = post_message(browser, base, "compat", "seed-v10", "seed-v10")["id"]
        ids["v10"] = post_message(browser, base, "compat", "v10-write", "compat-v10")["id"]
    with fixture.serving("check"):
        assert read_message(browser, base, ids["seed"])["text"] == "seed-v10"
        assert read_message(browser, base, ids["v10"])["text"] == "v10-write"
        ids["v10b"] = post_message(browser, base, "compat", "v10-restart-write", "compat-v10b")["id"]

    # Optional pre-change schema-10 binary writes on the same schema-10 DB,
    # followed by a start of this compat binary reading that write.
    old_write_verified = False
    if old_binary:
        with fixture.serving("auto", binary=old_binary):
            ids["old"] = post_message(browser, base, "compat", "old-binary-write", "compat-old")["id"]
        with fixture.serving("check"):
            assert read_message(browser, base, ids["old"])["text"] == "old-binary-write"
        old_write_verified = True

    # Named additive schema 11: messages.blind.
    fixture.apply_v11()
    fixture.assert_migrate("check", 11)
    fixture.assert_migrate("auto", 11)
    with fixture.serving("check"):
        for key in ("seed", "v10", "v10b"):
            assert read_message(browser, base, ids[key])["text"] == {
                "seed": "seed-v10", "v10": "v10-write", "v10b": "v10-restart-write"}[key]
        if old_write_verified:
            assert read_message(browser, base, ids["old"])["text"] == "old-binary-write"
        ids["v11"] = post_message(browser, base, "compat", "v11-write", "compat-v11")["id"]
        assert fixture.blind(ids["seed"]) is False
        assert fixture.blind(ids["v11"]) is False
    # Restart and write again on the same accepted schema.
    with fixture.serving("auto"):
        assert read_message(browser, base, ids["v11"])["text"] == "v11-write"
        ids["v11b"] = post_message(browser, base, "compat", "v11-restart-write", "compat-v11b")["id"]
        assert fixture.blind(ids["v11b"]) is False

    compat_write_read_by_schema11 = False
    if newer_binary:
        # The approved schema-11 binary starts and correctly reads rows this
        # schema-10 compat binary wrote without filling messages.blind.
        with fixture.serving("check", binary=newer_binary):
            for key, text in (("seed", "seed-v10"), ("v11", "v11-write"), ("v11b", "v11-restart-write")):
                assert read_message(browser, base, ids[key])["text"] == text
            ids["s11"] = post_message(browser, base, "compat", "schema11-write", "compat-s11")["id"]
        with fixture.serving("check"):
            assert read_message(browser, base, ids["s11"])["text"] == "schema11-write"
            assert fixture.blind(ids["s11"]) is False
        # A pre-change schema-10 binary must still refuse the newer schema.
        old_checked = fixture.run_binary_migrate(old_binary or fixture.binary, "check")
        if old_binary:
            assert old_checked.returncode == 78 and "NEWER_SCHEMA current 11 app 10" in old_checked.stdout, (
                old_checked.returncode, old_checked.stdout, old_checked.stderr)
        compat_write_read_by_schema11 = True

    return {
        "schema10_write_read_restart": True,
        "old_binary_write_read_by_compat": old_write_verified,
        "schema11_compat_write_blind_false": True,
        "compat_write_read_by_schema11": compat_write_read_by_schema11,
    }


def negatives(kind, new_fixture):
    results = []
    def fresh(name):
        case = new_fixture(name)
        case.init()
        return case

    # Unknown schema 12 is never treated as a generic newer database, even
    # after a valid named schema 11 marker exists.
    case = fresh("negative-unknown-12")
    case.apply_v11(); case.insert_history(12, "a" * 64)
    case.assert_rejected("check", stdout="migration: NEWER_SCHEMA current 12 app 11")
    case.assert_rejected("auto", stdout="migration: NEWER_SCHEMA current 12 app 11")
    case.assert_server_rejected("auto")
    results.append("unknown12")

    # Recorded checksum drift for named schema 11 fails without catalog trust.
    case = fresh("negative-checksum-11")
    with case.connection() as con:
        for statement in (SQLITE_V11 if kind == "sqlite" else PG_V11):
            con.execute(statement)
    case.insert_history(11, "0" * 64)
    case.assert_rejected("check", stderr="migration: SCHEMA_MISMATCH")
    case.assert_rejected("auto", stderr="migration: SCHEMA_MISMATCH")
    case.assert_server_rejected("auto")
    results.append("checksum11")

    # Exact recorded checksum cannot substitute for the exact v11 catalog.
    case = fresh("negative-missing-ddl-11")
    case.insert_history(11, CHECKS[kind][1])
    case.assert_rejected("check", stderr="migration: SCHEMA_MISMATCH")
    case.assert_server_rejected("auto")
    results.append("missing_ddl11")

    # Even with exact v11 history/catalog, an extra catalog object is rejected.
    case = fresh("negative-extra-object-11")
    case.apply_v11()
    with case.connection() as con:
        con.execute("CREATE TABLE unexpected_compat_object(id INTEGER PRIMARY KEY)")
    case.assert_rejected("check", stderr="migration: SCHEMA_MISMATCH")
    case.assert_rejected("auto", stderr="migration: SCHEMA_MISMATCH")
    results.append("extra_object11")

    # A history gap (v12 without v11) is rejected, not filled or ignored.
    case = fresh("negative-gap-11")
    case.insert_history(12, "b" * 64)
    case.assert_rejected("check", stderr="migration: SCHEMA_MISMATCH")
    case.assert_rejected("auto", stderr="migration: SCHEMA_MISMATCH")
    case.assert_server_rejected("auto")
    results.append("gap11")
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--venv", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--pg", type=Path)
    parser.add_argument("--old-binary", type=Path)
    parser.add_argument("--newer-binary", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    assert_fixture_hashes()
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw)
        provider = base / "provider"
        provider.mkdir(mode=0o700)
        bench.create_fixture_provider(SimpleNamespace(
            fixture_repo=repo, fixture_venv=args.venv.resolve(), revision=args.revision), provider)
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

                evidence = positive(kind, new_fixture("positive"), args.old_binary, args.newer_binary)
                rejected = negatives(kind, new_fixture)
                print(json.dumps({"schemaCompat": kind, "writes": evidence, "rejected": rejected}), flush=True)
        finally:
            if pg_context is not None:
                pg_context.__exit__(None, None, None)


if __name__ == "__main__":
    main()
