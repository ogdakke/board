#!/usr/bin/env python3
"""Run tests/window/native_human_workflows.mjs against disposable SQLite or PG18.7."""
import argparse
import os
import pathlib
import secrets
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from urllib.parse import quote, urlencode

repo = pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0, str(repo / "tests/d2"))
sys.path.insert(0, str(repo / "tests/perf"))
from fixture import cluster  # noqa: E402
import bench  # noqa: E402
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
    ap.add_argument("--fixture-venv", default="/home/dw/gauge-artifacts/service-auth")
    ap.add_argument("--revision", default=None)
    args = ap.parse_args()
    scratch = pathlib.Path(args.scratch).resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    os.umask(0o077)
    os.environ["TMPDIR"] = str(scratch)
    env = dict(os.environ, WINDOW_DB_DRIVER=args.backend)
    if "CHROMIUM_PATH" not in env:
        local_chromium = pathlib.Path("/home/dw/.local/share/chromium-headless-1243/chrome-headless-shell-linux64/chrome-headless-shell")
        if local_chromium.is_file():
            env["CHROMIUM_PATH"] = str(local_chromium)
    node = [str(p) for p in ["node", str(repo / "tests/window/native_human_workflows.mjs"), args.binary, args.scratch]]

    def run():
        return subprocess.run(node, env=env).returncode

    if args.backend == "sqlite":
        return run()
    if not args.pg_native:
        print("--pg-native is required for postgres", file=sys.stderr)
        return 2
    revision = args.revision or subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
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
        with tempfile.TemporaryDirectory(dir=scratch, prefix="native-human-") as tmp:
            root = pathlib.Path(tmp)
            provider = root / "providers"
            provider.mkdir(mode=0o700)
            bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=pathlib.Path(args.fixture_venv), revision=revision), provider)
            web = root / "web"
            shutil.copytree(repo / "web/dist", web, symlinks=False)
            def harden(p):
                os.chmod(p, os.stat(p).st_mode & ~0o022)
                if p.is_dir():
                    for child in p.iterdir(): harden(child)
            harden(web)
            port = bench.free_port()
            origin = f"http://127.0.0.1:{port}"
            server_env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root), "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
                "BOARD_DATA_DIR": str(root / "data"), "BOARD_DB_DRIVER": "postgres", "BOARD_DB_URL": dsn,
                "BOARD_STORAGE_DRIVER": "local", "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port), "BOARD_PUBLIC_URL": origin,
                "BOARD_AUTH_PROVIDER_ROOT": str(provider), "BOARD_WEB_ROOT": str(web),
                "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
                "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
                "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32), "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
                "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "30", "BLOOD_WORKERS": "8",
            }
            bench.operator(args.binary, "migrate", root, server_env, 60)
            proof = bench.operator(args.binary, "bootstrap-owner", root, server_env, 60).decode().strip()
            with bench.process([args.binary, "serve"], root, server_env, port, 60, grace=25):
                env["WINDOW_SERVER_ORIGIN"] = origin
                env["WINDOW_BOOTSTRAP_PROOF"] = proof
                return run()


if __name__ == "__main__":
    raise SystemExit(main())
