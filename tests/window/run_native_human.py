#!/usr/bin/env python3
"""Run tests/window/native_human_workflows.mjs against disposable SQLite or PG18.7."""
import argparse
import os
import pathlib
import secrets
import subprocess
import sys
from urllib.parse import quote, urlencode

repo = pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0, str(repo / "tests/d2"))
from fixture import cluster  # noqa: E402
import psycopg  # noqa: E402
from psycopg import sql  # noqa: E402


def pg_conn(c):
    return psycopg.connect(
        host=c["host"], hostaddr=c["hostaddr"], port=c["port"], dbname=c["database"],
        user=c["user"], password=c["password"], sslmode="verify-full", sslrootcert=c["ca"],
        channel_binding="require", autocommit=True, connect_timeout=3,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", required=True)
    ap.add_argument("--scratch", required=True)
    ap.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    ap.add_argument("--pg-native")
    args = ap.parse_args()
    scratch = pathlib.Path(args.scratch).resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    os.umask(0o077)
    os.environ["TMPDIR"] = str(scratch)
    env = dict(os.environ, WINDOW_DB_DRIVER=args.backend, CHROMIUM_PATH=os.environ.get(
        "CHROMIUM_PATH", "/home/dw/.local/share/chromium-headless-1243/chrome-headless-shell-linux64/chrome-headless-shell"))
    node = [str(p) for p in ["node", str(repo / "tests/window/native_human_workflows.mjs"), args.binary, args.scratch]]

    def run():
        return subprocess.run(node, env=env).returncode

    if args.backend == "sqlite":
        return run()
    if not args.pg_native:
        print("--pg-native is required for postgres", file=sys.stderr)
        return 2
    with cluster(pathlib.Path(args.pg_native)) as (admin, _datadir):
        runtime = dict(admin, user="window_runtime", database="window_fixture", password=secrets.token_urlsafe(36))
        with pg_conn(admin) as db:
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(runtime["user"]), sql.Literal(runtime["password"])))
            db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(
                sql.Identifier(runtime["database"]), sql.Identifier(runtime["user"])))
            db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(runtime["database"])))
        dsn = "postgresql://" + quote(runtime["user"], safe="") + ":" + quote(runtime["password"], safe="") + "@" + runtime["host"] + ":" + str(runtime["port"]) + "/" + runtime["database"] + "?" + urlencode({
            "hostaddr": runtime["hostaddr"], "sslmode": "verify-full", "sslrootcert": runtime["ca"],
        })
        env["WINDOW_DB_URL"] = dsn
        return run()


if __name__ == "__main__":
    raise SystemExit(main())
