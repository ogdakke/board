#!/usr/bin/env python3
"""Run the seven H1 native route tests on disposable PostgreSQL 18.7.

Uses the same Intake release fixture binary and routes as the SQLite H1 run;
only the database driver, disposable role/database and readback connection
change. No SQLite fallback or fixture mocks are accepted.
"""
import base64
import importlib.util
import json
import os
import secrets
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/d2"))
from fixture import cluster

argv = sys.argv.copy()
spec = __import__("importlib.util", fromlist=["util"]).util.spec_from_file_location(
    "h1_sqlite_tests", Path(__file__).with_name("test_native.py"))
base = __import__("importlib.util", fromlist=["util"]).util.module_from_spec(spec)
spec.loader.exec_module(base)
sys.argv = argv.copy()


class PgH1(base.H1):
    cfg = None
    data = None

    def connect(self, admin=False, dbname=None):
        c = self.cfg if admin else self.pg
        return psycopg.connect(
            host=c["host"], hostaddr=c["hostaddr"], port=c["port"],
            dbname=dbname or c["database"], user=c["user"], password=c["password"],
            sslmode="verify-full", sslrootcert=c["ca"], channel_binding="require",
            autocommit=True, connect_timeout=3,
        )

    def setUp(self):
        role = "h1_" + secrets.token_hex(5)
        name = "h1_" + secrets.token_hex(5)
        password = secrets.token_urlsafe(36)
        self.pg = dict(self.cfg, user=role, database=name, password=password)
        with self.connect(admin=True) as db:
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(role), sql.Literal(password)))
            db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(
                sql.Identifier(name), sql.Identifier(role)))
            db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(
                sql.Identifier(name)))

        def cleanup():
            with self.connect(admin=True) as db:
                db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
                db.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))

        self.addCleanup(cleanup)
        super().setUp()
        self.assertFalse(self.db.exists(), "PostgreSQL H1 test must never create SQLite DB")

    def call(self, action="http", **kwargs):
        payload = {
            "config": base.CONFIG,
            "cursor_key": base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode().rstrip("="),
            "action": action,
            "pg": self.pg,
            **kwargs,
        }
        p = subprocess.run(
            [base.BIN, str(self.db), base.PYTHON, base.HELPER],
            input=json.dumps(payload), capture_output=True, text=True, timeout=90,
        )
        for secret in (self.pg["password"], self.cfg["password"],
                       base.CONFIG["clientSecret"], base.CONFIG["sessionKey"]):
            self.assertNotIn(secret, p.stdout + p.stderr)
        self.assertEqual(p.returncode, 0, "native PG process failed (no credential output shown)")
        self.assertFalse(self.db.exists(), "PG request must never fall back to SQLite")
        return json.loads(p.stdout)

    def sql(self, statement, params=()):
        if statement.strip().startswith("SELECT strftime("):
            future = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
            return [(future,)]
        with self.connect() as db:
            result = db.execute(statement.replace("?", "%s"), params)
            return result.fetchall() if result.description else []


if __name__ == "__main__":
    with cluster(os.environ["D2_PG_NATIVE"]) as (cfg, data):
        PgH1.cfg = cfg
        PgH1.data = Path(data)
        tests = unittest.TestSuite(PgH1(n) for n in unittest.defaultTestLoader.getTestCaseNames(base.H1))
        raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1)
