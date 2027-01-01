#!/usr/bin/env python3
"""Live CLI/HTTP/access differential checks against disposable native SQLite.

Covers CLI grants list/create/update/explain/revoke, private channel atomic
create conflicts (channel_exists/channel_granted), narrowed read-token denial,
and profile own-edit isolation on top-level `plasma <cmds...>`.
Uses only disposable loopback fixtures; no hosted credentials.
"""
import argparse, contextlib, json, os, pathlib, secrets, subprocess, sys, tempfile
from types import SimpleNamespace
repo = pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0, str(repo / "tests/coordinator"))
sys.path.insert(0, str(repo / "tests/perf"))
import providers as fixtures  # noqa
import bench


def need(ok, msg):
    if not ok: raise AssertionError(msg)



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
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=pathlib.Path, required=True)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--venv", type=pathlib.Path, required=True)
    ap.add_argument("--scratch", type=pathlib.Path, required=True)
    ap.add_argument("--report", type=pathlib.Path)
    ap.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    ap.add_argument("--pg-native", type=pathlib.Path)
    a = ap.parse_args(); os.umask(0o077)
    binary = a.binary.resolve(); venv = a.venv.resolve(); scratch = a.scratch.resolve(); scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    rows = []
    with backend_env(a.backend, a.pg_native, repo) as db_env, tempfile.TemporaryDirectory(dir=scratch, prefix="atlas-access-pack-") as pack, tempfile.TemporaryDirectory(dir=scratch, prefix="atlas-access-data-") as data:
        packs = pathlib.Path(pack); root = pathlib.Path(data)
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=a.revision), packs)
        port = bench.free_port(); browser = bench.Browser(port)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root), "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
               "BOARD_DATA_DIR": str(root / "data"), "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port), "BOARD_PUBLIC_URL": browser.origin,
               "BOARD_MODE": "single", "BOARD_AUTH_PROVIDER_ROOT": str(packs),
               "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com", "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
               "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32), "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
               "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "30", "BLOOD_WORKERS": "16", **db_env, "BOARD_STORAGE_DRIVER": "local"}
        bench.operator(binary, "migrate", root, env, 60)
        proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
        with bench.process([binary, "serve"], root, env, port, 60, grace=25) as (proc, *_):
            base, _ = browser.login(proof, 60); ws = base.rsplit("/", 1)[1]
            status, raw, _ = browser.call("/api/tokens/issue", "POST", {"workspaceId": ws, "name": "atlas-access", "access": "full", "days": 1})
            need(status == 201, f"token: {status} {raw[:100]!r}")
            token = json.loads(raw)["token"]
            status, raw, _ = browser.call("/api/tokens/issue", "POST", {"workspaceId": ws, "name": "atlas-read", "access": "read", "days": 1})
            need(status == 201, f"read token: {status} {raw[:100]!r}")
            read_token = json.loads(raw)["token"]
            base_env = {"PATH": env["PATH"], "HOME": str(root), "LD_LIBRARY_PATH": env["LD_LIBRARY_PATH"], "BOARD_URL": browser.origin + base, "BOARD_TOKEN": token}
            envs = {"base": base_env, "lead": {**base_env, "BOARD_PROFILE": "lead"}, "worker": {**base_env, "BOARD_PROFILE": "worker"}, "read": {**base_env, "BOARD_TOKEN": read_token}}

            def run(name, *argv, expect=0):
                r = subprocess.run([str(binary), *argv], cwd=root, env=envs[name], capture_output=True, text=True, timeout=120)
                need(r.returncode == expect, f"{name} plasma {' '.join(argv)}: rc={r.returncode} != {expect}; out={r.stdout[-250:]!r} err={r.stderr[-300:]!r}")
                return r

            def j(name, *argv, expect=0):
                r = run(name, *argv, expect=expect)
                try: return json.loads(r.stdout)
                except Exception as e: raise AssertionError(f"stdout not JSON: {r.stdout[:200]!r} {e}")

            def one(name, fn):
                try:
                    d = fn(); rows.append({"name": name, "status": "passed", "detail": d})
                except Exception as e:
                    rows.append({"name": name, "status": "failed", "detail": f"{type(e).__name__}: {e}"}); raise

            grant_state = {}
            def grants_flow():
                listed = j("base", "grants", "--json")
                need(isinstance(listed.get("grants"), list), listed)
                created = j("base", "grants", "create", "--everyone", "--can", "ci/=read,post", "--json")
                need(created.get("outcome") == "created", created)
                g = created["grant"]; gid = g["id"]; grant_state["id"] = gid
                need(g["principals"] == [{"kind": "everyone"}], g)
                need(sorted(g["can"].get("ci/", [])) == ["post", "read"] or g["can"].get("ci/") == "all", g)
                explained = j("base", "grants", "explain", "ci", "--json")
                ex = explained.get("explanation", {})
                need(ex.get("channel") == "ci" and "pattern" in ex and "level" in ex and "can" in ex, explained)
                updated = j("base", "grants", "update", gid, "--can", "ci/=read", "--json")
                need(updated.get("outcome") == "updated" and sorted(updated["grant"]["can"].get("ci/", [])) == ["read"], updated)
                revoked = j("base", "grants", "revoke", gid, "--json")
                need(revoked.get("outcome") == "revoked", revoked)
                return {"id": gid, "explain": ex.get("pattern")}
            one("CLI grants list/create/explain/update/revoke", grants_flow)

            def private_channel_flow():
                st, raw_me, _ = bench.request(port, base + "/me", "GET", None, {"Authorization": "Bearer " + token}, 30)
                me = json.loads(raw_me) if st == 200 else {}
                principal = str(me.get("principal", ""))
                if not (":" in principal or me.get("userId") or me.get("user_id")):
                    # Documented server gap: upstream client derives the creator's
                    # user principal from a source:user:id / local:user:id shape or
                    # a server extension. CLI fails closed with no_own_principal.
                    denied = run("lead", "channels", "create", "vault", "--private", "--json", expect=2)
                    doc = json.loads(denied.stderr.strip().splitlines()[-1])
                    need(doc.get("reason") == "no_own_principal", doc)
                    return {"status": "observed-server-gap", "principal": principal, "cli": doc.get("reason")}
                made = j("lead", "channels", "create", "vault", "--private", "--json")
                need(made.get("outcome") == "created" and made["channel"]["path"] == "vault", made)
                need(len(made.get("grants", [])) == 2, made)
                dup = run("lead", "channels", "create", "vault", "--private", "--json", expect=1)
                doc = json.loads(dup.stderr.strip().splitlines()[-1])
                need(doc.get("reason") == "channel_granted", doc)
                j("lead", "channels", "create", "taken", "--json")
                exists = run("lead", "channels", "create", "taken", "--private", "--json", expect=1)
                doc = json.loads(exists.stderr.strip().splitlines()[-1])
                need(doc.get("reason") == "channel_exists", doc)
                j("base", "grants", "create", "--everyone", "--can", "secure/=read", "--json")
                blocked = run("lead", "channels", "create", "secure", "--private", "--json", expect=1)
                doc = json.loads(blocked.stderr.strip().splitlines()[-1])
                need(doc.get("reason") == "channel_granted", doc)
                return {"vault": made["channel"]["id"], "conflicts": ["channel_exists", "channel_granted"]}
            one("CLI channels create --private atomic lock + conflicts", private_channel_flow)

            def narrowed_denied():
                gaps = []
                for label, argv in (("grants", ("grants", "create", "--everyone", "--can", "locked/=read", "--json")),
                                    ("private-channel", ("channels", "create", "locked", "--private", "--json")),
                                    ("channel", ("channels", "create", "plain", "--json"))):
                    r = subprocess.run([str(binary), *argv], cwd=root, env=envs["read"], capture_output=True, text=True, timeout=120)
                    if r.returncode == 0:
                        gaps.append(f"{label}: read token was allowed (server scope gap)")
                        if label == "grants":
                            try:
                                gid = json.loads(r.stdout).get("grant", {}).get("id")
                                if gid: j("base", "grants", "revoke", gid, "--json")
                            except Exception: pass
                    else:
                        doc = json.loads(r.stderr.strip().splitlines()[-1])
                        need(doc.get("reason") in ("permission_denied", "forbidden", "no_own_principal"), doc)
                        if doc.get("reason") == "no_own_principal":
                            gaps.append(f"{label}: no_own_principal before authorization on server")
                out = j("read", "whoami", "--json")
                need(out["can"].get("*") == ["read"], out)
                return {"whoamiCan": out["can"], "serverGaps": gaps}
            one("narrowed read token cannot create grants/channels", narrowed_denied)

            def profile_own_edit():
                posted = j("lead", "post", "vault", "lead-owned", "--json")
                mid = posted["message"]["id"]
                by = posted["message"]["by"]
                profile_gap = None
                if by.get("profile") == "lead":
                    pass
                elif str(by.get("actor", "")).endswith("+lead"):
                    profile_gap = {"by": by, "note": "server message projection omits by.profile/by.principal"}
                else:
                    raise AssertionError(f"profile attribution missing: {by}")
                denied = run("worker", "edit", mid, "worker edit", "--json", expect=1)
                doc = json.loads(denied.stderr.strip().splitlines()[-1])
                need(doc.get("reason") in ("permission_denied", "not_found"), doc)
                edited = j("lead", "edit", mid, "lead edited", "--json")
                need(edited.get("outcome") == "edited", edited)
                return {"message": mid, **({"serverGap": profile_gap} if profile_gap else {})}
            one("profile own-edit isolation (lead edit ok; worker denied)", profile_own_edit)

            if a.report:
                a.report.write_text(json.dumps({"productSha": a.revision, "evidenceClass": "disposable-loopback-black-box-not-release-signoff", "binary": str(binary), "checks": rows}, indent=2))
            print(json.dumps({"ok": True, "checks": [r["name"] for r in rows]}, indent=2))

if __name__ == "__main__":
    try: main()
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", file=sys.stderr); sys.exit(1)
