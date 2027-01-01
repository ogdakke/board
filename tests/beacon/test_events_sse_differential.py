#!/usr/bin/env python3
"""Differential check of Board-compatible SSE framing against pinned Board.

Starts the pinned @vercel/board local server with a short streamMaxMs, then
Plasma on the same scripted sequence (filters, last, resume, empty page,
deadline close, inbox). Compares normalized SSE frames: cursor values are
renamed by first appearance, timestamps and opaque ids are normalized. Runs
against Plasma SQLite or PostgreSQL; disposable local data only.
"""
import argparse, contextlib, hashlib, http.client, json, os, pathlib, secrets, select, signal, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
from types import SimpleNamespace
from urllib.parse import quote, urlencode

repo = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/coordinator"))
import bench
import providers as fixtures

DEFAULT_REF = pathlib.Path("/home/dw/.t3/worktrees/plasma-swarm/t3-c5be12c0-03fb03e67dde3572/tests/parity/node_modules/@vercel/board/dist/cli.mjs")
STREAM_MAX_MS = 2000


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


class SseClient:
    def __init__(self, conn, headers):
        self.conn = conn
        self.conn.request("GET", headers.pop("_path"), headers=headers)
        self.res = self.conn.getresponse()
        self.status = self.res.status
        self.headers = {k.lower(): v for k, v in self.res.getheaders()}
        self.body = ""
        if self.status != 200:
            try: self.body = self.res.read(500).decode("utf-8", "replace")
            except Exception: pass
            self.sock = None
        else:
            self.sock = self.conn.sock or self.res.fp.raw._sock
            if self.sock: self.sock.settimeout(5)
        self.eof = False

    def close(self):
        for action in (self.res.close, self.conn.close):
            try: action()
            except Exception: pass
        try:
            if self.sock is not None: self.sock.close()
        except Exception: pass

    def frame(self, timeout=5):
        if self.sock: self.sock.settimeout(timeout)
        event = "message"; data = []; ident = None; comment = []
        while True:
            raw = self.res.readline()
            if raw == b"":
                self.eof = True
                return None
            line = raw.decode("utf-8").rstrip("\r\n")
            if line == "":
                if not data and ident is None and not comment and event == "message":
                    continue
                return {"event": event, "data": "\n".join(data), "id": ident, "comment": comment}
            if line.startswith(":"): comment.append(line[1:].strip())
            elif line.startswith("event:"): event = line[6:].strip()
            elif line.startswith("data:"): data.append(line[5:].strip())
            elif line.startswith("id:"): ident = line[3:].strip()

    def next_frame(self, timeout=8):
        deadline = time.monotonic() + timeout
        f = self.frame(timeout=max(0.05, deadline - time.monotonic()))
        return f

    def frame_with(self, predicate, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            f = self.frame(timeout=max(0.05, deadline - time.monotonic()))
            if f is None: return None
            if predicate(f): return f
        return None

    def until_eof(self, timeout=8):
        frames = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            f = self.frame(timeout=max(0.05, deadline - time.monotonic()))
            if f is None: return frames
            frames.append(f)
        return frames


def json_request(port, path, method="GET", body=None, headers=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    h = dict(headers or {})
    if data is not None: h.setdefault("Content-Type", "application/json")
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try: parsed = json.loads(raw)
        except Exception: parsed = raw.decode("utf-8", "replace")
        return e.code, parsed


class BoardSide:
    def __init__(self, node, ref_cli, scratch):
        self.node = str(node); self.ref_cli = str(ref_cli.resolve())
        self.script = str((repo / "tests/beacon/board_sse_reference.mjs").resolve())
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="sse-ref-", dir=str(scratch)))
        self.port = free_port(); self.token = "sse-ref-token"; self.proc = None; self.url = None; self.base = None
        self.first_headers = None
    def start(self):
        module_dir = str(pathlib.Path(self.ref_cli).parent)
        self.proc = subprocess.Popen(
            [self.node, self.script, "--port", str(self.port), "--dir", str(self.dir),
             "--module-dir", module_dir, "--token", self.token, "--stream-max-ms", str(STREAM_MAX_MS)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise AssertionError(("board ref failed", self.proc.stderr.read()))
            ready, _, _ = select.select([self.proc.stdout], [], [], 0.2)
            if ready:
                line = self.proc.stdout.readline()
                if line.startswith("READY "):
                    self.url = line.split(" ", 1)[1].strip(); break
        assert self.url, "board ref did not become ready"
        self.base = "/api/board"
    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
            try: self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired: self.proc.kill(); self.proc.wait(timeout=5)
    def api(self, method, path, body=None):
        h = {"Authorization": "Bearer " + self.token}
        return json_request(self.port, self.base + path, method, body, h)
    def sse(self, path, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        h = {"Authorization": "Bearer " + self.token, "Accept": "text/event-stream", "_path": self.base + path}
        if headers: h.update(headers)
        s = SseClient(conn, h)
        if s.status == 200 and self.first_headers is None:
            self.first_headers = dict(s.headers)
        return s


class PlasmaSide:
    def __init__(self, binary, venv, revision, scratch, backend, pg_native):
        self.binary = binary; self.venv = venv; self.revision = revision; self.scratch = scratch
        self.backend = backend; self.pg_native = pg_native; self.ctx = None; self.first_headers = None
    def __enter__(self):
        self.ctx = plasma_team(self.binary, self.venv, self.revision, self.scratch, self.backend, self.pg_native)
        self.port, self.owner, self.base = self.ctx.__enter__()
        self.cookie = "; ".join(k + "=" + v for k, v in self.owner.cookies.items())
        return self
    def __exit__(self, *exc):
        return self.ctx.__exit__(*exc)
    def api(self, method, path, body=None):
        status, raw, _ = self.owner.call(self.base + path, method, body, 30)
        try: doc = json.loads(raw) if raw else None
        except Exception: doc = raw.decode("utf-8", "replace")
        return status, doc
    def sse(self, path, headers=None):
        deadline = time.monotonic() + 5
        while True:
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
            h = {"Cookie": self.cookie, "Accept": "text/event-stream", "_path": self.base + path}
            if headers: h.update(headers)
            s = SseClient(conn, h)
            if s.status != 503 and s.status != 429:
                if s.status == 200 and self.first_headers is None:
                    self.first_headers = dict(s.headers)
                return s
            if s.status == 429 or time.monotonic() >= deadline:
                return s
            s.close()
            time.sleep(0.1)


@contextlib.contextmanager
def plasma_team(binary, venv, revision, scratch, backend, pg_native):
    db_ctx = fixtures.database(pg_native, True) if backend == "postgres" else contextlib.nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    with tempfile.TemporaryDirectory(dir=scratch, prefix="sse-plasma-") as raw, db_ctx as db_env:
        root = pathlib.Path(raw); packs = root / "providers"; packs.mkdir()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=repo, fixture_venv=venv, revision=revision), packs)
        port = bench.free_port(); origin = f"http://127.0.0.1:{port}"
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root), "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
               "BOARD_DATA_DIR": str(root / "data"), "BOARD_STORAGE_DRIVER": "local", "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port),
               "BOARD_PUBLIC_URL": origin, "BOARD_AUTH_PROVIDER_ROOT": str(packs), "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
               "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32), "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
               "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32), "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "30",
               "BOARD_STREAM_IDLE_SECONDS": "5", "BOARD_STREAM_MAX_SECONDS": "2", "BLOOD_WORKERS": "8", **db_env}
        bench.operator(binary, "migrate", root, env, 60)
        proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
        with bench.process([binary, "serve"], root, env, port, 60, grace=25):
            owner = bench.Browser(port); base, _ = owner.login(proof, 60)
            yield port, owner, base


class Ctx:
    def __init__(self, side):
        self.side = side
        self.ids = {}


def setup(side):
    ctx = Ctx(side)
    for ch in ("general", "other", "lastch", "resumech"):
        st, doc = side.api("POST", "/channels", {"path": ch})
        assert st in (200, 201), ("create channel", ch, st, doc)
    def post(channel, text):
        st, doc = side.api("POST", "/messages", {"channel": channel, "text": text})
        assert st in (200, 201), ("post", channel, text, st, doc)
        return doc["message"]["id"]
    ctx.ids["seed1"] = post("general", "seed one")
    ctx.ids["seed2"] = post("general", "seed two")
    ctx.ids["root"] = post("general", "root inbox")
    ctx.ids["last1"] = post("lastch", "last one")
    ctx.ids["last2"] = post("lastch", "last two")
    return ctx


def connected(s, label):
    f = s.frame_with(lambda f: "connected" in f["comment"], timeout=6)
    assert f is not None, (label, "no connected")
    return f


def script(side, port):
    ctx = setup(side)
    cases = []

    # 1. filters + live event
    s = side.sse("/events?channel=general")
    frames = [connected(s, "filter"), s.next_frame()]
    side.api("POST", "/messages", {"channel": "other", "text": "filtered other"})
    side.api("POST", "/messages", {"channel": "general", "text": "filtered general"})
    ev = s.frame_with(lambda f: f["event"] == "board", timeout=8)
    assert ev is not None, "filter live event missing"
    frames.append(ev)
    s.close()
    cases.append(("filter-live", frames, None))

    # 2. filtered event advances cursor; bare id appears when the stream deadline closes it
    s = side.sse("/events?channel=general")
    t0 = time.monotonic()
    frames = [connected(s, "filtered deadline"), s.next_frame()]
    side.api("POST", "/messages", {"channel": "other", "text": "filtered until deadline"})
    frames.extend(s.until_eof(timeout=STREAM_MAX_MS / 1000 + 4))
    dur = time.monotonic() - t0
    s.close()
    cases.append(("filtered-deadline", frames, dur))

    # 3. last= first page then live follow
    s = side.sse("/events?channel=lastch&last=1")
    frames = [connected(s, "last"), s.frame_with(lambda f: f["event"] == "board", timeout=8)]
    side.api("POST", "/messages", {"channel": "lastch", "text": "last live"})
    frames.append(s.frame_with(lambda f: f["event"] == "board", timeout=8))
    s.close()
    cases.append(("last", frames, None))

    # 4. Last-Event-ID resume
    s1 = side.sse("/events?channel=resumech")
    f1 = [connected(s1, "resume1"), s1.next_frame()]
    side.api("POST", "/messages", {"channel": "resumech", "text": "resume one"})
    e1 = s1.frame_with(lambda f: f["event"] == "board", timeout=8)
    f1.append(e1)
    cursor = json.loads(e1["data"])["cursor"]
    s1.close()
    side.api("POST", "/messages", {"channel": "resumech", "text": "resume missed"})
    s2 = side.sse("/events?channel=resumech", {"Last-Event-ID": cursor})
    f2 = [connected(s2, "resume2"), s2.frame_with(lambda f: f["event"] == "board", timeout=8)]
    s2.close()
    cases.append(("resume", f1 + f2, None))

    # 5. empty first page with query after equal to the current head still sends bare id
    st, doc = side.api("GET", "/events?wait=0")
    assert st == 200, (st, doc)
    s = side.sse("/events?after=" + quote(doc["cursor"]))
    frames = [connected(s, "empty"), s.next_frame()]
    s.close()
    cases.append(("empty-page", frames, None))

    # 6. deadline closes an idle stream around the configured lifetime
    st, doc = side.api("GET", "/events?wait=0")
    assert st == 200, (st, doc)
    t0 = time.monotonic()
    s = side.sse("/events?after=" + quote(doc["cursor"]))
    frames = [connected(s, "deadline"), s.next_frame()]
    frames.extend(s.until_eof(timeout=STREAM_MAX_MS / 1000 + 4))
    dur = time.monotonic() - t0
    s.close()
    cases.append(("deadline-close", frames, dur))

    # 7. inbox events and resume
    st, doc = side.api("GET", "/me/inbox/events?wait=0")
    assert st == 200, (st, doc)
    s = side.sse("/me/inbox/events?after=" + quote(doc["cursor"]))
    frames = [connected(s, "inbox"), s.next_frame()]
    st, doc = side.api("POST", "/me/inbox", {"id": ctx.ids["root"]})
    assert st in (200, 201), ("add inbox", st, doc)
    ev = s.frame_with(lambda f: f["event"] == "inbox", timeout=8)
    assert ev is not None, "inbox event missing"
    frames.append(ev)
    inbox_cursor = json.loads(ev["data"])["cursor"]
    s.close()
    st, doc = side.api("POST", "/messages", {"channel": "general", "text": "inbox second root"})
    assert st in (200, 201), ("post second root", st, doc)
    second_root = doc["message"]["id"]
    st, doc = side.api("POST", "/me/inbox", {"id": second_root})
    assert st in (200, 201), ("add inbox second", st, doc)
    s2 = side.sse("/me/inbox/events", {"Last-Event-ID": inbox_cursor})
    frames2 = [connected(s2, "inbox2"), s2.frame_with(lambda f: f["event"] == "inbox", timeout=8)]
    s2.close()
    cases.append(("inbox", frames + frames2, None))

    return cases, side.first_headers


TIME_KEYS = {"createdAt", "editedAt", "deletedAt", "at", "until", "respondedAt", "updatedAt", "spawnedAt"}
ID_KEYS = {"id", "re", "replyTo", "thread", "root", "reply", "message", "actor", "principal", "profile", "reader", "by", "channelId", "unreadFrom"}


def normalize_frames(frames):
    cursor_map = {}
    id_map = {}
    def cursor(s):
        if not isinstance(s, str): return s
        if s not in cursor_map: cursor_map[s] = f"C{len(cursor_map)}"
        return cursor_map[s]
    def ident(s):
        if not isinstance(s, str): return s
        if s not in id_map: id_map[s] = f"I{len(id_map)}"
        return id_map[s]
    def walk(v, key=None):
        if isinstance(v, dict):
            return {k: walk(val, k) for k, val in sorted(v.items())}
        if isinstance(v, list):
            return [walk(x, None) for x in v]
        if key == "cursor":
            return cursor(v)
        if key in TIME_KEYS and isinstance(v, str):
            return "<time>"
        if key in ID_KEYS and isinstance(v, str):
            return ident(v)
        if key in ("handle", "name") and isinstance(v, str):
            return "<fixture>"
        return v
    out = []
    for f in frames:
        if f is None:
            out.append({"missing": True}); continue
        data = None
        if f["data"]:
            try: data = walk(json.loads(f["data"]))
            except Exception: data = {"raw": f["data"]}
        out.append({
            "comment": sorted(f["comment"]),
            "event": f["event"],
            "id": cursor(f["id"]) if f["id"] else None,
            "data": data,
        })
    return out


CLASSIFICATION_RULES = {
    "message-author-id": {
        "reason": "Board event author view omits id (actor carries it); Plasma shared MessageView writer includes author.id",
        "owner": "Events/Messages message-view parity (not SSE framing)",
    },
    "message-revision-counter": {
        "reason": "Board revision is its local log index; Plasma stores a per-message revision counter",
        "owner": "Events/Messages store parity (not SSE framing)",
    },
    "message-version-counter": {
        "reason": "Board version is its local mutation index; Plasma stores a per-message version counter",
        "owner": "Events/Messages store parity (not SSE framing)",
    },
    "inbox-item-version-counter": {
        "reason": "Board inbox item version follows its local change index; Plasma stores a per-item version",
        "owner": "Inbox/Events store parity (not SSE framing)",
    },
    "connection-close": {
        "reason": "Pinned Blood Outcome.Pull writes Connection: close; hop-by-hop header accepted for SSE",
        "owner": "SSE transport pinned to Blood 0.0.28",
    },
}
EXPECTED_CLASSIFIED_HASH = "ea6255e09c4fe37e1e46827f5937751709a4a5cfcbdd3a4aff2219b373c57736"


def diff_values(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            p = f"{path}.{key}" if path else key
            if key not in a:
                yield p, "<absent>", b[key]
            elif key not in b:
                yield p, a[key], "<absent>"
            else:
                yield from diff_values(a[key], b[key], p)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            yield f"{path}.length", len(a), len(b)
        for i, (x, y) in enumerate(zip(a, b)):
            yield from diff_values(x, y, f"{path}[{i}]")
    elif type(a) is not type(b) or a != b:
        yield path, a, b


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plasma-binary", required=True, type=pathlib.Path)
    ap.add_argument("--reference-cli", type=pathlib.Path, default=DEFAULT_REF)
    ap.add_argument("--node", default="/home/dw/.nvm/versions/node/v26.14.0/bin/node")
    ap.add_argument("--venv", required=True, type=pathlib.Path)
    ap.add_argument("--revision", required=True)
    ap.add_argument("--backend", choices=["sqlite", "postgres"], default="sqlite")
    ap.add_argument("--pg-native", type=pathlib.Path)
    ap.add_argument("--scratch", required=True, type=pathlib.Path)
    ap.add_argument("--report", type=pathlib.Path)
    a = ap.parse_args(); os.umask(0o077)
    a.scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    ref = BoardSide(a.node, a.reference_cli, a.scratch)
    report = {"backend": a.backend, "referenceCli": str(a.reference_cli),
              "plasmaBinary": str(a.plasma_binary.resolve()),
              "plasmaBinarySha256": subprocess.check_output(["sha256sum", str(a.plasma_binary.resolve())], text=True).split()[0],
              "streamMaxMs": STREAM_MAX_MS}
    diffs = []
    try:
        ref.start()
        ref_cases, ref_headers = script(ref, ref.port)
        with PlasmaSide(a.plasma_binary.resolve(), a.venv.resolve(), a.revision, a.scratch, a.backend, a.pg_native) as pl:
            pl_cases, pl_headers = script(pl, pl.port)
        by_name_ref = {name: (frames, dur) for name, frames, dur in ref_cases}
        by_name_pl = {name: (frames, dur) for name, frames, dur in pl_cases}
        rows = []
        classified_counts = {}
        classified_values = {}
        observed_cases = set()
        identical_frames = 0
        classified_frames = 0
        total_frames = 0
        def add_classified(case_name, field, board_val, plasma_val, count=1):
            rule = CLASSIFICATION_RULES.get(case_name)
            if rule is None:
                return False
            key = (case_name, field, board_val, plasma_val)
            classified_counts[key] = classified_counts.get(key, 0) + count
            classified_values[key] = {"reason": rule["reason"], "owner": rule["owner"]}
            observed_cases.add(case_name)
            return True
        def generic(v):
            if v == "<absent>": return "<absent>"
            if isinstance(v, int): return "<int>"
            if isinstance(v, str) and v.startswith("I") and v[1:].isdigit(): return "<opaque-id>"
            if isinstance(v, list) and len(v) == 0: return "[]"
            if isinstance(v, str): return v
            return type(v).__name__
        def classify(frame_case, field, bval, pval):
            import re as _re
            if _re.fullmatch(r"data\.(message|item\.first|item\.last)\.author\.id", field):
                return add_classified("message-author-id", "data.<message>.author.id", generic(bval), generic(pval))
            if _re.fullmatch(r"data\.(message|item\.first|item\.last)\.revision", field):
                return add_classified("message-revision-counter", "data.<message>.revision", generic(bval), generic(pval))
            if _re.fullmatch(r"data\.(message|item\.first|item\.last)\.version", field):
                return add_classified("message-version-counter", "data.<message>.version", generic(bval), generic(pval))
            if field == "data.item.version":
                return add_classified("inbox-item-version-counter", "data.item.version", generic(bval), generic(pval))
            return False
        for name in [c[0] for c in ref_cases]:
            rf, rdur = by_name_ref[name]
            pf, pdur = by_name_pl[name]
            rn, pn = normalize_frames(rf), normalize_frames(pf)
            row_classified_frames = 0
            row_identical = 0
            case_error = False
            if len(rn) != len(pn):
                diffs.append({"case": name, "error": "frame count differs", "board": len(rn), "plasma": len(pn)})
                case_error = True
            else:
                for i, (bf, pfrm) in enumerate(zip(rn, pn)):
                    total_frames += 1
                    if bf == pfrm:
                        identical_frames += 1
                        row_identical += 1
                        continue
                    frame_diffs = list(diff_values(bf, pfrm))
                    frame_ok = True
                    for path, bv, pv in frame_diffs:
                        if not classify(name, path, bv, pv):
                            diffs.append({"case": name, "frame": i, "field": path, "board": bv, "plasma": pv,
                                          "error": "unclassified difference"})
                            frame_ok = False
                        else:
                            pass
                    if frame_ok:
                        classified_frames += 1
                        row_classified_frames += 1
                    else:
                        case_error = True
            # Header checks (semantic headers only; Date/transfer framing ignored).
            header_ok = True
            duration_ok = True
            if name == "filter-live":
                def hval(headers, key):
                    return (headers or {}).get(key, "<absent>")
                for key in ("content-type", "cache-control", "content-encoding"):
                    if hval(ref_headers, key) != hval(pl_headers, key):
                        diffs.append({"case": "headers", "field": f"headers.{key}",
                                      "board": hval(ref_headers, key), "plasma": hval(pl_headers, key),
                                      "error": "unclassified header difference"})
                        header_ok = False
                for key in ("x-accel-buffering",):
                    if hval(ref_headers, key) not in ("<absent>", "no") or hval(pl_headers, key) not in ("<absent>", "no"):
                        diffs.append({"case": "headers", "field": f"headers.{key}",
                                      "board": hval(ref_headers, key), "plasma": hval(pl_headers, key),
                                      "error": "unexpected buffering header"})
                        header_ok = False
                bc, pc = hval(ref_headers, "connection"), hval(pl_headers, "connection")
                if bc != pc:
                    if not add_classified("connection-close", "headers.connection", bc, pc):
                        diffs.append({"case": "headers", "field": "headers.connection",
                                      "board": bc, "plasma": pc, "error": "unclassified header difference"})
                        header_ok = False
                if rdur is not None and pdur is not None:
                    if not (1.2 <= rdur <= STREAM_MAX_MS / 1000 + 2.5 and
                            1.2 <= pdur <= STREAM_MAX_MS / 1000 + 2.5):
                        diffs.append({"case": name, "deadline": {"board": rdur, "plasma": pdur},
                                      "error": "deadline close timing outside bound"})
                        duration_ok = False
            same = (not case_error) and header_ok and duration_ok
            rows.append({"name": name, "same": same, "frames": len(rn),
                         "identicalFrames": row_identical,
                         "classifiedFrames": row_classified_frames,
                         "boardDurationMs": None if rdur is None else round(rdur * 1000),
                         "plasmaDurationMs": None if pdur is None else round(pdur * 1000),
                         "board": rn if not same else None,
                         "plasma": pn if not same else None})
        # Any declared classification rule that never appeared is stale.
        for rule in sorted(set(CLASSIFICATION_RULES) - observed_cases):
            diffs.append({"case": rule, "error": "stale classification rule not observed"})
        classified = []
        for key in sorted(classified_counts):
            cname, field, bval, pval = key
            meta = classified_values[key]
            classified.append({"case": cname, "field": field, "board": bval, "plasma": pval,
                               "occurrences": classified_counts[key], **meta})
        pinned_payload = {"classified": classified,
                          "frames": {"total": total_frames, "identical": identical_frames,
                                     "classified": classified_frames}}
        canonical = json.dumps(pinned_payload, sort_keys=True, separators=(",", ":"))
        classified_hash = hashlib.sha256(canonical.encode()).hexdigest()
        if EXPECTED_CLASSIFIED_HASH and classified_hash != EXPECTED_CLASSIFIED_HASH:
            diffs.append({"case": "classified-hash", "expected": EXPECTED_CLASSIFIED_HASH,
                          "actual": classified_hash,
                          "error": "classified output changed; review and pin the new classification"})
        report["rows"] = rows
        report["identicalFrames"] = identical_frames
        report["classifiedFrames"] = classified_frames
        report["totalFrames"] = total_frames
        report["classified"] = classified
        report["classifiedHash"] = classified_hash
        report["headers"] = {"board": {k: (ref_headers or {}).get(k) for k in ("content-type", "cache-control", "connection", "x-accel-buffering")},
                             "plasma": {k: (pl_headers or {}).get(k) for k in ("content-type", "cache-control", "connection", "x-accel-buffering")}}
        report["differences"] = diffs
        report["same"] = not diffs
        if a.report: a.report.write_text(json.dumps(report, indent=2) + "\n")
        if diffs:
            print(json.dumps(report, indent=2)[:8000]); return 1
        print(f"PASS SSE differential vs Board {a.backend}: " + ", ".join(f"{r['name']}:{r['frames']}" for r in rows)
              + f"; frames identical={identical_frames} classified={classified_frames} total={total_frames}; hash={classified_hash}")
        return 0

    finally:
        ref.stop()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", file=sys.stderr)
        raise
