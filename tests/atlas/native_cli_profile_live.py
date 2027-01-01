#!/usr/bin/env python3
"""Actual native Plasma CLI -> MCP OAuth -> real listener profile verification.

Disposable SQLite/local server with signed A2 fixture and real MCP provider.
One shared OAuth credential; multiple named profile selections must post with
stable delegated identities, isolate inbox items, preserve the credential file
without reconnect, and reject invalid profile/avatar selection.
"""
import argparse
import contextlib
import json
import os
import pathlib
import secrets
import selectors
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

repo = pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0, str(repo / "tests/coordinator"))
sys.path.insert(0, str(repo / "tests/perf"))
import providers as fixtures
import bench


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inputs = {}
        self.options = []
        self.mask = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and "name" in attrs:
            self.inputs[attrs["name"]] = attrs.get("value", "")
        if tag == "option":
            self.options.append(attrs.get("value"))
        if tag == "input" and "data-bit" in attrs and "checked" in attrs:
            self.mask |= int(attrs["data-bit"])


def require(ok, label):
    if not ok:
        raise AssertionError(label)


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
            runtime = dict(admin, user="atlas_profile_runtime", database="atlas_profile_fixture", password=secrets.token_urlsafe(36))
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
    parser.add_argument("--server-binary", type=pathlib.Path)
    parser.add_argument("--client-binary", type=pathlib.Path)
    parser.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    parser.add_argument("--pg-native", type=pathlib.Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--venv", type=pathlib.Path, required=True)
    parser.add_argument("--scratch", type=pathlib.Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    binary = args.binary.resolve()
    server_binary = (args.server_binary or args.binary).resolve()
    client_binary = (args.client_binary or args.binary).resolve()
    venv = args.venv.resolve()
    scratch = args.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    with backend_env(args.backend, args.pg_native, repo) as db_env, \
         tempfile.TemporaryDirectory(dir=scratch, prefix="atlas-live-pack-") as pack, \
         tempfile.TemporaryDirectory(dir=scratch, prefix="atlas-live-data-") as data:
        packs = pathlib.Path(pack)
        root = pathlib.Path(data)
        bench.create_fixture_provider(
            SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=args.revision), packs
        )
        mcp = packs / "mcp"
        mcp.mkdir()
        shutil.copytree(venv, mcp / "venv", symlinks=False, ignore=lambda path, names: [
            "lib64"
        ] if pathlib.Path(path) == venv and "lib64" in names else [])
        for name in ("helper.py", "authorization.py"):
            shutil.copyfile(repo / "src/auth/mcp" / name, mcp / name)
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
            "BOARD_MCP_ENABLED": "true",
        }
        bench.operator(server_binary, "migrate", root, env, 60)
        proof = bench.operator(server_binary, "bootstrap-owner", root, env, 60).decode().strip()
        with bench.process([server_binary, "serve"], root, env, port, 60, grace=25) as (proc, *_):
            base, _ = browser.login(proof, 60)
            ws = base.rsplit("/", 1)[1]
            browser.json_call(base + "/channels", "POST", {"path": "atlas"})
            protected = root / "proofs"
            protected.mkdir(mode=0o700)
            credential = protected / "oauth.json"
            minimal_env = {
                "PATH": env["PATH"],
                "HOME": str(root),
                "LD_LIBRARY_PATH": env["LD_LIBRARY_PATH"],
            }
            scopes = ("board:read message:write task:read task:work task:manage "
                      "actor:read interaction:write inbox:read inbox:write events:read attachment:write")

            def cli(*argv, expect=0, error=None, extra_env=None):
                run_env = dict(minimal_env)
                if extra_env:
                    run_env.update(extra_env)
                full = [
                    str(client_binary), "client", *argv,
                    "--local-development", "--server", browser.origin,
                    "--credential-file", str(credential), "--json",
                ]
                result = subprocess.run(full, cwd=root, env=run_env, capture_output=True, timeout=60, text=True)
                require(result.returncode == expect,
                        f"CLI {argv}: exit {result.returncode} != {expect}: {result.stdout[:300]} {result.stderr[:300]}")
                try:
                    body = json.loads(result.stdout)
                except Exception as error_:
                    raise AssertionError(f"CLI {argv}: non-JSON stdout {result.stdout[:300]!r}: {error_}")
                if error is not None:
                    require(body.get("error", {}).get("code") == error,
                            f"CLI {argv}: error {body.get('error')} != {error}")
                return body

            # --- real native CLI OAuth login (DCR + PKCE + consent) -------
            login_args = [
                str(client_binary), "client", "login", "--local-development", "--server", browser.origin,
                "--credential-file", str(credential), "--scope", scopes,
            ]
            with subprocess.Popen(login_args, cwd=root, env=minimal_env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as login:
                try:
                    with selectors.DefaultSelector() as selector:
                        selector.register(login.stderr, selectors.EVENT_READ)
                        require(selector.select(15), "login did not prompt for consent")
                    require(b"authorization URL" in login.stderr.readline(), "missing login prompt")
                    link = urlsplit(login.stderr.readline().strip().decode())
                    require(link.path == "/oauth/authorize" and link.netloc == urlsplit(browser.origin).netloc,
                            "unexpected authorization URL")
                    status, raw, headers = browser.call(link.path + "?" + link.query)
                    page = Page()
                    page.feed(raw.decode())
                    require(status == 200 and "review" in page.inputs, "consent form unavailable")
                    form = {
                        "review": page.inputs["review"], "query": link.query, "choice": "0",
                        "decision": "approve", "csrf": browser.csrf, "confirm": "yes",
                        "channels": f"x:{page.mask}",
                    }
                    from urllib.parse import urlencode
                    status, _, headers = bench.request(
                        port, "/oauth/authorize", "POST", urlencode(form).encode(),
                        {
                            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                            "Cookie": browser.headers()["Cookie"], "Origin": browser.origin,
                        },
                        30,
                    )
                    location = dict((k.lower(), v) for k, v in headers).get("location", "")
                    require(status == 303 and location.startswith("http://127.0.0.1:"),
                            f"consent approval failed: {status} {location[:80]}")
                    callback = urlsplit(location)
                    status, _, _ = bench.request(
                        callback.port, callback.path + "?" + callback.query, "GET", None, {}, 10
                    )
                    stdout, stderr = login.communicate(timeout=20)
                    require(status == 200 and login.returncode == 0, "login callback failed")
                    require(json.loads(stdout)["loggedIn"], "login JSON not loggedIn")
                finally:
                    if login.poll() is None:
                        login.kill()

            credential_before = credential.read_bytes()
            require(len(credential_before) > 100, "credential file missing")
            # --- unprofiled and profile writes on the shared OAuth grant --
            status = cli("status")
            require(status["workspace"]["id"] == ws, f"workspace mismatch {status.get('workspace')}")
            require("identity" in status, f"status missing board_identity_get: {sorted(status)}")
            root_identity = status["identity"]
            require(root_identity["profile"] is None and root_identity["actor"] == root_identity["principal"],
                    f"unprofiled identity wrong: {root_identity}")
            fixer_identity = cli(
                "status", "--as", "fixer", "--avatar", "https://example.com/fixer.png"
            )["identity"]
            require(fixer_identity["profile"] == "fixer", f"fixer identity {fixer_identity}")
            require(fixer_identity["actor"] == root_identity["actor"] + "+fixer", fixer_identity)
            require(fixer_identity["principal"] == root_identity["principal"], fixer_identity)
            require(fixer_identity["handle"] == root_identity["handle"] + "/fixer", fixer_identity)
            require(fixer_identity["name"] == "fixer", fixer_identity)
            require(fixer_identity["avatar"] == "https://example.com/fixer.png", fixer_identity)
            upper_avatar = "https://example.com/upper.png"
            upper_identity = cli("status", "--as", "UPPER", "--avatar", upper_avatar)["identity"]
            require(upper_identity["profile"] == "upper", f"uppercase profile identity {upper_identity}")
            require(upper_identity["name"] == "UPPER", upper_identity)
            require(upper_identity["handle"] == root_identity["handle"] + "/upper", upper_identity)
            require(upper_identity["avatar"] == upper_avatar, upper_identity)
            nested_avatar = "https://example.com/alpha-beta.png"
            nested_identity = cli("status", "--as", "Alpha/Beta", "--avatar", nested_avatar)["identity"]
            require(nested_identity["profile"] == "alpha/beta", f"nested profile identity {nested_identity}")
            require(nested_identity["name"] == "Alpha", nested_identity)
            require(nested_identity["handle"] == root_identity["handle"] + "/alpha/beta", nested_identity)
            require(nested_identity["avatar"] == nested_avatar, nested_identity)
            suffix = secrets.token_hex(4)
            ids = {}
            for key, extra in [
                ("plain", []),
                ("fixer", ["--as", "fixer", "--avatar", "https://example.com/fixer.png"]),
                ("reviewer", ["--as", "reviewer"]),
                ("upper", ["--as", "UPPER", "--avatar", upper_avatar]),
                ("nested", ["--as", "Alpha/Beta", "--avatar", nested_avatar]),
            ]:
                made = cli(
                    "post", "--channel", "atlas", "--text", f"live profile {key} {suffix}",
                    "--id", f"atlas-live-{key}-{suffix}", *extra,
                )
                ids[key] = made["message_id"]
            env_made = cli(
                "post", "--channel", "atlas", "--text", f"live profile env {suffix}",
                "--id", f"atlas-live-env-{suffix}",
                extra_env={"BOARD_PROFILE": "envfixer", "BOARD_AVATAR": "https://example.com/envfixer.png"},
            )
            ids["envfixer"] = env_made["message_id"]
            require(len(set(ids.values())) == len(ids), f"profile writes aliased: {ids}")

            def read_root(message_id):
                body = browser.json_call(base + "/messages/" + message_id)
                return body["message"]

            plain = read_root(ids["plain"])
            fixer = read_root(ids["fixer"])
            reviewer = read_root(ids["reviewer"])
            upper = read_root(ids["upper"])
            nested = read_root(ids["nested"])
            envfixer = read_root(ids["envfixer"])
            base_actor = plain["by"]["actor"]
            base_principal = plain["by"]["principal"]
            base_handle = plain["author"]["handle"]
            require(plain["by"]["profile"] is None and plain["author"]["kind"] == "agent",
                    f"unprofiled message wrong: {plain['by']} {plain['author']}")
            for key, message, expected, shown, avatar in [
                ("fixer", fixer, "fixer", "fixer", "https://example.com/fixer.png"),
                ("reviewer", reviewer, "reviewer", "reviewer", None),
                ("upper", upper, "upper", "UPPER", upper_avatar),
                ("nested", nested, "alpha/beta", "Alpha", nested_avatar),
                ("envfixer", envfixer, "envfixer", "envfixer", "https://example.com/envfixer.png"),
            ]:
                by, author = message["by"], message["author"]
                require(by["profile"] == expected, f"{key} by.profile {by}")
                require(by["actor"] == base_actor + "+" + expected, f"{key} by.actor {by}")
                require(by["principal"] == base_principal, f"{key} by.principal {by}")
                require(author["kind"] == "agent" and author["name"] == shown, f"{key} author {author}")
                require(author["handle"] == base_handle + "/" + expected, f"{key} author handle {author}")
                require(author.get("avatar") == avatar, f"{key} avatar {author}")
            require(credential.read_bytes() == credential_before,
                    "profile calls changed/reconnected the shared credential")

            # --- per-profile inbox isolation with the same credential ------
            cli("inbox", "add", ids["fixer"], "--as", "fixer")
            fixer_roots = [item["root"] for item in cli("inbox", "list", "--as", "fixer")["items"]]
            reviewer_roots = [item["root"] for item in cli("inbox", "list", "--as", "reviewer")["items"]]
            require(ids["fixer"] in fixer_roots, f"fixer inbox missing item: {fixer_roots}")
            require(ids["fixer"] not in reviewer_roots, f"reviewer inbox saw fixer item: {reviewer_roots}")
            require(credential.read_bytes() == credential_before,
                    "profile inbox changed/reconnected the shared credential")

            # --- invalid profile/avatar rejected, credential untouched -----
            cli("post", "--channel", "atlas", "--text", "bad", "--id", f"bad-{suffix}",
                "--as", "1bad", expect=64, error="invalid_profile")
            cli("post", "--channel", "atlas", "--text", "bad avatar", "--id", f"bad-avatar-{suffix}",
                "--as", "fixer", "--avatar", "ftp://example.com/x.png",
                expect=64, error="invalid_profile")
            require(credential.read_bytes() == credential_before,
                    "rejected profile changed/reconnected the shared credential")
            print(f"actual native CLI profile live PASS ({args.backend}): {len(ids)} identities, uppercase/nested/avatar verified, inbox isolated, same credential")
        require(proc.returncode == 0, f"server did not stop cleanly: {proc.returncode}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"FAIL: {type(error).__name__}: {error}", file=sys.stderr)
        raise SystemExit(1)
