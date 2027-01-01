#!/usr/bin/env python3
"""Backpressured ordinary HTTP response check against a real native listener.

Runs with BOARD_STREAM_IDLE_SECONDS=8 (above the old 5s global cap). A slow
reader pauses for >5s mid-response; a correctly configured write_ms preserves
the response, while a server-wide 5s write timeout would close it early.
Disposable loopback data and signed fixture only; no production access.
"""
import argparse, contextlib, json, os, pathlib, secrets, socket, sys, tempfile, time
from types import SimpleNamespace

repo = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/coordinator"))
import bench
import providers as fixtures


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--binary", required=True, type=pathlib.Path)
    p.add_argument("--venv", required=True, type=pathlib.Path)
    p.add_argument("--revision", required=True)
    p.add_argument("--scratch", required=True, type=pathlib.Path)
    p.add_argument("--backend", choices=["sqlite"], default="sqlite")
    a = p.parse_args()
    binary = a.binary.resolve()
    scratch = a.scratch.resolve()
    with tempfile.TemporaryDirectory(dir=scratch, prefix="beacon-backpressure-") as raw:
        root = pathlib.Path(raw)
        providers = root / "providers"
        providers.mkdir()
        bench.create_fixture_provider(SimpleNamespace(
            fixture_repo=repo, fixture_venv=a.venv, revision=a.revision), providers)
        port = bench.free_port()
        origin = f"http://127.0.0.1:{port}"
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root),
            "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
            "BOARD_DATA_DIR": str(root / "data"), "BOARD_STORAGE_DRIVER": "local",
            "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port), "BOARD_PUBLIC_URL": origin,
            "BOARD_AUTH_PROVIDER_ROOT": str(providers),
            "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
            "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32),
            "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
            "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32),
            "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "30",
            "BOARD_STREAM_IDLE_SECONDS": "8",
            "BLOOD_WORKERS": "8",
        }
        bench.operator(binary, "migrate", root, env, 60)
        proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
        with bench.serve(binary, root, env, port, 60, grace=25) as (_proc, *_, port, origin):
            browser = bench.Browser(port)
            base, _ = browser.login(proof, 60)
            ws = base.rsplit("/", 1)[1]
            browser.json_call(base + "/channels", "POST", {"path": "general"})
            filler = "x" * 7800
            marker = "slow-reader-tail-marker"
            for i in range(220):
                text = f"{marker}-{i} {filler}"
                browser.json_call(base + "/messages", "POST",
                                  {"channel": "general", "text": text, "id": f"slow-{i}"})
            cookie = "; ".join(k + "=" + v for k, v in browser.cookies.items())
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            sock.settimeout(20)
            sock.connect(("127.0.0.1", port))
            path = f"/workspaces/{ws}/messages?channel=general&limit=500"
            req = (f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                   f"Cookie: {cookie}\r\nAccept: application/json\r\nConnection: close\r\n\r\n")
            sock.sendall(req.encode())
            raw_http = sock.makefile("rb")
            status_line = raw_http.readline()
            headers = {}
            while True:
                line = raw_http.readline()
                if line in (b"\r\n", b"\n", b""):
                    break
                k, _, v = line.decode("latin-1").partition(":")
                headers[k.strip().lower()] = v.strip()
            assert b"200" in status_line, status_line
            # Pause longer than the old server-wide 5s cap while the response
            # is backpressured (the body is ~1.7MB, far over the small receive
            # buffer), then drain it at full speed.
            time.sleep(5.6)
            body = raw_http.read()
            sock.close()
            encoding = headers.get("transfer-encoding", "").lower()
            if "chunked" in encoding:
                out = bytearray()
                data = body
                while data:
                    line, _, rest = data.partition(b"\r\n")
                    size = int(line.split(b";", 1)[0], 16)
                    if size == 0:
                        break
                    out.extend(rest[:size])
                    data = rest[size + 2:]
                body = bytes(out)
            assert b"200" not in status_line or len(body) > 1_000_000, (
                f"slow-reader response was truncated: {len(body)} bytes, headers={headers}")
            parsed = json.loads(body)
            assert len(parsed.get("messages", [])) >= 220, len(parsed.get("messages", []))
            assert any(marker in m.get("text", "") for m in parsed["messages"]), "tail marker missing"
            print("PASS backpressure: >5s slow-read ordinary response preserved with configured stream_idle_seconds")


if __name__ == "__main__":
    main()
