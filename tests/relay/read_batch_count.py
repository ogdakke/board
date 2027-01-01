#!/usr/bin/env python3
"""PostgreSQL statement-count regression: a thread page's SQL count must not grow with replies.

Disposable loopback PostgreSQL 18 TLS/SCRAM fixture. Counts actual SQL
executions from the PostgreSQL statement log (excluding the parse and bind
duration lines for the same unnamed statement). Fails if 10 replies and 200
replies differ, or if a page exceeds the page-constant budget.
"""
import argparse, json, os, re, secrets, sys, tempfile, time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urlencode

repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/d2"))
import bench
from fixture import cluster
from psycopg import sql
import psycopg

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=Path, required=True)
    ap.add_argument("--venv", type=Path, required=True)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--pg", type=Path, required=True)
    ap.add_argument("--budget", type=int, default=30)
    a = ap.parse_args()
    binary = a.binary.resolve()
    with cluster(a.pg) as (cfg, data):
        def admin_conn(c):
            return psycopg.connect(host=c["host"], hostaddr=c["hostaddr"], port=c["port"], dbname=c["database"], user=c["user"], password=c["password"], sslmode="verify-full", sslrootcert=c["ca"], channel_binding="require", autocommit=True)
        with admin_conn(cfg) as db:
            db.execute("ALTER SYSTEM SET log_min_duration_statement = 0")
            db.execute("SELECT pg_reload_conf()")
            runtime = dict(cfg, user="plasma_runtime", database="plasma_fixture", password=secrets.token_urlsafe(36))
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(runtime["user"]), sql.Literal(runtime["password"])))
            db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(runtime["database"]), sql.Identifier(runtime["user"])))
            db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(runtime["database"])))
        dsn = "postgresql://" + runtime["user"] + ":" + quote(runtime["password"], safe="") + "@" + runtime["host"] + ":" + str(runtime["port"]) + "/" + runtime["database"] + "?" + urlencode({"hostaddr": runtime["hostaddr"], "sslmode": "verify-full", "sslrootcert": runtime["ca"]})
        logpath = Path(data).parent / "server.log"
        os.umask(0o077)
        with tempfile.TemporaryDirectory(dir="/home/dw/.relay-test-tmp") as raw:
            root = Path(raw); provider = root / "provider"; provider.mkdir(); port = bench.free_port()
            bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=a.venv, revision=a.revision), provider)
            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": raw, "BOARD_DATA_DIR": str(root / "data"),
                   "BOARD_DB_DRIVER": "postgres", "BOARD_DB_URL": dsn, "BOARD_STORAGE_DRIVER": "local",
                   "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port), "BOARD_PUBLIC_URL": f"http://127.0.0.1:{port}",
                   "BOARD_AUTH_PROVIDER_ROOT": str(provider), "BOARD_GOOGLE_CLIENT_ID": "relay-fixture",
                   "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32), "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
                   "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32), "BOARD_MIGRATIONS": "auto",
                   "BOARD_REQUEST_TIMEOUT_SECONDS": "30", "BLOOD_WORKERS": "8"}
            bench.operator(binary, "migrate", root, env, 60)
            proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
            with bench.process([binary, "serve"], root, env, port, 60, grace=25):
                browser = bench.Browser(port); base, _ = browser.login(proof, 60)
                ws = base.rsplit("/", 1)[1]
                posts = base + "/messages"
                browser.json_call(base + "/channels", "POST", {"path": "timing"})
                roots = {}
                for n in (10, 200):
                    mid = f"root-{n}"
                    m = browser.json_call(posts, "POST", {"channel": "timing", "text": f"root {n}", "id": mid})["message"]
                    roots[n] = m["id"]
                with psycopg.connect(dsn) as db:
                    for n, root_id in roots.items():
                        row = db.execute("SELECT channel_id,thread_id,actor_id,credential_id,grant_id,on_behalf_of_user_id,created_ms FROM messages WHERE workspace_id=%s AND message_id=%s", (ws, root_id)).fetchone()
                        ch, thread, actor, cred, grant, onbehalf, root_ms = row
                        rows = [(ws, f"r{n}-" + f"{i:042d}", ch, thread, root_id, None, actor, cred, grant, onbehalf, f"reply {i}", root_ms + i + 1, None, False, 1, 1) for i in range(n)]
                        with db.cursor() as cur:
                            cur.executemany("INSERT INTO messages(workspace_id,message_id,channel_id,thread_id,root_id,reply_to_id,actor_id,credential_id,grant_id,on_behalf_of_user_id,text,created_ms,edited_ms,deleted,version,revision) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", rows)
                        db.commit()
                headers = browser.headers()
                measured = {}
                for n in (10, 200):
                    off = logpath.stat().st_size
                    st, raw, _ = bench.request(port, posts + "/" + roots[n] + "?limit=500", "GET", None, headers, 60)
                    assert st == 200, (st, raw[:200])
                    body = json.loads(raw)
                    assert len(body["replies"]) == n, (n, len(body["replies"]))
                    time.sleep(0.05)
                    text = logpath.read_bytes()[off:].decode("utf-8", "replace")
                    lines = [m for m in re.finditer(r"duration: ([0-9.]+) ms[ \t]+(.*)", text)]
                    executions = [m for m in lines if not m.group(2).startswith(("parse <unnamed>:", "bind <unnamed>:")) and "pg_backend_pid" not in m.group(2) and not ("pg_event_trigger" in m.group(2) and "pg_namespace" in m.group(2))]
                    in_read = False
                    read_execs = 0
                    for m in executions:
                        stmt = m.group(2)
                        if "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY" in stmt:
                            in_read = True
                        if in_read:
                            read_execs += 1
                        if in_read and stmt.rstrip().endswith("COMMIT"):
                            in_read = False
                    measured[n] = {"replies": n, "bytes": len(raw), "read_tx_sql_executions": read_execs, "total_sql_executions": len(executions), "pg_duration_lines": len(lines)}
                result = {"db": "postgres", "binary": str(binary), "budget": a.budget, "measured": measured}
                print(json.dumps(result), flush=True)
                assert measured[10]["total_sql_executions"] == measured[200]["total_sql_executions"], result
                assert measured[10]["read_tx_sql_executions"] == measured[200]["read_tx_sql_executions"], result
                assert measured[10]["read_tx_sql_executions"] <= a.budget, result

if __name__ == "__main__":
    main()
