#!/usr/bin/env python3
"""Check Plasma's own POST /attachments accepts Board CLI's small-upload shape.

Uses a disposable native listener with the signed fixture and browser session
headers (server bearer auth is not changed). Sends raw file bytes with no
x-board-channel, content-type and x-board-filename, checks the returned 201
attachment, staged read, message link and stored bytes.
"""
import argparse, base64, contextlib, json, os, pathlib, secrets, sys, tempfile, urllib.parse
from types import SimpleNamespace

repo = pathlib.Path(__file__).parents[2].resolve()
sys.path.insert(0, str(repo / "tests/coordinator"))
sys.path.insert(0, str(repo / "tests/perf"))
import providers as fixtures  # noqa
import bench


def need(ok, msg):
    if not ok:
        raise AssertionError(msg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", type=pathlib.Path, required=True)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--venv", type=pathlib.Path, required=True)
    ap.add_argument("--scratch", type=pathlib.Path, required=True)
    ap.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    ap.add_argument("--pg-native", type=pathlib.Path)
    a = ap.parse_args()
    os.umask(0o077)
    binary = a.binary.resolve(); venv = a.venv.resolve(); scratch = a.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    with fixtures.database(a.pg_native, a.backend == "postgres") as db_env, \
         tempfile.TemporaryDirectory(dir=scratch, prefix="cli-files-pack-") as pack, \
         tempfile.TemporaryDirectory(dir=scratch, prefix="cli-files-data-") as data:
        packs = pathlib.Path(pack); root = pathlib.Path(data)
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=a.revision), packs)
        port = bench.free_port(); browser = bench.Browser(port)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root),
               "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
               "BOARD_DATA_DIR": str(root / "data"), "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port),
               "BOARD_PUBLIC_URL": browser.origin, "BOARD_MODE": "single", "BOARD_AUTH_PROVIDER_ROOT": str(packs),
               "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
               "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
               "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32), "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
               "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "30", "BLOOD_WORKERS": "8",
               **db_env, "BOARD_STORAGE_DRIVER": "local"}
        bench.operator(binary, "migrate", root, env, 60)
        proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
        with bench.process([binary, "serve"], root, env, port, 60, grace=25) as (proc, *_):
            base, _ = browser.login(proof, 60)
            browser.json_call(base + "/channels", "POST", {"path": "integration"})
            def upload(data, name, media="application/octet-stream"):
                headers = browser.headers(True)
                headers.update({"Content-Type": media, "X-Board-Filename": urllib.parse.quote(name, safe="!~*'()-_.")})
                st, raw, _ = bench.request(port, base + "/attachments", "POST", data, headers, 30)
                return st, raw
            payload = bytes(range(256)) * 4
            name = "Sp ace % ü.bin"
            st, raw = upload(payload, name, "application/octet-stream")
            need(st == 201, f"small upload status {st} {raw[:300]!r}")
            att = json.loads(raw)["attachment"]
            need(att["name"] == name and att["type"] == "application/octet-stream" and att["size"] == len(payload), att)
            # Staged upload is readable by its uploader before linking and not tied to a channel yet.
            st, got, _ = browser.call(base + "/attachments/" + att["id"])
            need(st == 200 and got == payload, f"staged read {st} {len(got) if isinstance(got, (bytes, bytearray)) else got!r}")
            linked = browser.json_call(base + "/messages", "POST",
                                       {"channel": "integration", "text": "small linked", "attachments": [att["id"]]})
            need(linked["message"]["attachments"] == [att], linked)
            st, got, _ = browser.call(base + "/attachments/" + att["id"])
            need(st == 200 and got == payload, f"linked read {st}")
            # Empty file follows Board's invalid_request; exactly 4 MiB is accepted; 4 MiB + 1 is refused.
            st, raw = upload(b"", "empty.bin")
            need(st == 400, f"empty status {st} {raw[:200]!r}")
            four = b"m" * (4 * 1024 * 1024)
            st, raw = upload(four, "four.bin")
            need(st == 201 and json.loads(raw)["attachment"]["size"] == len(four), f"4MiB status {st} {raw[:200]!r}")
            st, raw = upload(four + b"x", "over.bin")
            need(st == 413, f"4MiB+1 status {st} {raw[:200]!r}")
            print(f"{a.backend} Plasma POST /attachments accepts Board one-request uploads PASS")
        need(proc.returncode == 0, f"server exited {proc.returncode}")


if __name__ == "__main__":
    main()
