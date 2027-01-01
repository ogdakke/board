#!/usr/bin/env python3
"""Live top-level native `plasma <cmds...>` Agent Swarm guide acceptance.

Disposable native SQLite server + signed fixture provider; one login/one PAT
with BOARD_PROFILE lead/worker-N/reviewer. Deterministic local subprocess
agents only (no paid model, no external network). Exercises the agent-swarm
workflow with unchanged Board CLI arguments, replacing only the prefix.
"""
import argparse
import contextlib
import json
import os
import pathlib
import secrets
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

repo = pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0, str(repo / "tests/coordinator"))
sys.path.insert(0, str(repo / "tests/perf"))
import providers as fixtures  # noqa: F401
import bench


AGENT = r'''
import json, os, subprocess, sys, time
cli, action = sys.argv[1], sys.argv[2]
task = os.environ.get("BOARD_TASK", "")
if not task:
    print("no BOARD_TASK", file=sys.stderr); sys.exit(9)
def run(*args, expect=0):
    r = subprocess.run([cli, *args], capture_output=True, text=True, env=dict(os.environ))
    if r.returncode != expect:
        print(f"agent {' '.join(args)} rc={r.returncode} err={r.stderr[-300:]}", file=sys.stderr)
        sys.exit(8)
    return r.stdout
if action == "success":
    out = json.loads(run("tasks", "renew", task, "--json"))
    assert out["claim"]["until"], out
    print("agent-success", task)
    sys.exit(0)
if action == "fail":
    print("agent-failing", task, file=sys.stderr)
    sys.exit(3)
if action == "block":
    out = json.loads(run("tasks", "block", task, "need human input", "--kind", "needs_input", "--json"))
    assert out["task"]["task"]["state"] == "blocked", out
    print("agent-blocked", task)
    sys.exit(0)
if action == "sleep":
    time.sleep(float(sys.argv[3]))
    print("agent-sleep-done", task)
    sys.exit(0)
print("unknown action", file=sys.stderr); sys.exit(7)
'''


class Fail(Exception):
    pass


def need(ok, msg):
    if not ok:
        raise Fail(msg)



def backend_env(backend, pg_native, repo):
    if backend == "sqlite":
        return contextlib.nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    if pg_native is None:
        raise SystemExit("--pg-native is required for postgres")
    sys.path.insert(0, str(repo / "tests/d2"))
    from fixture import cluster
    import psycopg
    from psycopg import sql
    from urllib.parse import quote, urlencode

    @contextlib.contextmanager
    def private_pg():
        with cluster(pg_native.resolve()) as (admin, _):
            def connect(c):
                return psycopg.connect(host=c["host"], hostaddr=c["hostaddr"], port=c["port"], dbname=c["database"],
                                       user=c["user"], password=c["password"], sslmode="verify-full", sslrootcert=c["ca"],
                                       channel_binding="require", autocommit=True)
            runtime = dict(admin, user="atlas_runtime", database="atlas_fixture", password=secrets.token_urlsafe(36))
            with connect(admin) as db:
                db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(runtime["user"]), sql.Literal(runtime["password"])))
                db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(runtime["database"]), sql.Identifier(runtime["user"])))
                db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(runtime["database"])))
            dsn = ("postgresql://" + quote(runtime["user"], safe="") + ":" + quote(runtime["password"], safe="") + "@" + runtime["host"] +
                   ":" + str(runtime["port"]) + "/" + runtime["database"] + "?" +
                   urlencode({"hostaddr": runtime["hostaddr"], "sslmode": "verify-full", "sslrootcert": runtime["ca"]}))
            yield {"BOARD_DB_DRIVER": "postgres", "BOARD_DB_URL": dsn}
    return private_pg()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=pathlib.Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--venv", type=pathlib.Path, required=True)
    parser.add_argument("--scratch", type=pathlib.Path, required=True)
    parser.add_argument("--report", type=pathlib.Path)
    parser.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    parser.add_argument("--pg-native", type=pathlib.Path)
    args = parser.parse_args()
    os.umask(0o077)
    binary = args.binary.resolve()
    venv = args.venv.resolve()
    scratch = args.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    rows = []

    def check(name, fn):
        try:
            detail = fn()
            rows.append({"name": name, "status": "passed", "detail": detail})
        except Exception as error:  # noqa: BLE001
            rows.append({"name": name, "status": "failed", "detail": f"{type(error).__name__}: {error}"})
            raise

    with backend_env(args.backend, args.pg_native, repo) as db_env, \
         tempfile.TemporaryDirectory(dir=scratch, prefix="atlas-swarm-pack-") as pack, \
         tempfile.TemporaryDirectory(dir=scratch, prefix="atlas-swarm-data-") as data:
        packs = pathlib.Path(pack)
        root = pathlib.Path(data)
        bench.create_fixture_provider(
            SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=args.revision), packs
        )
        port = bench.free_port()
        browser = bench.Browser(port)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(root),
            "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
            "BOARD_DATA_DIR": str(root / "data"),
            "BOARD_BIND": "127.0.0.1",
            "BOARD_PORT": str(port),
            "BOARD_PUBLIC_URL": browser.origin,
            "BOARD_MODE": "single",
            "BOARD_AUTH_PROVIDER_ROOT": str(packs),
            "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
            "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
            "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
            "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
            "BOARD_MIGRATIONS": "auto",
            "BOARD_REQUEST_TIMEOUT_SECONDS": "30",
            "BLOOD_WORKERS": "16",
            **db_env,
            "BOARD_STORAGE_DRIVER": "local",
        }
        bench.operator(binary, "migrate", root, env, 60)
        proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
        agent_script = root / "agent.py"
        agent_script.write_text(AGENT)
        with bench.process([binary, "serve"], root, env, port, 60, grace=25) as (proc, *_):
            base, _ = browser.login(proof, 60)
            ws = base.rsplit("/", 1)[1]
            origin = browser.origin
            board_url = origin + base
            status, raw, _ = browser.call(
                "/api/tokens/issue", "POST",
                {"workspaceId": ws, "name": "atlas-swarm", "access": "full", "days": 1},
            )
            need(status == 201, f"token issue: {status} {raw[:120]!r}")
            token = json.loads(raw)["token"]
            cli_env = {
                "PATH": env["PATH"], "HOME": str(root), "LD_LIBRARY_PATH": env["LD_LIBRARY_PATH"],
                "BOARD_URL": board_url, "BOARD_TOKEN": token,
            }
            profiles = {
                "lead": {**cli_env, "BOARD_PROFILE": "lead"},
                "worker1": {**cli_env, "BOARD_PROFILE": "worker1"},
                "worker2": {**cli_env, "BOARD_PROFILE": "worker2"},
                "reviewer": {**cli_env, "BOARD_PROFILE": "reviewer"},
            }

            def run_cli(name, *argv, expect=0, timeout=120, env_extra=None):
                run_env = dict(profiles.get(name, cli_env))
                if env_extra:
                    run_env.update(env_extra)
                result = subprocess.run(
                    [str(binary), *argv], cwd=root, env=run_env, capture_output=True, text=True, timeout=timeout
                )
                need(
                    result.returncode == expect,
                    f"{name or 'base'} url={board_url} plasma {' '.join(argv)}: rc={result.returncode} != {expect}; "
                    f"out={result.stdout[-400:]!r} err={result.stderr[-400:]!r}",
                )
                return result

            def json_cli(name, *argv, expect=0, timeout=120, env_extra=None):
                r = run_cli(name, *argv, expect=expect, timeout=timeout, env_extra=env_extra)
                try:
                    return json.loads(r.stdout)
                except Exception as error:  # noqa: BLE001
                    raise Fail(f"{name} plasma {' '.join(argv)} stdout not JSON: {error}; {r.stdout[:300]!r} err={r.stderr[:300]!r}")

            identities = {}
            def profiles_identity():
                base_me = json_cli("", "whoami", "--json")
                need(base_me.get("profile") is None and base_me.get("kind") == "person", base_me)
                principal = base_me["actor"]
                for name in ("lead", "worker1", "worker2", "reviewer"):
                    me = json_cli(name, "whoami", "--json")
                    need(me.get("profile") == name and me.get("kind") == "agent", me)
                    need(me.get("principal") == principal and me.get("actor") == principal + "+" + name, me)
                    identities[name] = me
                return {k: v["actor"] for k, v in identities.items()}
            check("one login PAT with BOARD_PROFILE lead/worker-N/reviewer", profiles_identity)

            plan = [
                {"key": "prepare", "text": "prepare release notes", "labels": {"role": "worker"}},
                {"key": "build", "text": "build artifact", "labels": {"role": "worker"}, "needs": ["prepare"]},
                {"key": "review", "text": "review artifact", "labels": {"role": "reviewer"}, "needs": ["build"]},
            ]
            (root / "plan.json").write_text(json.dumps(plan))
            made = {}

            def plan_create():
                out = json_cli("lead", "tasks", "create", "build", "--file", "plan.json",
                               "--idempotency-key", "swarm-plan-1", "--json")
                tasks = out.get("tasks", [])
                need(len(tasks) == 3, out)
                for t, key in zip(tasks, ["prepare", "build", "review"]):
                    made[key] = t
                    need(t["channel"] == "build", t)
                    need(t["task"]["state"] == ("ready" if key == "prepare" else "waiting"), (key, t["task"]))
                return {k: {"id": v["id"], "state": v["task"]["state"], "needs": v["task"]["needs"]} for k, v in made.items()}
            check("tasks create build --file plan.json (dependencies, labels, implicit channel)", plan_create)

            def worker_success():
                r = json_cli("worker1", "tasks", "run", "--ready", "build", "--label", "role=worker",
                             "--wait", "10m", "--lease", "30s", "--json", "--", sys.executable, str(agent_script), str(binary), "success")
                need(r.get("outcome") == "completed" and r["task"]["id"] == made["prepare"]["id"], r)
                need(r["task"]["task"]["state"] == "completed", r["task"])
                return {"task": r["task"]["id"], "state": r["task"]["task"]["state"]}
            check("tasks run --ready --label --wait: child gets BOARD_TASK, renews, exit 0 completes", worker_success)

            flaky = {}
            def child_failure():
                out = json_cli("lead", "tasks", "create", "build", "flaky worker task", "--json")
                flaky["id"] = out["task"]["id"]
                r = run_cli("worker2", "tasks", "run", flaky["id"], "--lease", "30s", "--json", "--",
                            sys.executable, str(agent_script), str(binary), "fail", expect=3)
                out = json.loads(r.stdout)
                need(out.get("outcome") == "failed" and out.get("code") == 3, out)
                need(out["task"]["task"]["state"] == "failed", out["task"]["task"])
                need("exited 3" in out["task"]["task"].get("reason", ""), out["task"]["task"])
                return {"exit": 3, "state": "failed"}
            check("tasks run failure from child exit status propagates and fails task", child_failure)

            blocked = {}
            def needs_input_block():
                out = json_cli("lead", "tasks", "create", "build", "needs approval task", "--json")
                blocked["id"] = out["task"]["id"]
                r = json_cli("worker1", "tasks", "run", blocked["id"], "--lease", "30s", "--json", "--",
                             sys.executable, str(agent_script), str(binary), "block")
                need(r["task"]["task"]["state"] == "blocked", r)
                need(r["task"]["task"]["blocked"]["kind"] == "needs_input", r["task"]["task"])
                # lead reply + unblock + reclaim by worker2 + complete
                reply = json_cli("lead", "reply", blocked["id"], "approved by lead", "--json")
                need(reply["outcome"] == "posted" and reply["message"].get("re") == blocked["id"], reply)
                un = json_cli("lead", "tasks", "unblock", blocked["id"], "--json")
                need(un["outcome"] == "unblocked" and un["task"]["task"]["state"] == "ready", un)
                claim = json_cli("worker2", "tasks", "claim", blocked["id"], "--json")
                need(claim["task"]["id"] == blocked["id"] and claim["claim"]["epoch"] >= 1, claim)
                done = json_cli("worker2", "tasks", "complete", blocked["id"], "done after unblock", "--json")
                need(done["outcome"] == "completed" and done["task"]["task"]["state"] == "completed", done)
                return {"blocked": blocked["id"], "completed": done["task"]["id"]}
            check("needs_input block ends lease; lead reply/unblock/reclaim/complete", needs_input_block)

            def complete_plan_build():
                r = json_cli("worker2", "tasks", "run", "--ready", "build", "--label", "role=worker",
                             "--wait", "10m", "--json", "--", sys.executable, str(agent_script), str(binary), "success")
                need(r.get("outcome") == "completed" and r["task"]["id"] == made["build"]["id"], r)
                return {"task": r["task"]["id"]}
            check("plan build completes after dependency prepare", complete_plan_build)

            def reviewer_from_owner_and_cursor_wait():
                page = json_cli("lead", "read", "build/", "--json")
                need(isinstance(page.get("cursor"), str) and page["cursor"], page)
                cursor = page["cursor"]
                # intervening non-matching event after read cursor
                note = json_cli("lead", "post", "build", "intervening note", "--json")
                note_id = note["message"]["id"]
                owner = made["review"]["task"]["owner"]
                # reviewer claims plan review (assigned-by-owner inclusion via --from)
                r = json_cli("reviewer", "tasks", "run", "--ready", "build/", "--label", "role=reviewer",
                             "--from", owner, "--wait", "10m", "--json", "--", sys.executable, str(agent_script),
                             str(binary), "success")
                need(r.get("outcome") == "completed" and r["task"]["id"] == made["review"]["id"], r)
                ev = json_cli("lead", "wait", "build/", "--label", "board.task=completed|blocked|failed",
                              "--after", cursor, "--timeout", "20s", "--json")["event"]
                need(ev.get("message", {}).get("id") == made["review"]["id"], f"wait did not match the review task event: {ev}")
                need(ev.get("message", {}).get("id") != note_id, f"wait returned intervening non-task event: {ev}")
                need(ev.get("message", {}).get("labels", {}).get("board.task") in ("completed", "blocked", "failed"), ev)
                # timeout with a filter no task matches, from the returned cursor
                to = run_cli("lead", "wait", "build/", "--label", "board.task=canceled",
                             "--after", ev["cursor"], "--timeout", "1s", "--json", expect=1)
                doc = json.loads(to.stderr.strip().splitlines()[-1])
                need(doc.get("reason") == "timeout", doc)
                return {"reviewTask": r["task"]["id"], "waitEvent": ev.get("type"), "cursor": cursor[:16]}
            check("reviewer wait/--from owner; read --json cursor + wait --after skips intervening event", reviewer_from_owner_and_cursor_wait)

            expiry = {}
            def expiry_and_stale_proof():
                out = json_cli("lead", "tasks", "create", "build", "expiry test", "--json")
                tid = out["task"]["id"]
                claim = json_cli("worker1", "tasks", "claim", tid, "--lease", "30s", "--json")
                need(claim["task"]["id"] == tid, claim)
                time.sleep(31.0)
                claim2 = json_cli("worker2", "tasks", "claim", tid, "--lease", "30s", "--json")
                need(claim2["task"]["id"] == tid, claim2)
                stale = run_cli("worker1", "tasks", "complete", tid, "stale", "--json", expect=1)
                doc = json.loads(stale.stderr.strip().splitlines()[-1])
                need(doc.get("reason") == "claim_lost", doc)
                done = json_cli("worker2", "tasks", "complete", tid, "fresh claim wins", "--json")
                need(done["outcome"] == "completed", done)
                return {"task": tid, "stale": "claim_lost"}
            check("lease expiry lets another claimant recover; stale proof rejected claim_lost", expiry_and_stale_proof)

            def decisions_channel_wake():
                post = json_cli("lead", "post", "decisions", "release approval?", "--json")
                root_id = post["message"]["id"]
                need(post["outcome"] == "posted", post)
                page = json_cli("lead", "read", "decisions/", "--json")
                cursor = page["cursor"]
                # background deterministic reply wakes the long-poll wait
                reply_cmd = [str(binary), "reply", root_id, "approved by lead", "--json"]
                reply_env = dict(profiles["lead"])
                p = subprocess.Popen(reply_cmd, cwd=root, env=reply_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                time.sleep(0.7)
                ev = json_cli("lead", "wait", "decisions/", "--after", cursor, "--timeout", "10s", "--json")["event"]
                out, err = p.communicate(timeout=30)
                need(p.returncode == 0, f"reply rc={p.returncode} {err[-200:]}")
                need(ev.get("type") == "message.posted" and (ev.get("message", {}).get("id") == root_id or ev.get("message", {}).get("re") == root_id), ev)
                return {"root": root_id, "event": ev.get("type")}
            check("decisions channel implicit create + wait wakes for reply", decisions_channel_wake)

        report = {
            "productSha": args.revision,
            "evidenceClass": "disposable-loopback-black-box-not-release-signoff",
            "binary": str(binary),
            "checks": rows,
        }
        if args.report:
            args.report.write_text(json.dumps(report, indent=2))
        print(json.dumps({"ok": True, "checks": [row["name"] for row in rows]}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Fail as error:
        print(f"FAILED: {error}", file=sys.stderr)
        sys.exit(1)
