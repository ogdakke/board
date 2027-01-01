#!/usr/bin/env python3
"""Differential check of Plasma CLI download and --attach against pinned Board CLI.

A local fake HTTP server speaks Board's HTTP contract (download, direct upload,
message post). Both clients run identical cases in fresh directories; the script
compares requests, created files, stdout, stderr and exit code. It also checks
that Authorization is never sent to the upload URL or across a cross-origin
redirect. Use a temporary CLI-only build with only bconnect's own refusal removed
for Plasma; never touch server authentication.
"""
import argparse
import hashlib
import http.server
import json
import os
import pathlib
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_REF = REPO / "tests/parity/node_modules/@vercel/board/dist/cli.mjs"
TOKEN = "pbt_localtesttoken" + "x" * 30
BIG_BYTES = 100 * 1024 * 1024


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def normalize_text(data):
    text = data.decode("utf-8", "replace")
    text = re.sub(r"\bvb\b", "plasma", text)
    return text


class Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.log = []
        self.put_fail = False
        self.finish_fail = False
        self.upload_origin = None
        self.uploads = {}
        self.upload_seq = 0
        self.att_seq = 0

    def reset(self, put_fail=False, finish_fail=False, upload_origin=None):
        with self.lock:
            self.log = []
            self.put_fail = put_fail
            self.finish_fail = finish_fail
            self.upload_origin = upload_origin
            self.uploads = {}
            self.upload_seq = 0
            self.att_seq = 0

    def record(self, method, path, headers, body):
        entry = {
            "method": method,
            "path": path,
            "body_len": len(body),
            "body_sha256": hashlib.sha256(body).hexdigest() if body else "",
            "headers": headers,
        }
        try:
            if body:
                entry["json"] = json.loads(body.decode("utf-8"))
        except Exception:
            pass
        with self.lock:
            self.log.append(entry)


class Server:
    def __init__(self, rec, origin_holder=None):
        self.rec = rec
        self.origin_holder = origin_holder
        rec_self = self
        state = rec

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

            def do_GET(self):
                parsed = urllib.parse.urlsplit(self.path)
                path = parsed.path
                headers = self._headers()
                state.record("GET", path, headers, b"")
                if path == "/steal":
                    self._send(200, b"stolen", "text/plain")
                    return
                if not path.startswith("/attachments/"):
                    self._json(404, {"error": {"code": "not_found", "message": "not found"}})
                    return
                att = path[len("/attachments/"):]
                if att == "missing":
                    self._json(404, {"error": {"code": "attachment_not_found", "message": "not found"}})
                    return
                if att == "redirect":
                    target_port = state.upload_origin or self.server.server_address[1]
                    self._send(302, b"", "text/plain", {"Location": f"http://127.0.0.1:{target_port}/steal"})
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
                body = self._read_body()
                parsed = urllib.parse.urlsplit(self.path)
                path = parsed.path
                headers = self._headers()
                state.record("POST", path, headers, body)
                if path == "/attachments":
                    # Board's one-request small upload. Not used by these tests
                    # (attachments are over 4 MiB to exercise direct upload for both).
                    name = urllib.parse.unquote(headers.get("x-board-filename", "file"))
                    media = headers.get("content-type", "application/octet-stream")
                    state.att_seq += 1
                    self._json(201, {"attachment": {"id": f"att{state.att_seq:019d}", "name": name, "type": media, "size": len(body)}})
                    return
                if path == "/attachments/uploads":
                    try:
                        req = json.loads(body.decode())
                    except Exception:
                        self._json(400, {"error": {"code": "invalid_request", "message": "bad json"}})
                        return
                    state.upload_seq += 1
                    uid = f"up{state.upload_seq}"
                    state.uploads[uid] = req
                    port = self.server.server_address[1]
                    origin = state.upload_origin or f"http://127.0.0.1:{port}"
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
                body = self._read_body()
                parsed = urllib.parse.urlsplit(self.path)
                path = parsed.path
                headers = self._headers()
                state.record("PUT", path, headers, body)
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
        self.origin = f"http://127.0.0.1:{self.port}"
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


def compare_case(name, reference, plasma, server, case, args_for, normalize_stdout=False):
    rows = []
    for side, cmd in (("ref", reference), ("plasma", plasma)):
        cwd = pathlib.Path(tempfile.mkdtemp(prefix=f"clifiles-{side}-"))
        seed_files(case, cwd)
        mode = case.get("server", {})
        server.rec.reset(**mode)
        res = run_once(cmd, args_for(cwd), cwd, server.origin)
        res["requests"] = normalize_requests(server.rec.log)
        res["files"] = file_state(cwd)
        rows.append((side, cwd, res))
    ref, plas = rows[0][2], rows[1][2]
    for _, cwd, _ in rows:
        shutil.rmtree(cwd, ignore_errors=True)
    failures = []

    def text(data):
        return data.decode("utf-8", "replace") if isinstance(data, (bytes, bytearray)) else data

    if normalize_stdout:
        ref_out = text(ref["stdout"]).replace("\r\n", "\n")
        plas_out = text(plas["stdout"]).replace("\r\n", "\n")
        ref_out = re.sub(r"\bvb\b", "plasma", ref_out)
        if ref_out != plas_out:
            failures.append(f"stdout differs: ref={ref_out[:120]!r} plasma={plas_out[:120]!r}")
    else:
        # Board CLI's own name is vb in the pinned standalone build.
        ref_out = text(ref["stdout"])
        plas_out = text(plas["stdout"])
        ref_out = re.sub(r"\bvb\b", "plasma", ref_out)
        if ref_out != plas_out:
            failures.append(f"stdout differs:\nREF {ref_out[:400]!r}\nPLA {plas_out[:400]!r}")
    ref_err = re.sub(r"\bvb\b", "plasma", text(ref["stderr"]))
    plas_err = text(plas["stderr"])
    if ref_err != plas_err:
        failures.append(f"stderr differs:\nREF {ref_err[:600]!r}\nPLA {plas_err[:600]!r}")
    if ref["rc"] != plas["rc"]:
        failures.append(f"exit differs: ref={ref['rc']} plasma={plas['rc']}")
    if ref["requests"] != plas["requests"]:
        failures.append(f"requests differ:\nREF {json.dumps(ref['requests'])[:1200]}\nPLA {json.dumps(plas['requests'])[:1200]}")
    if ref["files"] != plas["files"]:
        failures.append(f"files differ:\nREF { {k: (v[0], (v[1][:80] if v[0]=='file' else v[1] if len(v)>1 else None)) for k,v in ref['files'].items()} }\nPLA { {k: (v[0], (v[1][:80] if v[0]=='file' else v[1] if len(v)>1 else None)) for k,v in plas['files'].items()} }")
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
    plasma = [str(a.plasma_binary.resolve())]
    reference = [a.node, str(a.reference.resolve())]

    rec = Recorder()
    steal = Recorder()
    steal_server = Server(steal)
    server = Server(rec, origin_holder=steal_server.port)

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
            args = lambda cwd: ["download", "ok", "--json"]
            cases.append((desc, {"existing": False}, args, True))
        else:
            cases.append((desc, {}, (lambda cwd, att=att: ["download", att]), False))
    # Download file conflict and paths.
    cases.append(("download existing default refuses", {"existing": True}, lambda cwd: ["download", "ok"], False))
    cases.append(("download symlink target name refuses", {"symlink": True}, lambda cwd: ["download", "ok"], False))
    cases.append(("download explicit path overwrites", {"existing": True}, lambda cwd: ["download", "ok", "run.log"], False))
    cases.append(("download dash to stdout", {}, lambda cwd: ["download", "ok", "-"], True))
    # Attachment cases. Files are over 4 MiB so Board's client uses the same
    # direct-upload contract path as Plasma (small files use /attachments).
    big = b"b" * (4 * 1024 * 1024 + 1)
    cases.append(("attach post direct upload human", {"files": {"probe.bin": big}},
                  lambda cwd: ["post", "dev", "attached", "--attach", "probe.bin"], False))
    cases.append(("attach reply json upload path name", {"files": {"dir/sub/Report.PNG": big}},
                  lambda cwd: ["reply", "42", "attached reply", "--attach", "dir/sub/Report.PNG", "--json"], True))
    ten = {"files": {"one.bin": big}}
    ten["files"].update({f"f{i}.bin": ("link", "one.bin") for i in range(1, 10)})
    ten["files"]["f0.bin"] = ("link", "one.bin")
    cases.append(("attach ten files", ten,
                  lambda cwd: ["post", "dev", "ten", *sum([["--attach", f"f{i}.bin"] for i in range(10)], [])], False))
    eleven = {"files": {"one.bin": b"small"}}
    eleven["files"].update({f"f{i}.bin": b"small" for i in range(1, 11)})
    eleven["files"]["f0.bin"] = b"small"
    cases.append(("attach eleven files refused", eleven,
                  lambda cwd: ["post", "dev", "eleven", *sum([["--attach", f"f{i}.bin"] for i in range(11)], [])], False))
    cases.append(("attach over 100 MB refused before request", {"files": {"huge.bin": ("sparse", 100 * 1024 * 1024 + 1)}},
                  lambda cwd: ["post", "dev", "huge", "--attach", "huge.bin"], False))
    cases.append(("attach failed PUT", {"files": {"probe.bin": big}, "server": {"put_fail": True}},
                  lambda cwd: ["post", "dev", "bad put", "--attach", "probe.bin"], False))
    cases.append(("attach failed finish", {"files": {"probe.bin": big}, "server": {"finish_fail": True}},
                  lambda cwd: ["post", "dev", "bad finish", "--attach", "probe.bin"], False))
    cases.append(("attach one missing of several uploads nothing",
                  {"files": {"a.bin": big, "c.bin": big}},
                  lambda cwd: ["post", "dev", "missing", "--attach", "a.bin", "--attach", "missing.bin", "--attach", "c.bin"], False))

    selected = [c for c in cases if not a.only or a.only in c[0]]
    ok = True
    for name, case, args_for, norm in selected:
        # For the failed-finish case, Board's failure uses the board error body.
        if not compare_case(name, reference, plasma, server, case, args_for, norm):
            ok = False

    # Security: no Authorization to upload URL (same origin and another origin).
    for cross, desc in ((False, "same-origin"), (True, "cross-origin")):
        rec.reset(upload_origin=steal_server.origin if cross else None)
        steal.reset()
        cwd = pathlib.Path(tempfile.mkdtemp(prefix="clifiles-sec-"))
        seed_files({"files": {"probe.bin": big}}, cwd)
        res = run_once(plasma, ["post", "dev", "auth", "--attach", "probe.bin"], cwd, server.origin)
        logs = steal.log if cross else rec.log
        upload_requests = [e for e in logs if e["method"] == "PUT"]
        all_logs = list(rec.log) + list(steal.log)
        shutil.rmtree(cwd, ignore_errors=True)
        if res["rc"] != 0 or not upload_requests:
            print(f"FAIL auth upload test ({desc}): upload did not run", res["rc"], res["stderr"][:300])
            ok = False
        elif any("authorization" in e["headers"] for e in all_logs if e["method"] == "PUT"):
            print(f"FAIL Authorization was sent to {desc} upload URL")
            ok = False
        else:
            print(f"PASS {desc} upload URL received the PUT without Authorization")

    # Security: redirect to another origin must not carry Authorization there.
    rec.reset(upload_origin=steal_server.origin)
    steal.reset()
    cwd = pathlib.Path(tempfile.mkdtemp(prefix="clifiles-redir-"))
    res = run_once(plasma, ["download", "redirect"], cwd, server.origin)
    if steal.log:
        if any("authorization" in e["headers"] for e in steal.log):
            print("FAIL Authorization sent after cross-origin redirect", steal.log)
            ok = False
        else:
            print("PASS cross-origin redirect reached another origin without Authorization")
    else:
        print(f"PASS cross-origin redirect not followed (exit {res['rc']})")
    shutil.rmtree(cwd, ignore_errors=True)

    if a.big_download:
        cwd = pathlib.Path(tempfile.mkdtemp(prefix="clifiles-big-"))
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(cwd),
            "BOARD_URL": server.origin,
            "BOARD_TOKEN": TOKEN,
            "LANG": "C.UTF-8",
        }
        timefile = cwd / "time.txt"
        r = subprocess.run(["/usr/bin/time", "-f", "elapsed=%e maxrss_kb=%M", "-o", str(timefile),
                            *plasma, "download", "big", "big.bin", "--url", server.origin],
                           cwd=str(cwd), env=env, capture_output=True, timeout=300)
        got = (cwd / "big.bin").stat().st_size if (cwd / "big.bin").is_file() else -1
        print(f"BIG download bytes={got} rc={r.returncode} {timefile.read_text().strip() if timefile.exists() else ''}")
        if got != BIG_BYTES or r.returncode != 0:
            ok = False
        shutil.rmtree(cwd, ignore_errors=True)

    server.close()
    steal_server.close()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
