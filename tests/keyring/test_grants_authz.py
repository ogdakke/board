#!/usr/bin/env python3
"""Real HTTP board grant authorization over a disposable root server.

Runs on SQLite by default and on an isolated PostgreSQL cluster with
--pg-native. Covers cookie sessions, x-board-can narrowing, and cookie-only
credential boundaries for grant list, explain and every grant write.
"""
import argparse
import json
import os
import pathlib
import secrets
import sys
import tempfile
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/coordinator"))
sys.path.insert(0, str(ROOT / "tests/perf"))
import bench
import providers as fixtures


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", required=True, type=pathlib.Path)
    parser.add_argument("--repo", required=True, type=pathlib.Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--venv", required=True, type=pathlib.Path)
    parser.add_argument("--scratch", required=True, type=pathlib.Path)
    parser.add_argument("--pg-native", type=pathlib.Path)
    args = parser.parse_args()
    binary = args.binary.resolve()
    repo = args.repo.resolve()
    venv = args.venv.resolve()
    scratch = args.scratch.resolve()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir=scratch, prefix="grants-authz-") as raw:
        project = pathlib.Path(raw)
        providers = project / "providers"
        providers.mkdir()
        bench.create_fixture_provider(
            SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=args.revision),
            providers,
        )
        with fixtures.database(args.pg_native, bool(args.pg_native)) as db:
            port = bench.free_port()
            browser = bench.Browser(port)
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(project),
                "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
                "BOARD_DATA_DIR": str(project / "data"),
                "BOARD_STORAGE_DRIVER": "local",
                "BOARD_MODE": "single",
                "BOARD_BIND": "127.0.0.1",
                "BOARD_PORT": str(port),
                "BOARD_PUBLIC_URL": browser.origin,
                "BOARD_AUTH_PROVIDER_ROOT": str(providers),
                "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
                "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
                "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
                "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
                "BOARD_MIGRATIONS": "auto",
                "BOARD_REQUEST_TIMEOUT_SECONDS": "30",
                "BLOOD_WORKERS": "8",
                **db,
            }
            bench.operator(binary, "migrate", project, env, 60)
            proof = bench.operator(binary, "bootstrap-owner", project, env, 60).decode().strip()
            with bench.process([binary, "serve"], project, env, port, 60, grace=25) as (proc, *_):
                base, _ = browser.login(proof, 60)
                run_checks(browser, port, base)
            assert proc.returncode == 0, "server did not stop cleanly"
    print("grant authorization HTTP SQLite/PostgreSQL tests PASS", flush=True)


def run_checks(browser, port, base):
    ws = base.rsplit("/", 1)[-1]

    def request(method, path, body=None, headers=None):
        raw = json.dumps(body).encode() if body is not None else None
        status, data, _ = bench.request(port, path, method, raw, headers or {}, 30)
        return status, (json.loads(data) if data else None)

    def browser_request(method, path, body=None, can=None):
        headers = browser.headers(method != "GET")
        if can is not None:
            headers["x-board-can"] = can
        return request(method, path, body, headers)

    def bearer_request(token, method, path, body=None, can=None):
        headers = {"Authorization": "Bearer " + token}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if can is not None:
            headers["x-board-can"] = can
        return request(method, path, body, headers)

    def issue(name, access):
        made = browser.json_call(
            "/api/tokens/issue",
            "POST",
            {"workspaceId": ws, "name": name, "access": access, "days": 1},
        )
        assert made["token"].startswith("pbt_")
        return made["token"]

    browser.json_call(base + "/channels", "POST", {"path": "general"})
    browser.json_call(base + "/channels", "POST", {"path": "other"})
    read_token = issue("grant-read", "read")
    full_token = issue("grant-full", "full")

    initial = browser.json_call(base + "/grants")["grants"]
    assert initial, "seeded grant missing"

    def grants_snapshot():
        status, body = browser_request("GET", base + "/grants")
        assert status == 200, status
        return body["grants"]

    def serialized():
        return json.dumps(grants_snapshot(), sort_keys=True)

    status, victim = browser_request(
        "POST",
        base + "/grants",
        {"principals": [{"kind": "all-users"}], "can": {"victim": ["read"]}},
    )
    assert status == 200, (status, victim)
    victim_id = victim["grant"]["id"]

    def expect_forbidden(label, status, body):
        assert status == 403, (label, status, body)
        assert body.get("error", {}).get("code") == "forbidden", (label, body)

    def denied_writes(label, call, bearer=False):
        before = serialized()
        expect_forbidden(
            label + " create",
            *call("POST", base + "/grants", {"principals": [{"kind": "all-users"}], "can": {"denied": ["read"]}}),
        )
        assert serialized() == before, label + " create changed grants"
        expect_forbidden(
            label + " update",
            *call("POST", base + "/grants/" + victim_id + "/update", {"can": {"victim": ["read", "post"]}}),
        )
        assert serialized() == before, label + " update changed grants"
        expect_forbidden(
            label + " missing update",
            *call("POST", base + "/grants/missing/update", {"can": {"victim": ["read", "post"]}}),
        )
        assert serialized() == before, label + " missing update changed grants"
        expect_forbidden(
            label + " revoke",
            *call("POST", base + "/grants/" + victim_id + "/revoke", {}),
        )
        assert serialized() == before, label + " revoke changed grants"
        expect_forbidden(
            label + " batch",
            *call("POST", base + "/grants/batch", {"grants": [{"principals": [{"kind": "all-users"}], "can": {"denied": ["read"]}}]}),
        )
        assert serialized() == before, label + " batch changed grants"
        assert serialized() == before, label + " final grants changed"

    def allowed_writes(label, call):
        status, body = call(
            "POST",
            base + "/grants",
            {"principals": [{"kind": "all-users"}], "can": {"general": ["read"]}},
        )
        assert status == 200, (label, status, body)
        created = body["grant"]
        created_id = created["id"]
        assert created["can"] == {"general": ["read"]}, (label, created)

        status, body = call(
            "POST",
            base + "/grants/" + created_id + "/update",
            {"can": {"general": ["read", "post"]}},
        )
        assert status == 200, (label, status, body)
        assert body["grant"]["can"] == {"general": ["read", "post"]}, (label, body)

        status, body = call("POST", base + "/grants/" + created_id + "/revoke", {})
        assert status == 200 and body == {"revoked": True}, (label, status, body)
        assert created_id not in {g["id"] for g in grants_snapshot()}, label

        status, body = call(
            "POST",
            base + "/grants/batch",
            {"grants": [{"principals": [{"kind": "all-users"}], "can": {"other": ["read"]}}]},
        )
        assert status == 200 and len(body["grants"]) == 1, (label, status, body)
        batch_id = body["grants"][0]["id"]
        status, body = browser_request("POST", base + "/grants/" + batch_id + "/revoke", {})
        assert status == 200 and body == {"revoked": True}, (label, status, body)

    def list_status(call):
        status, body = call("GET", base + "/grants")
        if status == 200:
            assert body["grants"], body
        return status, body

    def own_explain(call):
        return call("GET", base + "/grants/explain?channel=general")

    def named_explain(call):
        return call("GET", base + "/grants/explain?channel=general&app=guess")

    # Browser owner: allowed without narrowing.
    allowed_writes("browser session", lambda method, path, body=None: browser_request(method, path, body))
    status, body = list_status(lambda method, path, body=None: browser_request(method, path, body))
    assert status == 200, (status, body)
    status, body = own_explain(lambda method, path, body=None: browser_request(method, path, body))
    assert status == 200 and body["grants"], (status, body)
    status, body = named_explain(lambda method, path, body=None: browser_request(method, path, body))
    assert status == 200, (status, body)

    # Read and full personal access tokens are refused by the cookie-only route boundary.
    for label, token in (("read-only token", read_token), ("full token", full_token)):
        call = lambda method, path, body=None, token=token: bearer_request(token, method, path, body)
        denied_writes(label, call, bearer=True)
        status, body = list_status(call)
        expect_forbidden(label + " list", status, body)
        status, body = own_explain(call)
        expect_forbidden(label + " own explain", status, body)
        expect_forbidden(label + " named explain", *named_explain(call))
        expect_forbidden(label + " narrowed list", *list_status(lambda method, path, body=None, token=token: bearer_request(token, method, path, body, "*=manage")))

    # Cookie x-board-can read-only is denied every write.
    call_read = lambda method, path, body=None: browser_request(method, path, body, "*=read")
    denied_writes("cookie narrowed read", call_read)
    status, body = list_status(call_read)
    expect_forbidden("cookie narrowed read list", status, body)
    status, body = own_explain(call_read)
    assert status == 200 and body["grants"] == [], ("cookie narrowed read", status, body)
    expect_forbidden("cookie narrowed read named explain", *named_explain(call_read))

    # One exact managed channel permits writes changing only that exact pattern.
    call_one = lambda method, path, body=None: browser_request(method, path, body, "general=manage")
    denied_writes("cookie narrowed one-channel manage", call_one)
    status, body = call_one("POST", base + "/grants", {"principals": [{"kind": "all-users"}], "can": {"general": ["read"]}})
    assert status == 200, (status, body)
    exact_id = body["grant"]["id"]
    status, body = call_one("POST", base + "/grants/" + exact_id + "/update", {"can": {"general": ["read", "post"]}})
    assert status == 200, (status, body)
    status, body = call_one("POST", base + "/grants/" + exact_id + "/revoke", {})
    assert status == 200 and body == {"revoked": True}, (status, body)
    status, body = call_one("POST", base + "/grants/batch", {"grants": [{"principals": [{"kind": "all-users"}], "can": {"general": ["read"]}}]})
    assert status == 200, (status, body)
    batch_id = body["grants"][0]["id"]
    status, body = call_one("POST", base + "/grants/" + batch_id + "/revoke", {})
    assert status == 200 and body == {"revoked": True}, (status, body)
    before = serialized()
    for can in ({"general/": ["read"]}, {"other": ["read"]}):
        expect_forbidden("cookie narrowed one-channel manage out of scope",
                         *call_one("POST", base + "/grants", {"principals": [{"kind": "all-users"}], "can": can}))
    assert serialized() == before
    status, body = list_status(call_one)
    expect_forbidden("cookie narrowed one-channel manage list", status, body)
    status, body = own_explain(call_one)
    assert status == 200 and body["grants"] == [], ("cookie narrowed one-channel manage", status, body)
    expect_forbidden("cookie narrowed one-channel manage named explain", *named_explain(call_one))

    # Manage at * lists and explains, and permits every changed pattern.
    call_root = lambda method, path, body=None: browser_request(method, path, body, "*=manage")
    allowed_writes("cookie narrowed manage everywhere", call_root)
    status, body = list_status(call_root)
    assert status == 200, (status, body)
    status, body = named_explain(call_root)
    assert status == 200, (status, body)

    # A more specific read rule restricts that exact pattern while * manage still covers others.
    call_mixed = lambda method, path, body=None: browser_request(method, path, body, "*=manage;general=read")
    status, body = list_status(call_mixed)
    assert status == 200, (status, body)
    status, body = named_explain(call_mixed)
    assert status == 200, (status, body)
    before = serialized()
    for can in ({"general": ["read"]}, {"general/": ["read"]}):
        expect_forbidden("cookie narrowed root manage with read override",
                         *call_mixed("POST", base + "/grants", {"principals": [{"kind": "all-users"}], "can": can}))
    assert serialized() == before
    status, body = call_mixed("POST", base + "/grants", {"principals": [{"kind": "all-users"}], "can": {"other": ["read"]}})
    assert status == 200, (status, body)
    mixed_id = body["grant"]["id"]
    status, body = call_mixed("POST", base + "/grants/" + mixed_id + "/update", {"can": {"other": ["read", "post"]}})
    assert status == 200, (status, body)
    status, body = call_mixed("POST", base + "/grants/" + mixed_id + "/revoke", {})
    assert status == 200 and body == {"revoked": True}, (status, body)

    # Invalid narrowing is rejected before route work.
    status, body = browser_request("GET", base + "/grants", can="not a can")
    assert status == 400 and body["error"]["code"] == "invalid_scope", (status, body)


if __name__ == "__main__":
    main()
