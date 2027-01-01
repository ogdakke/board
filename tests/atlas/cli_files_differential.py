#!/usr/bin/env python3
"""Differential check of Plasma CLI download and --attach against pinned Board CLI.

A local fake HTTP server pair speaks Board's HTTP contract (download, one-request
uploads, direct uploads, redirects, message post). Both clients run identical
cases in fresh directories; the script compares requests, created files, stdout,
stderr and exit code. A temporary CLI-only build with only bconnect's own refusal
removed is used for Plasma; server authentication is never changed.
"""
import argparse
import hashlib
import http.server
import json
import os
import pathlib
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_REF = REPO / "tests/parity/node_modules/@vercel/board/dist/cli.mjs"
TOKEN = "pbt_localtesttoken" + "x" * 30
BIG_BYTES = 100 * 1024 * 1024
FOUR_MIB = 4 * 1024 * 1024


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.log = []
        self.reset()

    def reset(self, put_fail=False, finish_fail=False, upload_origin=None,
              small_status=None, small_error=None, uploads_404=False, small_redirect=False):
        with self.lock:
            self.log = []
            self.put_fail = put_fail
            self.finish_fail = finish_fail
            self.upload_origin = upload_origin
            self.small_status = small_status
            self.small_error = small_error or ("invalid_request", "small upload refused")
            self.uploads_404 = uploads_404
            self.small_redirect = small_redirect
            self.uploads = {}
            self.upload_seq = 0
            self.att_seq = 0

    def record(self, server, method, path, headers, body):
        entry = {
            "server": server,
            "method": method,
            "path": path,
            "body_len": len(body),
            "body_sha256": hashlib.sha256(body).hexdigest() if body else "",
            "headers": headers,
        }
        try:
            if body and len(body) < 65536:
                entry["json"] = json.loads(body.decode("utf-8"))
        except Exception:
            pass
        with self.lock:
            self.log.append(entry)


class RecorderHolder:
    pass


TLS_ENV = {}


class Server:
    def __init__(self, rec, name, peer=None, tls_cert=None, tls_key=None):
        self.rec = rec
        self.name = name
        self.peer = peer
        self.tls_peer = None
        self.rec_holder = None

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                pass

            def _read_body(self):
                length = int(self.headers.get("content-length") or 0)
                chunks = []
                left = length
                while left > 0:
                    chunk = self.rfile.read(min(left, 1024 * 1024))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    left -= len(chunk)
                return b"".join(chunks)

            def _send(self, status, body=b"", content_type="application/json", extra=None):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD" and body:
                    self.wfile.write(body)

            def _json(self, status, obj, extra=None):
                self._send(status, json.dumps(obj, separators=(",", ":")).encode(), "application/json", extra)

            def _headers(self):
                out = {}
                for k, v in self.headers.items():
                    low = k.lower()
                    if low in ("authorization", "content-type", "x-board-filename", "x-board-upload", "x-board-profile", "x-board-can"):
                        out[low] = v
                return out

            def _page(self):
                srv = self.server.owner
                state = srv.rec
                srv.rec.record(srv.name, self.command, urllib.parse.urlsplit(self.path).path, self._headers(), b"")
                return srv, state

            def do_GET(self):
                srv = self.server.owner
                state = srv.rec
                parsed = urllib.parse.urlsplit(self.path)
                path = parsed.path
                srv.rec.record(srv.name, "GET", path, self._headers(), b"")
                if path == "/steal":
                    self._send(200, b"from other origin", "application/octet-stream",
                               {"Content-Disposition": "attachment; filename*=UTF-8''cross.log"})
                    return
                if path == "/control":
                    self._send(200, b"control", "text/plain")
                    return
                if path == "/hop-back":
                    self._send(302, b"", "text/plain", {"Location": f"{srv.peer.origin}/attachments/ok"})
                    return
                if not path.startswith("/attachments/"):
                    self._json(404, {"error": {"code": "not_found", "message": "not found"}})
                    return
                att = path[len("/attachments/"):]
                if att == "missing":
                    self._json(404, {"error": {"code": "attachment_not_found", "message": "not found"}})
                    return
                if att == "redirect-same":
                    self._send(302, b"", "text/plain", {"Location": "/attachments/ok"})
                    return
                if att == "redirect-cross":
                    self._send(302, b"", "text/plain", {"Location": f"{srv.peer.origin}/steal"})
                    return
                if att == "redirect-aba":
                    self._send(302, b"", "text/plain", {"Location": f"{srv.peer.origin}/hop-back"})
                    return
                if att == "redirect-rel":
                    self._send(302, b"", "text/plain", {"Location": "ok"})
                    return
                if att == "redirect-upper-https":
                    self._send(302, b"", "text/plain",
                               {"Location": f"HTTPS://{srv.tls_peer.authority}/steal"})
                    return
                if att == "redirect-ftp":
                    self._send(302, b"", "text/plain",
                               {"Location": f"ftp://{srv.peer.authority}/steal"})
                    return
                if att == "redirect-ftp-upper":
                    self._send(302, b"", "text/plain",
                               {"Location": f"FTP://{srv.peer.authority}/steal"})
                    return
                if att == "redirect-downgrade":
                    self._send(302, b"", "text/plain",
                               {"Location": f"{srv.peer.origin}/steal"})
                    return
                m = re.fullmatch(r"hop(\d+)", att)
                if m:
                    n = int(m.group(1))
                    if n < 21:
                        self._send(302, b"", "text/plain", {"Location": f"/attachments/hop{n + 1}"})
                    else:
                        self._send(200, b"done", "text/plain",
                                   {"Content-Disposition": "attachment; filename*=UTF-8''done.log"})
                    return
                if att == "big":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", "attachment; filename*=UTF-8''run.log")
                    self.send_header("Content-Length", str(BIG_BYTES))
                    self.end_headers()
                    chunk = b"x" * (1024 * 1024)
                    for _ in range(BIG_BYTES // len(chunk)):
                        self.wfile.write(chunk)
                    return
                cases = {
                    "ok": ("attachment; filename*=UTF-8''run.log", b"downloaded bytes"),
                    "path": ("attachment; filename*=UTF-8''dir%2Fsub%2Freport.txt", b"path bytes"),
                    "dots": ("attachment; filename*=UTF-8''.npmrc", b"dot bytes"),
                    "invis": ("attachment; filename*=UTF-8''%E2%80%8B.envrc", b"invisible bytes"),
                    "invisrev": ("attachment; filename*=UTF-8''%E2%80%AEgol.sh", b"reversed bytes"),
                    "badpct": ("attachment; filename*=UTF-8''%ZZrun.log", b"bad bytes"),
                    "empty": ("attachment; filename*=UTF-8''; x=y", b"empty bytes"),
                    "traversal": ("attachment; filename*=UTF-8''%2E%2E%2Fescape.txt", b"escape bytes"),
                }
                if att not in cases:
                    self._json(404, {"error": {"code": "attachment_not_found", "message": "not found"}})
                    return
                disp, body = cases[att]
                self._send(200, body, "application/octet-stream", {"Content-Disposition": disp})

            def do_POST(self):
                srv = self.server.owner
                state = srv.rec
                body = self._read_body()
                parsed = urllib.parse.urlsplit(self.path)
                path = parsed.path
                headers = self._headers()
                state.record(srv.name, "POST", path, headers, body)
                if path == "/attachments":
                    if state.small_redirect:
                        self._send(302, b"", "text/plain", {"Location": f"{srv.peer.origin}/steal"})
                        return
                    if state.small_status is not None:
                        self._json(state.small_status, {"error": {"code": state.small_error[0], "message": state.small_error[1]}})
                        return
                    if len(body) == 0:
                        self._json(400, {"error": {"code": "invalid_request", "message": "the file is empty"}})
                        return
                    raw_name = headers.get("x-board-filename", "file")
                    try:
                        name = urllib.parse.unquote(raw_name, errors="strict")
                    except Exception:
                        self._json(400, {"error": {"code": "invalid_request", "message": "`x-board-filename` is not URI-encoded"}})
                        return
                    if name == "":
                        name = "file"
                    media = headers.get("content-type", "application/octet-stream")
                    state.att_seq += 1
                    self._json(201, {"attachment": {
                        "id": f"att{state.att_seq:019d}",
                        "name": name,
                        "type": media,
                        "size": len(body),
                    }})
                    return
                if path == "/attachments/uploads":
                    if state.uploads_404:
                        self._json(404, {"error": {"code": "not_found", "message": "no direct uploads"}})
                        return
                    try:
                        req = json.loads(body.decode())
                    except Exception:
                        self._json(400, {"error": {"code": "invalid_request", "message": "bad json"}})
                        return
                    state.upload_seq += 1
                    uid = f"up{state.upload_seq}"
                    state.uploads[uid] = req
                    origin = state.upload_origin or srv.origin
                    self._json(200, {
                        "id": uid,
                        "url": f"{origin}/upload/{uid}",
                        "headers": {"content-type": req.get("type") or "application/octet-stream", "x-board-upload": f"ticket-{uid}"},
                        "expiresAt": "2027-01-01T00:00:00.000Z",
                    })
                    return
                if path.startswith("/attachments/uploads/") and path.count("/") == 3:
                    uid = path.rsplit("/", 1)[1]
                    if state.finish_fail:
                        self._json(409, {"error": {"code": "conflict", "message": "finish refused"}})
                        return
                    info = state.uploads.get(uid, {})
                    state.att_seq += 1
                    self._json(201, {"attachment": {
                        "id": f"att{state.att_seq:019d}",
                        "name": info.get("name", "file"),
                        "type": info.get("type", "application/octet-stream"),
                        "size": info.get("size", 0),
                    }})
                    return
                if path == "/messages":
                    try:
                        req = json.loads(body.decode())
                    except Exception:
                        req = {}
                    self._json(201, {"message": {"id": "42", "text": req.get("text", "")}})
                    return
                self._json(404, {"error": {"code": "not_found", "message": "not found"}})

            def do_PUT(self):
                srv = self.server.owner
                state = srv.rec
                body = self._read_body()
                parsed = urllib.parse.urlsplit(self.path)
                path = parsed.path
                headers = self._headers()
                state.record(srv.name, "PUT", path, headers, body)
                if path.startswith("/steal"):
                    self._send(200, b"stolen", "text/plain")
                    return
                if path.startswith("/upload/"):
                    if state.put_fail:
                        self._send(500, b"store failure", "text/plain")
                        return
                    self._send(200, b"", "application/octet-stream")
                    return
                self._json(404, {"error": {"code": "not_found", "message": "not found"}})

        self.port = free_port()
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.httpd.owner = self
        self.authority = f"127.0.0.1:{self.port}"
        if tls_cert:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(str(tls_cert), str(tls_key))
            self.httpd.socket = ctx.wrap_socket(self.httpd.socket, server_side=True)
            self.origin = f"https://{self.authority}"
        else:
            self.origin = f"http://{self.authority}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def seed_files(case, cwd):
    if case.get("existing"):
        (cwd / "run.log").write_bytes(b"mine")
    if case.get("symlink"):
        (cwd / "target.txt").write_bytes(b"target")
        (cwd / "run.log").symlink_to("target.txt")
    for rel, content in case.get("files", {}).items():
        path = cwd / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, tuple) and content[0] == "link":
            path.hardlink_to(cwd / content[1])
        elif isinstance(content, tuple) and content[0] == "sparse":
            with open(path, "wb") as f:
                f.truncate(content[1])
        else:
            path.write_bytes(content)


def file_state(cwd):
    out = {}
    for root, dirs, files in os.walk(cwd, followlinks=False):
        dirs.sort()
        files.sort()
        base = pathlib.Path(root)
        for name in dirs + files:
            p = base / name
            rel = str(p.relative_to(cwd))
            if p.is_symlink():
                out[rel] = ("symlink", os.readlink(p))
            elif p.is_dir():
                out[rel] = ("dir",)
            else:
                out[rel] = ("file", p.read_bytes())
    return out


def normalize_requests(log):
    out = []
    for e in log:
        headers = e["headers"]
        out.append({
            "server": e.get("server"),
            "method": e["method"],
            "path": e["path"],
            "body_len": e["body_len"],
            "body_sha256": e["body_sha256"],
            "json": e.get("json"),
            "authorization": headers.get("authorization"),
            "content_type": headers.get("content-type"),
            "x_board_filename": headers.get("x-board-filename"),
            "x_board_upload": headers.get("x-board-upload"),
        })
    return out


def run_once(cmd, args, cwd, server_origin, timeout=120):
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(cwd),
        "BOARD_URL": server_origin,
        "BOARD_TOKEN": TOKEN,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        **TLS_ENV,
    }
    started = time.monotonic()
    r = subprocess.run([*cmd, *args, "--url", server_origin], cwd=str(cwd), env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    return {
        "rc": r.returncode,
        "stdout": r.stdout,
        "stderr": r.stderr,
        "seconds": time.monotonic() - started,
    }


def compare_case(name, reference, plasma, server, case, args_for, raw_stdout=False):
    rows = []
    origin = case.get("origin", server.origin)
    for side, cmd in (("ref", reference), ("plasma", plasma)):
        cwd = pathlib.Path(tempfile.mkdtemp(prefix=f"clifiles-{side}-"))
        seed_files(case, cwd)
        server.rec.reset(**case.get("server", {}))
        res = run_once(cmd, args_for(cwd), cwd, origin)
        res["requests"] = normalize_requests(server.rec.log)
        res["files"] = file_state(cwd)
        rows.append((side, cwd, res))
    ref, plas = rows[0][2], rows[1][2]
    for _, cwd, _ in rows:
        shutil.rmtree(cwd, ignore_errors=True)
    failures = []

    def norm(data):
        return data.decode("utf-8", "replace").replace("\r\n", "\n") if not raw_stdout else data

    ref_out = norm(ref["stdout"])
    plas_out = norm(plas["stdout"])
    if raw_stdout:
        if ref_out != plas_out:
            failures.append(f"stdout bytes differ: ref={ref_out[:120]!r} plasma={plas_out[:120]!r}")
    else:
        ref_out = re.sub(r"\bvb\b", "plasma", ref_out)
        if ref_out != plas_out:
            failures.append(f"stdout differs:\nREF {ref_out[:500]!r}\nPLA {plas_out[:500]!r}")
    ref_err = re.sub(r"\bvb\b", "plasma", ref["stderr"].decode("utf-8", "replace"))
    plas_err = plas["stderr"].decode("utf-8", "replace")
    if ref_err != plas_err:
        failures.append(f"stderr differs:\nREF {ref_err[:800]!r}\nPLA {plas_err[:800]!r}")
    if ref["rc"] != plas["rc"]:
        failures.append(f"exit differs: ref={ref['rc']} plasma={plas['rc']}")
    if ref["requests"] != plas["requests"]:
        failures.append(f"requests differ:\nREF {json.dumps(ref['requests'])[:2000]}\nPLA {json.dumps(plas['requests'])[:2000]}")
    if ref["files"] != plas["files"]:
        def brief(files):
            return {k: (v[0], v[1][:80] if v[0] == "file" else v[1] if len(v) > 1 else None) for k, v in files.items()}
        failures.append(f"files differ:\nREF {brief(ref['files'])}\nPLA {brief(plas['files'])}")
    if case.get("require_second"):
        second = case.get("second_server", "B")
        for label, res in (("ref", ref), ("plasma", plas)):
            hits = [e for e in res["requests"] if e["server"] == second]
            if not hits:
                failures.append(f"{label}: second origin was not reached")
            if any(e["authorization"] for e in hits):
                failures.append(f"{label}: Authorization sent to second origin")
    if case.get("require_dropped"):
        for label, res in (("ref", ref), ("plasma", plas)):
            a_hits = [e for e in res["requests"] if e["server"] == "A"]
            if len(a_hits) < 2 or not a_hits[0]["authorization"] or a_hits[-1]["authorization"]:
                failures.append(f"{label}: A->B->A token was not dropped and kept dropped: {a_hits}")
    if case.get("require_no_second"):
        second = case.get("second_server", "B")
        for label, res in (("ref", ref), ("plasma", plas)):
            if any(e["server"] == second for e in res["requests"]):
                failures.append(f"{label}: second origin was unexpectedly reached")
    status = "PASS" if not failures else "FAIL"
    print(f"{status} {name} ({ref['seconds']:.2f}s/{plas['seconds']:.2f}s, {len(ref['requests'])} requests)")
    for f in failures:
        print("  " + f)
    return not failures


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plasma-binary", type=pathlib.Path, required=True)
    ap.add_argument("--reference", type=pathlib.Path, default=DEFAULT_REF)
    ap.add_argument("--node", default="node")
    ap.add_argument("--only", default="")
    ap.add_argument("--big-download", action="store_true")
    a = ap.parse_args()
    tls_dir = pathlib.Path(tempfile.mkdtemp(prefix="clifiles-tls-"))
    cert = tls_dir / "cert.pem"
    key = tls_dir / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", str(key), "-out", str(cert), "-days", "2",
                    "-subj", "/CN=127.0.0.1",
                    "-addext", "subjectAltName=IP:127.0.0.1",
                    "-addext", "basicConstraints=critical,CA:TRUE"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    real_plasma = str(a.plasma_binary.resolve())
    bwrap = shutil.which("bwrap")
    if bwrap:
        wrapper = tls_dir / "plasma-wrap"
        wrapper.write_text("#!/bin/sh\nexec " + bwrap + " --bind / / --ro-bind '" +
                           str(cert) + "' /etc/ssl/certs/ca-certificates.crt -- '" +
                           real_plasma + "' \"$@\"\n")
        wrapper.chmod(0o755)
        plasma = [str(wrapper)]
    else:
        plasma = [real_plasma]
    TLS_ENV.update({"NODE_EXTRA_CA_CERTS": str(cert), "SSL_CERT_FILE": str(cert),
                    "CURL_CA_BUNDLE": str(cert)})
    reference = [a.node, str(a.reference.resolve())]

    rec = Recorder()
    server_a = Server(rec, "A")
    server_b = Server(rec, "B")
    server_tls = Server(rec, "TLS", tls_cert=cert, tls_key=key)
    server_a.peer = server_b
    server_b.peer = server_a
    server_tls.peer = server_b
    server_a.tls_peer = server_tls

    big = b"b" * (FOUR_MIB + 1)
    cases = []

    # Download filename/path/sizing cases.
    for att, desc in (
        ("ok", "download default filename"),
        ("ok-j", "download --json result"),
        ("path", "download filename with path parts"),
        ("dots", "download dotfile filename"),
        ("invis", "download invisible filename"),
        ("invisrev", "download bidi filename"),
        ("badpct", "download bad percent filename"),
        ("empty", "download empty filename"),
        ("traversal", "download traversal filename"),
        ("missing", "download 404"),
    ):
        if att == "ok-j":
            cases.append((desc, {}, lambda cwd: ["download", "ok", "--json"]))
        else:
            cases.append((desc, {}, (lambda cwd, att=att: ["download", att])))
    cases.append(("download existing default refuses", {"existing": True}, lambda cwd: ["download", "ok"]))
    cases.append(("download symlink target name refuses", {"symlink": True}, lambda cwd: ["download", "ok"]))
    cases.append(("download explicit path overwrites", {"existing": True}, lambda cwd: ["download", "ok", "run.log"]))
    cases.append(("download dash to stdout", {}, lambda cwd: ["download", "ok", "-"], True))
    # Download redirect cases.
    cases.append(("redirect same-origin keeps token", {}, lambda cwd: ["download", "redirect-same"]))
    cases.append(("redirect cross-origin drops token", {"require_second": True}, lambda cwd: ["download", "redirect-cross"]))
    cases.append(("redirect A->B->A keeps token dropped", {"require_second": True, "require_dropped": True}, lambda cwd: ["download", "redirect-aba"]))
    cases.append(("redirect relative Location", {}, lambda cwd: ["download", "redirect-rel"]))
    cases.append(("redirect 21 hops too_many_redirects", {}, lambda cwd: ["download", "hop0"]))
    cases.append(("redirect uppercase HTTPS drops token",
                  {"require_second": True, "second_server": "TLS"},
                  lambda cwd: ["download", "redirect-upper-https"]))
    cases.append(("redirect ftp scheme is not followed",
                  {"require_no_second": True},
                  lambda cwd: ["download", "redirect-ftp"]))
    cases.append(("redirect uppercase FTP scheme is not followed",
                  {"require_no_second": True},
                  lambda cwd: ["download", "redirect-ftp-upper"]))
    cases.append(("redirect https to http downgrade drops token",
                  {"require_second": True, "second_server": "B", "origin": server_tls.origin},
                  lambda cwd: ["download", "redirect-downgrade"]))
    # Small upload path cases (<= 4 MiB uses POST /attachments).
    small_cases = [
        ("small upload zero bytes refused", {"files": {"zero.bin": b""}}, lambda cwd: ["post", "dev", "zero", "--attach", "zero.bin"]),
        ("small upload one byte", {"files": {"one.bin": b"x"}}, lambda cwd: ["post", "dev", "one", "--attach", "one.bin"]),
        ("small upload exactly 4 MiB", {"files": {"four.bin": b"f" * FOUR_MIB}}, lambda cwd: ["post", "dev", "four", "--attach", "four.bin"]),
        ("small upload 4 MiB plus one direct", {"files": {"over.bin": big}}, lambda cwd: ["post", "dev", "over", "--attach", "over.bin"]),
        ("small upload unicode space percent name", {"files": {"dir/Sp ace % ü.bin": b"ok"}},
         lambda cwd: ["post", "dev", "name", "--attach", "dir/Sp ace % ü.bin"]),
        ("small upload 4xx refusal", {"files": {"x.bin": b"x"}, "server": {"small_status": 400, "small_error": ("invalid_request", "small upload refused")}},
         lambda cwd: ["post", "dev", "bad4", "--attach", "x.bin"]),
        ("small upload 5xx failure", {"files": {"x.bin": b"x"}, "server": {"small_status": 500, "small_error": ("internal_error", "small upload failed")}},
         lambda cwd: ["post", "dev", "bad5", "--attach", "x.bin"]),
        ("mixed small and large attachments", {"files": {"small.txt": b"small", "large.bin": big}},
         lambda cwd: ["post", "dev", "mixed", "--attach", "small.txt", "--attach", "large.bin"]),
        ("direct upload 404 not_found becomes 4 MB too_large", {"files": {"over.bin": big}, "server": {"uploads_404": True}},
         lambda cwd: ["post", "dev", "nodirect", "--attach", "over.bin"]),
        ("redirected small POST is not followed", {"files": {"x.bin": b"x"}, "server": {"small_redirect": True}, "require_no_second": True},
         lambda cwd: ["post", "dev", "redirpost", "--attach", "x.bin"]),
        ("small upload 4xx refusal json", {"files": {"x.bin": b"x"}, "server": {"small_status": 400, "small_error": ("invalid_request", "small upload refused")}},
         lambda cwd: ["post", "dev", "bad4", "--attach", "x.bin", "--json"]),
        ("small upload 5xx failure json", {"files": {"x.bin": b"x"}, "server": {"small_status": 500, "small_error": ("internal_error", "small upload failed")}},
         lambda cwd: ["post", "dev", "bad5", "--attach", "x.bin", "--json"]),
        ("redirected small POST not followed json", {"files": {"x.bin": b"x"}, "server": {"small_redirect": True}, "require_no_second": True},
         lambda cwd: ["post", "dev", "redirpost", "--attach", "x.bin", "--json"]),
        ("direct upload 404 json", {"files": {"over.bin": big}, "server": {"uploads_404": True}},
         lambda cwd: ["post", "dev", "nodirect", "--attach", "over.bin", "--json"]),
    ]
    cases.extend(small_cases)
    # Direct upload cases (> 4 MiB).
    cases.append(("attach post direct upload human", {"files": {"probe.bin": big}},
                  lambda cwd: ["post", "dev", "attached", "--attach", "probe.bin"]))
    cases.append(("attach reply json upload path name", {"files": {"dir/sub/Report.PNG": big}},
                  lambda cwd: ["reply", "42", "attached reply", "--attach", "dir/sub/Report.PNG", "--json"]))
    ten = {"files": {"one.bin": big}}
    ten["files"].update({f"f{i}.bin": ("link", "one.bin") for i in range(10)})
    cases.append(("attach ten files", ten,
                  lambda cwd: ["post", "dev", "ten", *sum([["--attach", f"f{i}.bin"] for i in range(10)], [])]))
    eleven = {"files": {"one.bin": b"small"}}
    eleven["files"].update({f"f{i}.bin": b"small" for i in range(10)})
    cases.append(("attach eleven files refused", eleven,
                  lambda cwd: ["post", "dev", "eleven", *sum([["--attach", f"f{i}.bin"] for i in range(11)], [])]))
    cases.append(("attach over 100 MB refused before request", {"files": {"huge.bin": ("sparse", 100 * 1024 * 1024 + 1)}},
                  lambda cwd: ["post", "dev", "huge", "--attach", "huge.bin"]))
    cases.append(("attach failed PUT", {"files": {"probe.bin": big}, "server": {"put_fail": True}},
                  lambda cwd: ["post", "dev", "bad put", "--attach", "probe.bin"]))
    cases.append(("attach failed finish", {"files": {"probe.bin": big}, "server": {"finish_fail": True}},
                  lambda cwd: ["post", "dev", "bad finish", "--attach", "probe.bin"]))
    cases.append(("attach one missing of several uploads nothing",
                  {"files": {"a.bin": big, "c.bin": big}},
                  lambda cwd: ["post", "dev", "missing", "--attach", "a.bin", "--attach", "missing.bin", "--attach", "c.bin"]))

    selected = [c for c in cases if not a.only or a.only in c[0]]
    ok = True
    for entry in selected:
        name, case, args_for = entry[0], entry[1], entry[2]
        raw_stdout = entry[3] if len(entry) > 3 else False
        if not compare_case(name, reference, plasma, server_a, case, args_for, raw_stdout):
            ok = False

    # Negative control: the recorder must notice a leaked Authorization header.
    rec.reset()
    req = urllib.request.Request(server_a.origin + "/control", headers={"Authorization": "Bearer leaked"}, method="GET")
    try:
        urllib.request.urlopen(req, timeout=5).read()
    except Exception:
        pass
    leaked = [e for e in rec.log if e["headers"].get("authorization") == "Bearer leaked"]
    if leaked:
        print("PASS negative control: recorder detects a leaked Authorization header")
    else:
        print("FAIL negative control: recorder missed a leaked Authorization header")
        ok = False

    # Security: no Authorization to upload URL (same origin and another origin).
    for cross, desc in ((False, "same-origin"), (True, "cross-origin")):
        rec.reset(upload_origin=server_b.origin if cross else None)
        cwd = pathlib.Path(tempfile.mkdtemp(prefix="clifiles-sec-"))
        seed_files({"files": {"probe.bin": big}}, cwd)
        res = run_once(plasma, ["post", "dev", "auth", "--attach", "probe.bin"], cwd, server_a.origin)
        logs = list(rec.log)
        shutil.rmtree(cwd, ignore_errors=True)
        uploads = [e for e in logs if e["method"] == "PUT"]
        if res["rc"] != 0 or not uploads:
            print(f"FAIL auth upload test ({desc}): upload did not run {res['rc']} {res['stderr'][:200]!r}")
            ok = False
        elif any("authorization" in e["headers"] for e in uploads):
            print(f"FAIL Authorization was sent to {desc} upload URL: {[e['headers'] for e in uploads]}")
            ok = False
        else:
            print(f"PASS {desc} upload URL received the PUT without Authorization")

    if a.big_download:
        rec.reset()
        cwd = pathlib.Path(tempfile.mkdtemp(prefix="clifiles-big-"))
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(cwd),
            "BOARD_URL": server_a.origin,
            "BOARD_TOKEN": TOKEN,
            "LANG": "C.UTF-8",
            **TLS_ENV,
        }
        timefile = cwd / "time.txt"
        r = subprocess.run(["/usr/bin/time", "-f", "elapsed=%e maxrss_kb=%M", "-o", str(timefile),
                            *plasma, "download", "big", "big.bin", "--url", server_a.origin],
                           cwd=str(cwd), env=env, capture_output=True, timeout=300)
        got = (cwd / "big.bin").stat().st_size if (cwd / "big.bin").is_file() else -1
        print(f"BIG download bytes={got} rc={r.returncode} {timefile.read_text().strip() if timefile.exists() else ''}")
        if got != BIG_BYTES or r.returncode != 0:
            ok = False
        shutil.rmtree(cwd, ignore_errors=True)

    server_a.close()
    server_b.close()
    server_tls.close()
    shutil.rmtree(tls_dir, ignore_errors=True)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
