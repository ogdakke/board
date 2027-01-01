#!/usr/bin/env python3
"""Gauge independent black-box fixtures.

Disposable loopback service only. Reuses the repository's signed A2 provider
fixture harness and native process/HTTP client helpers, but all assertions in
tests/gauge are authored independently and exercise only the built native
entry points (serve, migrate, bootstrap-owner, client) and the built web app.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import pathlib
import secrets
import shutil
import sys
import tempfile
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

REPO = pathlib.Path(__file__).resolve().parents[2].resolve()
sys.path.insert(0, str(REPO / "tests/perf"))
sys.path.insert(0, str(REPO / "tests/coordinator"))
sys.path.insert(0, str(REPO / "tests/d2"))

import bench  # noqa: E402


def sha256_file(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok, label):
    if not ok:
        raise AssertionError(label)


def invited_member(owner: bench.Browser, port: int, base: str, label: str = "member"):
    """Create a second real browser session through the owner invitation flow.

    The signed fixture helper maps the `member` authorization code to its one
    fixed synthetic member identity; email must match that fixture identity.
    """
    workspace = base.rsplit("/", 1)[-1]
    invite = owner.json_call(
        "/api/invitations/issue",
        "POST",
        {
            "workspaceId": workspace,
            "role": "member",
            "email": "member@example.invalid",
        },
    )
    member = bench.Browser(port)
    session = member.json_call("/api/session")
    require(session.get("state") == "signedOut", "fresh member session was not signed out")
    member.csrf = session["csrf"]
    started = member.json_call(
        "/auth/google/start",
        "POST",
        {"enrollment": "invite", "token": invite["token"], "workspaceId": workspace},
    )
    auth = urlsplit(started["authorizationUrl"])
    require(auth.scheme == "https" and auth.hostname == "accounts.google.com", "unexpected fixture provider origin")
    state = parse_qs(auth.query)["state"][0]
    status, _, headers = member.call(
        "/auth/google/callback?" + urlencode({"state": state, "code": "member"})
    )
    require(
        status == 303 and any(k.lower() == "location" and v == "/board/workspaces" for k, v in headers),
        f"member callback failed ({status})",
    )
    established = member.json_call("/api/session")
    require(
        established.get("state") == "signedIn"
        and len(established.get("workspaces", [])) == 1
        and established["workspaces"][0]["apiBase"] == base,
        "member session not bound to the expected workspace",
    )
    member.csrf = established["csrf"]
    return member


def session_payload(browser: bench.Browser):
    return {"cookies": dict(browser.cookies), "csrf": browser.csrf}


@contextlib.contextmanager
def service(
    binary: pathlib.Path,
    venv: pathlib.Path,
    revision: str,
    scratch: pathlib.Path,
    *,
    backend: str = "sqlite",
    pg_native: pathlib.Path | None = None,
    mcp: bool = False,
    env_extra: dict | None = None,
):
    """Run an actual migrated native listener on disposable loopback data."""
    binary = pathlib.Path(binary).resolve()
    venv = pathlib.Path(venv).resolve()
    scratch = pathlib.Path(scratch).resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    os.umask(0o077)
    if backend not in ("sqlite", "postgres"):
        raise ValueError("backend must be sqlite or postgres")
    if backend == "postgres" and not pg_native:
        raise ValueError("postgres backend requires --pg-native")
    if backend == "sqlite":
        db_cm = contextlib.nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    else:
        import providers as fixtures  # requires psycopg in the invoking interpreter
        db_cm = fixtures.database(pathlib.Path(pg_native).resolve(), True)
    with tempfile.TemporaryDirectory(dir=scratch, prefix="gauge-pack-") as pack_raw, \
         tempfile.TemporaryDirectory(dir=scratch, prefix="gauge-data-") as data_raw, \
         db_cm as db_env:
        pack = pathlib.Path(pack_raw)
        root = pathlib.Path(data_raw)
        bench.create_fixture_provider(
            SimpleNamespace(fixture_repo=REPO, fixture_venv=venv, revision=revision), pack
        )
        if mcp:
            mcp_dir = pack / "mcp"
            mcp_dir.mkdir()
            shutil.copytree(
                venv,
                mcp_dir / "venv",
                symlinks=False,
                ignore=lambda path, names: ["lib64"] if pathlib.Path(path) == venv and "lib64" in names else [],
            )
            for name in ("helper.py", "authorization.py"):
                shutil.copyfile(REPO / "src/auth/mcp" / name, mcp_dir / name)
        # The actual built web tree is copied into disposable owner-only data.
        web = root / "web"
        shutil.copytree(REPO / "web/dist", web, symlinks=False)
        port = bench.free_port()
        browser = bench.Browser(port)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(root),
            "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
            "BOARD_DATA_DIR": str(root / "data"),
            "BOARD_STORAGE_DRIVER": "local",
            "BOARD_MODE": "single",
            "BOARD_BIND": "127.0.0.1",
            "BOARD_PORT": str(port),
            "BOARD_PUBLIC_URL": browser.origin,
            "BOARD_AUTH_PROVIDER_ROOT": str(pack),
            "BOARD_WEB_ROOT": str(web),
            "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
            "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
            "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
            "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
            "BOARD_MIGRATIONS": "auto",
            "BOARD_REQUEST_TIMEOUT_SECONDS": "30",
            "BLOOD_WORKERS": "8",
            **({"BOARD_MCP_ENABLED": "true"} if mcp else {}),
            **db_env,
            **(env_extra or {}),
        }
        bench.operator(binary, "migrate", root, env, 60)
        proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
        with bench.process([binary, "serve"], root, env, port, 60, grace=25) as (proc, monitor, started, ready):
            base, login_ms = browser.login(proof, 60)
            ctx = SimpleNamespace(
                binary=binary,
                revision=revision,
                venv=venv,
                root=root,
                pack=pack,
                port=port,
                origin=browser.origin,
                browser=browser,
                proof=proof,
                env=env,
                base=base,
                workspace_id=base.rsplit("/", 1)[-1],
                proc=proc,
                monitor=monitor,
                login_ms=login_ms,
                backend=backend,
            )
            yield ctx
            require(proc.poll() is None, "server exited before clean shutdown request")
        require(proc.returncode == 0, f"server did not shut down cleanly ({proc.returncode})")


def write_report(path: pathlib.Path, report: dict):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n")
