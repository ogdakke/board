#!/usr/bin/env python3
"""Differential check of Plasma CLI tail/wait against pinned @vercel/board local server and CLI.

Starts the pinned Board local server (which accepts bearer tokens by design), seeds
the same data, then runs identical tail/wait probes through the pinned Board CLI
and the Plasma CLI. Compares exit codes, stdout/stderr after CLI-name
normalization, and JSON lines by parsed value. A CLI-only temp bypass binary may
be used for Plasma; results are behaviour tests, not live-bearer parity.
"""
import argparse
import contextlib
import json
import os
import pathlib
import re
import secrets
import select
import selectors
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

repo = pathlib.Path(__file__).resolve().parents[2] if "__file__" in globals() and pathlib.Path(__file__).resolve().parents[2].joinpath("src").is_dir() else pathlib.Path("/")
DEFAULT_REF = pathlib.Path("/home/dw/.t3/worktrees/plasma-swarm/t3-c5be12c0-03fb03e67dde3572/tests/parity/node_modules/@vercel/board/dist/cli.mjs")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def normalize_reference(text):
    text = re.sub(r"\bvb\b", "@CLI@", text)
    lines = []
    for line in text.splitlines(keepends=True):
        if re.match(r"^board \d", line):
            line = re.sub(r"^board ", "@CLI@ ", line)
        elif line.startswith("usage: board "):
            line = "usage: @CLI@ " + line[len("usage: board "):]
        elif line.startswith("    board "):
            line = "    @CLI@ " + line[len("    board "):]
        elif "help: board " in line:
            line = line.replace("help: board ", "help: @CLI@ ")
        elif ": board help" in line:
            line = line.replace(": board help", ": @CLI@ help")
        elif line.startswith("also: board "):
            line = line.replace("board ", "@CLI@ ")
        lines.append(line)
    return "".join(lines)


def normalize_plasma(text):
    return re.sub(r"\bplasma\b", "@CLI@", text)


def norm_ref(text):
    return normalize_reference(text)


def norm_plasma(text):
    return normalize_plasma(text)

class LineProc:
    """Child process with selectable line reads on stdout and stderr."""
    def __init__(self, argv, cwd, env):
        self.p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        self.buf = {self.p.stdout.fileno(): b"", self.p.stderr.fileno(): b""}
        self.eof = set()

    def line(self, timeout=10.0):
        stream = self.p.stdout
        fd = stream.fileno()
        deadline = time.monotonic() + timeout
        while b"\n" not in self.buf[fd]:
            if fd in self.eof:
                if self.buf[fd]:
                    out, self.buf[fd] = self.buf[fd], b""
                    return out.decode("utf-8", "replace").rstrip("\r\n")
                return None
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            ready, _, _ = select.select([fd], [], [], left)
            if not ready:
                return None
            chunk = os.read(fd, 65536)
            if not chunk:
                self.eof.add(fd)
            else:
                self.buf[fd] += chunk
        raw, self.buf[fd] = self.buf[fd].split(b"\n", 1)
        return raw.decode("utf-8", "replace").rstrip("\r")

    def drain(self):
        for fd, stream in ((self.p.stdout.fileno(), self.p.stdout), (self.p.stderr.fileno(), self.p.stderr)):
            if fd in self.eof:
                continue
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    self.eof.add(fd); break
                self.buf[fd] += chunk

    def finish(self, timeout=8.0):
        try:
            self.p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.p.kill(); self.p.wait(timeout=5)
            raise AssertionError("process did not exit before timeout")
        self.drain()
        out = self.buf[self.p.stdout.fileno()].decode("utf-8", "replace")
        err = self.buf[self.p.stderr.fileno()].decode("utf-8", "replace")
        return {"rc": self.p.returncode, "stdout": out, "stderr": err}

    def interrupt(self, timeout=8.0):
        self.p.send_signal(signal.SIGINT)
        return self.finish(timeout)


class Proxy:
    """Minimal loopback HTTP proxy that rewrites Host to the Board server, can drop or refuse connections, and counts requests."""
    def __init__(self, target_port, up=True):
        self.target_port = target_port
        self.up = up
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(64)
        self.port = self.sock.getsockname()[1]
        self.active = []
        self.lock = threading.Lock()
        self.conns = 0
        self.attempts = 0
        self.requests = 0
        self.lines = []
        self.times = []
        self.running = True
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while self.running:
            try:
                client, _ = self.sock.accept()
            except OSError:
                break
            with self.lock:
                self.attempts += 1
                is_up = self.up
            if not is_up:
                try: client.close()
                except Exception: pass
                continue
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    def _handle(self, client):
        upstream = None
        try:
            with self.lock:
                is_up = self.up
            if not is_up:
                return
            client.settimeout(10)
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 131072:
                chunk = client.recv(4096)
                if not chunk:
                    return
                data += chunk
            if b"\r\n\r\n" not in data:
                return
            head, rest = data.split(b"\r\n\r\n", 1)
            lines = head.split(b"\r\n")
            with self.lock:
                self.requests += 1
                self.times.append(time.monotonic())
                self.lines.append(lines[0].decode("latin1", "replace"))
            kept = [lines[0]]
            for line in lines[1:]:
                low = line.lower()
                if low.startswith(b"host:") or low.startswith(b"connection:"):
                    continue
                kept.append(line)
            kept.append(f"Host: 127.0.0.1:{self.target_port}".encode())
            kept.append(b"Connection: close")
            upstream = socket.create_connection(("127.0.0.1", self.target_port), timeout=10)
            with self.lock:
                self.active.extend([client, upstream])
                self.conns += 1
            upstream.sendall(b"\r\n".join(kept) + b"\r\n\r\n" + rest)
            upstream.settimeout(None)
            client.settimeout(None)
            while self.running:
                chunk = upstream.recv(65536)
                if not chunk:
                    break
                client.sendall(chunk)
        except Exception:
            pass
        finally:
            with self.lock:
                for x in (client, upstream):
                    if x is not None:
                        try: x.close()
                        except Exception: pass
                        if x in self.active:
                            self.active.remove(x)

    def drop_all(self):
        with self.lock:
            conns = list(self.active)
            self.active.clear()
        for x in conns:
            try: x.shutdown(socket.SHUT_RDWR)
            except Exception: pass
            try: x.close()
            except Exception: pass

    def close(self):
        self.running = False
        self.drop_all()
        try: self.sock.close()
        except Exception: pass


class Harness:
    def __init__(self, ref_cli, node, scratch):
        self.ref_cli = ref_cli.resolve()
        self.node = node
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="board-cli-diff-", dir=str(scratch)))
        self.home = self.root / "home"
        self.home.mkdir(mode=0o700)
        self.data = self.root / "board-data"
        self.server = None
        self.url = None
        self.token = None
        self.rows = []
        self.node_path = str(pathlib.Path(self.node).parent)

    def start_server(self):
        port = free_port()
        env = {"PATH": self.node_path + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
               "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config"),
               "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
        self.server = subprocess.Popen(
            [self.node, str(self.ref_cli), "serve", "--dir", str(self.data), "--port", str(port), "--no-inspect", "--no-open"],
            cwd=str(self.home), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 20
        lines = []
        sel = selectors.DefaultSelector(); sel.register(self.server.stdout, selectors.EVENT_READ)
        try:
            while time.monotonic() < deadline:
                if self.server.poll() is not None:
                    err = self.server.stderr.read()
                    raise AssertionError(f"board serve exited {self.server.returncode}: {''.join(lines)} {err}")
                if not sel.select(0.2):
                    continue
                line = self.server.stdout.readline()
                if not line:
                    continue
                lines.append(line)
                m = re.search(r"serving a local board at (http://\S+)", line)
                if m:
                    self.url = m.group(1); break
        finally:
            sel.close()
        assert self.url, "board serve did not print URL: " + "".join(lines)
        for _ in range(100):
            tok = self.find_token()
            if tok: self.token = tok; break
            time.sleep(0.05)
        assert self.token, "board serve token file missing"
        # Wait until the board answers whoami.
        r = self.run_raw("ref", "whoami", "--json", timeout=15)
        assert r.returncode == 0, (r.returncode, r.stdout, r.stderr)

    def find_token(self):
        for p in self.home.rglob("*.json"):
            try:
                x = json.loads(p.read_text())
            except Exception:
                continue
            if isinstance(x, dict) and x.get("url") == self.url and isinstance(x.get("token"), str):
                return x["token"]
        return None

    def stop_server(self):
        if self.server and self.server.poll() is None:
            self.server.send_signal(signal.SIGINT)
            try: self.server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.server.kill(); self.server.wait(timeout=5)

    def env(self):
        return {
            "PATH": self.node_path + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config"),
            "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
            "BOARD_URL": self.url, "BOARD_TOKEN": self.token,
            "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
        }

    def argv(self, side):
        return [self.node, str(self.ref_cli)] if side == "ref" else [self.plasma]

    def run_raw(self, side, *args, timeout=30, env=None, input_text=None):
        argv = self.argv(side) + list(args)
        return subprocess.run(argv, cwd=str(self.home), env=env or self.env(), input=input_text,
                              capture_output=True, text=True, timeout=timeout)

    def start_raw(self, side, *args, env=None):
        argv = self.argv(side) + list(args)
        return subprocess.Popen(argv, cwd=str(self.home), env=env or self.env(),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def norm(self, side, text):
        return norm_ref(text) if side == "ref" else norm_plasma(text)

    @staticmethod
    def parse_json_output(text):
        stripped = text.strip()
        if not stripped:
            return None
        try:
            return json.loads(stripped)
        except Exception:
            pass
        lines = [l for l in text.splitlines() if l.strip()]
        try:
            return [json.loads(l) for l in lines]
        except Exception:
            return None

    def same_text(self, ref_text, plasma_text, parse_json):
        rt = self.norm("ref", ref_text)
        pt = self.norm("plasma", plasma_text)
        if parse_json:
            rj = self.parse_json_output(rt)
            pj = self.parse_json_output(pt)
            if rj is not None and pj is not None:
                return rj == pj
        return rt == pt

    def compare(self, name, side_results, json_docs=False):
        ref = side_results["ref"]; pl = side_results["plasma"]
        ref_json = self.parse_json_output(self.norm("ref", ref["stdout"])) is not None
        pl_json = self.parse_json_output(self.norm("plasma", pl["stdout"])) is not None
        err_ref_json = self.parse_json_output(self.norm("ref", ref["stderr"])) is not None
        err_pl_json = self.parse_json_output(self.norm("plasma", pl["stderr"])) is not None
        same_stdout = self.same_text(ref["stdout"], pl["stdout"], json_docs or (ref_json and pl_json))
        same_err = self.same_text(ref["stderr"], pl["stderr"], err_ref_json and err_pl_json)
        same = ref["rc"] == pl["rc"] and same_stdout and same_err
        row = {"name": name, "same": same, "ref": ref, "plasma": pl}
        self.rows.append(row)
        if not same:
            print(f"DIFF {name}")
            print("  ref   :", json.dumps({"rc": ref["rc"], "stdout": self.norm("ref", ref["stdout"])[:1200], "stderr": self.norm("ref", ref["stderr"])[:1200]}))
            print("  plasma:", json.dumps({"rc": pl["rc"], "stdout": self.norm("plasma", pl["stdout"])[:1200], "stderr": self.norm("plasma", pl["stderr"])[:1200]}))
        else:
            print(f"PASS {name}")
        return row

    def probe(self, name, args, expect=0, json_docs=False, timeout=30):
        results = {}
        for side in ("ref", "plasma"):
            r = self.run_raw(side, *args, timeout=timeout)
            results[side] = {"rc": r.returncode, "stdout": r.stdout, "stderr": r.stderr}
            assert r.returncode == expect, f"{name} {side} rc={r.returncode} expect={expect} out={r.stdout[:200]!r} err={r.stderr[:400]!r}"
        return self.compare(name, results, json_docs=json_docs)

    def api_get(self, path):
        import urllib.request
        req = urllib.request.Request(self.url.rstrip("/") + path,
                                     headers={"Authorization": "Bearer " + self.token,
                                              "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())

    def ref_json(self, *args):
        r = self.run_raw("ref", *args, "--json")
        assert r.returncode == 0, (args, r.returncode, r.stdout, r.stderr)
        return json.loads(r.stdout)

    def ref_post(self, channel, text, *extra):
        doc = self.ref_json("post", channel, text, *extra)
        msg = doc.get("message", doc)
        return msg["id"]

    def ref_reply(self, parent, text, *extra):
        doc = self.ref_json("reply", str(parent), text, *extra)
        msg = doc.get("message", doc)
        return msg["id"]

    def seed(self):
        # channels are created on demand, but create explicitly where supported
        for ch in ("dev", "questions", "events", "other", "msg_updates"):
            r = self.run_raw("ref", "channels", "create", ch, "--json")
            # existing or created both are fine; tolerate local backend's answer shape
            if r.returncode not in (0, 1):
                raise AssertionError(("create channel", ch, r.returncode, r.stdout, r.stderr))
        self.dev1 = self.ref_post("dev", "hello one")
        self.dev2 = self.ref_post("dev", "hello two")
        self.other1 = self.ref_post("other", "other one")
        self.root = self.ref_post("questions", "wait root")
        self.root_reply = self.ref_reply(self.root, "first reply")
        # profile/via-shaped author, edit, reaction, label, delete events in events
        self.ev1 = self.ref_post("events", "event first", "--as", "bot")
        for argv in (("edit", str(self.ev1), "event edited", "--as", "bot", "--json"),
                     ("react", str(self.ev1), "eyes", "--as", "bot", "--json"),
                     ("react", str(self.ev1), "eyes", "--remove", "--as", "bot", "--json"),
                     ("label", str(self.ev1), "stage=one", "--as", "bot", "--json")):
            r = self.run_raw("ref", *argv)
            assert r.returncode == 0, ("seed", argv, r.returncode, r.stdout, r.stderr)
        self.ev2 = self.ref_post("events", "event gone")
        r = self.run_raw("ref", "delete", str(self.ev2), "--json")
        assert r.returncode == 0, ("delete", r.returncode, r.stdout, r.stderr)
        task = self.ref_json("tasks", "create", "events", "task one", "--idempotency-key", "task-one")
        self.task_id = task.get("task", task).get("id")
        claim = self.run_raw("ref", "tasks", "claim", str(self.task_id), "--json")
        assert claim.returncode == 0, ("task claim", claim.returncode, claim.stdout, claim.stderr)
        done = self.run_raw("ref", "tasks", "complete", str(self.task_id), "fixed it   \nmore detail", "--json")
        assert done.returncode == 0, ("task complete", done.returncode, done.stdout, done.stderr)

    def normalized_ref(self, res):
        return {"rc": res["rc"], "stdout": self.norm("ref", res["stdout"]), "stderr": self.norm("ref", res["stderr"])}

    def normalized_plasma(self, res):
        return {"rc": res["rc"], "stdout": self.norm("plasma", res["stdout"]), "stderr": self.norm("plasma", res["stderr"])}

    def tail_start(self, side, args, env=None):
        return LineProc(self.argv(side) + list(args), str(self.home), env or self.env())

    def tail_last_lines(self, side, args, idle=1.5):
        lp = self.tail_start(side, args)
        lines = []
        while True:
            line = lp.line(idle)
            if line is None:
                break
            lines.append(line)
        res = lp.interrupt()
        res["stdout"] = "\n".join(lines + ([res["stdout"]].copy() if res["stdout"] else []))
        return res

    def canonical(self, text):
        return self.norm("ref", text) if text else text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plasma-binary", required=True, type=pathlib.Path)
    ap.add_argument("--reference-cli", type=pathlib.Path, default=DEFAULT_REF)
    ap.add_argument("--node", default="/home/dw/.nvm/versions/node/v26.14.0/bin/node")
    ap.add_argument("--scratch", required=True, type=pathlib.Path)
    ap.add_argument("--report", type=pathlib.Path)
    a = ap.parse_args()
    os.umask(0o077)
    a.scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    h = Harness(a.reference_cli, a.node, a.scratch)
    h.plasma = str(a.plasma_binary.resolve())
    try:
        h.start_server()
        h.seed()

        # wait timeout human and JSON
        h.probe("wait-timeout-human", ["wait", "--re", str(h.root), "--timeout", "300ms"], expect=1)
        h.probe("wait-timeout-json", ["wait", "--re", str(h.root), "--timeout", "300ms", "--json"], expect=1, json_docs=False)

        # existing reply comes back at once, human rerun line and JSON
        h.probe("wait-existing-thread-human", ["wait", str(h.root), "--timeout", "2"], expect=0)
        h.probe("wait-existing-thread-json", ["wait", str(h.root), "--timeout", "2", "--json"], expect=0, json_docs=False)
        h.probe("wait-after-reply-timeout", ["wait", str(h.root), "--after", str(h.root_reply), "--timeout", "300ms"], expect=1)

        # channel that looks like id still channel
        h.probe("wait-channel-name-like-id", ["wait", "msg_updates", "--timeout", "300ms"], expect=1)

        # tail --last with human formatting, JSON lines, --all
        for name, args in (("tail-last-human", ["tail", "events", "--last", "10"]),
                           ("tail-last-json", ["tail", "events", "--last", "10", "--json"]),
                           ("tail-last-all-human", ["tail", "events", "--last", "10", "--all"])):
            res = {side: h.tail_last_lines(side, args, idle=1.5) for side in ("ref", "plasma")}
            h.compare(name, res, json_docs=("--json" in args))
            assert res["ref"]["rc"] == 130 and res["plasma"]["rc"] == 130, (name, res)

        # explicit noteLine case: task.completed first line keeps its trailing spaces
        res = {side: h.tail_last_lines(side, ["tail", "events", "--last", "20"], idle=1.5) for side in ("ref", "plasma")}
        h.compare("tail-last-note-line-human", res)
        assert "fixed it   " in res["plasma"]["stdout"], res["plasma"]["stdout"]
        assert res["ref"]["rc"] == 130 and res["plasma"]["rc"] == 130, ("tail-last-note-line-human", res)

        # wait duration edge cases: 1.5h and huge overflow return the existing thread reply; .5s is invalid; 0/0s time out immediately
        h.probe("wait-duration-fraction-hour", ["wait", str(h.root), "--timeout", "1.5h"], expect=0)
        h.probe("wait-duration-overflow", ["wait", str(h.root), "--timeout", "99999999999999999d"], expect=0)
        h.probe("wait-duration-bare-overflow", ["wait", str(h.root), "--timeout", "99999999999999999"], expect=0)
        h.probe("wait-duration-leading-dot", ["wait", str(h.root), "--timeout", ".5s"], expect=2)
        h.probe("wait-duration-zero-bare", ["wait", "--re", str(h.root), "--after", str(h.root_reply), "--timeout", "0"], expect=1)
        h.probe("wait-duration-zero-seconds", ["wait", "--re", str(h.root), "--after", str(h.root_reply), "--timeout", "0s"], expect=1)

        # tail live follow: start both, read initial, post once, read live, Ctrl-C
        live_procs = {}
        initial = {}
        for side in ("ref", "plasma"):
            lp = h.tail_start(side, ["tail", "dev", "--last", "1"])
            live_procs[side] = lp
            line = lp.line(10)
            assert line is not None, ("tail initial line missing", side)
            initial[side] = [line]
        live_id = h.ref_post("dev", "live tail line")
        after_lines = {}
        for side in ("ref", "plasma"):
            line = live_procs[side].line(10)
            assert line is not None, ("tail live line missing", side)
            after_lines[side] = line
        res = {}
        for side in ("ref", "plasma"):
            r = live_procs[side].interrupt()
            rest = [x for x in r["stdout"].splitlines() if x]
            r["stdout"] = "\n".join(initial[side] + [after_lines[side]] + rest)
            res[side] = r
        h.compare("tail-live-follow", res)
        assert res["ref"]["rc"] == 130 and res["plasma"]["rc"] == 130, ("tail-live-follow", res)

        # wait receives a live thread reply in human and JSON, both running at once
        for label, extra, parse_json in (("wait-live-human", [], False), ("wait-live-json", ["--json"], True)):
            procs = {side: h.start_raw(side, "wait", str(h.root), "--timeout", "5", *extra) for side in ("ref", "plasma")}
            time.sleep(0.5)
            live_reply = h.ref_reply(h.root, "live reply " + label)
            out = {}
            for side, p in procs.items():
                o, e = p.communicate(timeout=12)
                out[side] = {"rc": p.returncode, "stdout": o, "stderr": e}
                assert p.returncode == 0, (label, side, out[side])
            h.compare(label, out, json_docs=parse_json)

        # Ctrl-C wait exits 130 with no output
        procs = {side: h.start_raw(side, "wait", "--re", str(h.root), "--timeout", "10") for side in ("ref", "plasma")}
        time.sleep(0.5)
        out = {}
        for side, p in procs.items():
            p.send_signal(signal.SIGINT)
            o, e = p.communicate(timeout=8)
            out[side] = {"rc": p.returncode, "stdout": o, "stderr": e}
        h.compare("wait-sigint", out)
        assert out["ref"]["rc"] == 130 and out["plasma"]["rc"] == 130, ("wait-sigint", out)

        # tail reconnect through a loopback proxy that drops live connections:
        # both CLIs must reconnect and print the next event.
        from urllib.parse import urlsplit as _urlsplit
        sp = _urlsplit(h.url)
        proxy = Proxy(sp.port)
        try:
            penv = h.env()
            penv["BOARD_URL"] = f"http://127.0.0.1:{proxy.port}{sp.path}"
            live_procs = {}
            initial = {}
            for side in ("ref", "plasma"):
                lp = h.tail_start(side, ["tail", "dev", "--last", "1"], env=penv)
                live_procs[side] = lp
                line = lp.line(12)
                assert line is not None, ("reconnect tail initial missing", side)
                initial[side] = [line]
            time.sleep(0.3)
            before = proxy.conns
            proxy.drop_all()
            time.sleep(0.4)
            h.ref_post("dev", "after reconnect")
            res = {}
            for side in ("ref", "plasma"):
                line = live_procs[side].line(20)
                assert line is not None, ("reconnect tail did not receive live event", side)
                r = live_procs[side].interrupt()
                rest = [x for x in r["stdout"].splitlines() if x]
                r["stdout"] = "\n".join(initial[side] + [line] + rest)
                res[side] = r
            h.compare("tail-reconnect", res)
            assert proxy.conns >= before + 2, ("clients did not reconnect through proxy", before, proxy.conns)
            assert res["ref"]["rc"] == 130 and res["plasma"]["rc"] == 130, ("tail-reconnect", res)
        finally:
            proxy.close()

        # SIGSTOP/SIGCONT and SIGWINCH are spurious wakes: idle tail/wait continue,
        # print the next event, and SIGINT still exits 130.
        procs = {}
        initial = {}
        for side in ("ref", "plasma"):
            lp = h.tail_start(side, ["tail", "dev", "--last", "1"])
            line = lp.line(10)
            assert line is not None, ("tail signal-idle initial missing", side)
            initial[side] = [line]
            procs[side] = lp
        time.sleep(0.3)
        for side, lp in procs.items():
            lp.p.send_signal(signal.SIGSTOP)
        time.sleep(0.2)
        for side, lp in procs.items():
            lp.p.send_signal(signal.SIGCONT)
            lp.p.send_signal(signal.SIGWINCH)
        time.sleep(0.3)
        h.ref_post("dev", "after sigcont winch tail")
        res = {}
        for side, lp in procs.items():
            line = lp.line(10)
            assert line is not None, ("tail signal-idle next event missing", side)
            r = lp.interrupt()
            rest = [x for x in r["stdout"].splitlines() if x]
            r["stdout"] = "\n".join(initial[side] + [line] + rest)
            res[side] = r
        h.compare("tail-signals-idle", res)
        assert res["ref"]["rc"] == 130 and res["plasma"]["rc"] == 130, ("tail-signals-idle", res)

        procs = {side: h.start_raw(side, "wait", "dev", "--timeout", "10") for side in ("ref", "plasma")}
        time.sleep(0.5)
        for side, p in procs.items():
            p.send_signal(signal.SIGSTOP)
        time.sleep(0.2)
        for side, p in procs.items():
            p.send_signal(signal.SIGCONT)
            p.send_signal(signal.SIGWINCH)
        time.sleep(0.3)
        h.ref_post("dev", "after sigcont winch wait")
        out = {}
        for side, p in procs.items():
            o, e = p.communicate(timeout=12)
            out[side] = {"rc": p.returncode, "stdout": o, "stderr": e}
            assert p.returncode == 0, ("wait-signals-idle", side, out[side])
        h.compare("wait-signals-idle", out)

        procs = {side: h.start_raw(side, "wait", "dev", "--timeout", "10") for side in ("ref", "plasma")}
        time.sleep(0.5)
        for side, p in procs.items():
            p.send_signal(signal.SIGSTOP)
        time.sleep(0.2)
        for side, p in procs.items():
            p.send_signal(signal.SIGCONT)
            p.send_signal(signal.SIGWINCH)
        time.sleep(0.3)
        out = {}
        for side, p in procs.items():
            p.send_signal(signal.SIGINT)
            o, e = p.communicate(timeout=8)
            out[side] = {"rc": p.returncode, "stdout": o, "stderr": e}
        h.compare("wait-signals-sigint", out)
        assert out["ref"]["rc"] == 130 and out["plasma"]["rc"] == 130, ("wait-signals-sigint", out)

        # tail first-request retry: server unavailable at start, then up.
        sp = _urlsplit(h.url)
        def penv_for(proxy):
            env = h.env()
            env["BOARD_URL"] = f"http://127.0.0.1:{proxy.port}{sp.path}"
            return env

        # no flag
        proxy = Proxy(sp.port, up=False)
        try:
            env = penv_for(proxy)
            procs = {side: h.tail_start(side, ["tail", "dev"], env=env) for side in ("ref", "plasma")}
            time.sleep(1.5)
            assert proxy.attempts >= 4, ("tail no-flag did not retry while down", proxy.attempts)
            proxy.up = True
            deadline = time.monotonic() + 10
            while proxy.requests < 2 and time.monotonic() < deadline:
                time.sleep(0.05)
            assert proxy.requests >= 2, ("tail no-flag did not recover", proxy.requests, proxy.attempts)
            h.ref_post("dev", "after server up no flag")
            res = {}
            for side, lp in procs.items():
                line = lp.line(15)
                assert line is not None, ("tail no-flag line missing", side)
                r = lp.interrupt()
                r["stdout"] = line
                res[side] = r
            h.compare("tail-retry-initial-no-flag", res)
            assert res["ref"]["rc"] == 130 and res["plasma"]["rc"] == 130, ("tail-retry-initial-no-flag", res)
        finally:
            proxy.close()

        # --last
        proxy = Proxy(sp.port, up=False)
        try:
            env = penv_for(proxy)
            procs = {side: h.tail_start(side, ["tail", "dev", "--last", "1"], env=env) for side in ("ref", "plasma")}
            time.sleep(1.5)
            assert proxy.attempts >= 4, ("tail --last did not retry while down", proxy.attempts)
            proxy.up = True
            res = {}
            for side, lp in procs.items():
                line = lp.line(15)
                assert line is not None, ("tail --last line missing", side)
                r = lp.interrupt()
                r["stdout"] = line
                res[side] = r
            h.compare("tail-retry-initial-last", res)
            assert res["ref"]["rc"] == 130 and res["plasma"]["rc"] == 130, ("tail-retry-initial-last", res)
        finally:
            proxy.close()

        # --after (cursor from the Board API, so initial page has several events to print)
        evs = h.api_get("/events?channel=dev&last=5&all=true").get("events", [])
        assert len(evs) >= 3, ("not enough dev events for --after", len(evs))
        after_cursor = evs[0]["cursor"]
        proxy = Proxy(sp.port, up=False)
        try:
            env = penv_for(proxy)
            procs = {side: h.tail_start(side, ["tail", "dev", "--after", str(after_cursor)], env=env) for side in ("ref", "plasma")}
            time.sleep(1.5)
            assert proxy.attempts >= 4, ("tail --after did not retry while down", proxy.attempts)
            proxy.up = True
            res = {}
            for side, lp in procs.items():
                lines = []
                while True:
                    line = lp.line(15 if not lines else 1.5)
                    if line is None:
                        break
                    lines.append(line)
                assert lines, ("tail --after printed nothing", side)
                r = lp.interrupt()
                r["stdout"] = "\n".join(lines)
                res[side] = r
            h.compare("tail-retry-initial-after", res)
            assert res["ref"]["rc"] == 130 and res["plasma"]["rc"] == 130, ("tail-retry-initial-after", res)
        finally:
            proxy.close()

        # SIGSTOP/SIGCONT and SIGWINCH during retry backoff do not abort or shorten it.
        proxy = Proxy(sp.port, up=False)
        try:
            env = penv_for(proxy)
            procs = {side: h.tail_start(side, ["tail", "dev", "--last", "1"], env=env) for side in ("ref", "plasma")}
            time.sleep(0.35)
            for side, lp in procs.items():
                lp.p.send_signal(signal.SIGSTOP)
            time.sleep(0.15)
            for side, lp in procs.items():
                lp.p.send_signal(signal.SIGCONT)
                lp.p.send_signal(signal.SIGWINCH)
            time.sleep(0.25)
            proxy.up = True
            res = {}
            for side, lp in procs.items():
                line = lp.line(15)
                assert line is not None, ("tail signals-backoff line missing", side)
                r = lp.interrupt()
                r["stdout"] = line
                res[side] = r
            h.compare("tail-signals-backoff", res)
            assert res["ref"]["rc"] == 130 and res["plasma"]["rc"] == 130, ("tail-signals-backoff", res)
        finally:
            proxy.close()

        proxy = Proxy(sp.port, up=False)
        try:
            env = penv_for(proxy)
            procs = {side: h.start_raw(side, "wait", "dev", "--timeout", "10m", env=env) for side in ("ref", "plasma")}
            time.sleep(0.35)
            for side, p in procs.items():
                p.send_signal(signal.SIGSTOP)
            time.sleep(0.15)
            for side, p in procs.items():
                p.send_signal(signal.SIGCONT)
                p.send_signal(signal.SIGWINCH)
            time.sleep(0.25)
            proxy.up = True
            deadline = time.monotonic() + 10
            while (proxy.requests < 4 or sum(1 for l in proxy.lines if "wait=25" in l) < 2) and time.monotonic() < deadline:
                time.sleep(0.05)
            assert proxy.requests >= 4 and sum(1 for l in proxy.lines if "wait=25" in l) >= 2, ("wait signals-backoff recover", proxy.requests, proxy.lines)
            h.ref_post("dev", "after sigcont winch backoff wait")
            out = {}
            for side, p in procs.items():
                o, e = p.communicate(timeout=12)
                out[side] = {"rc": p.returncode, "stdout": o, "stderr": e}
                assert p.returncode == 0, ("wait-signals-backoff", side, out[side])
            h.compare("wait-signals-backoff", out)
        finally:
            proxy.close()

        diffs = [r["name"] for r in h.rows if not r["same"]]
        report = {"referenceCli": str(a.reference_cli), "plasmaBinary": h.plasma,
                  "plasmaBinarySha256": subprocess.check_output(["sha256sum", h.plasma], text=True).split()[0],
                  "serverUrl": h.url, "checks": len(h.rows), "differences": diffs,
                  "rows": [{"name": r["name"], "same": r["same"]} for r in h.rows],
                  "evidenceClass": "events-2 tail/wait differential against pinned Board local server; CLI-only temp bypass build, live bearer login blocked"}
        if a.report:
            a.report.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps({k: report[k] for k in ("checks", "differences", "evidenceClass")}, indent=2))
        return 1 if diffs else 0
    finally:
        h.stop_server()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", file=sys.stderr)
        raise
