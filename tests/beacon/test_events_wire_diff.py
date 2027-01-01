#!/usr/bin/env python3
"""Compare Plasma browser events wire shape with pinned Board local server.

Seeds the same fixture through each server's own normal API (browser session for
Plasma; bearer token for pinned Board local server), reads GET /events (last,
after cursor, channel filter), GET /messages/<root>, and compares the fields the
CLI tail/wait formatter reads. Runs SQLite and PostgreSQL.
"""
import argparse, contextlib, json, os, pathlib, re, secrets, select, socket, subprocess, sys, tempfile, time, urllib.request, urllib.error
from types import SimpleNamespace
from urllib.parse import urlencode

REPO = pathlib.Path("/home/dw/.cache/beacon-events-2")
sys.path.insert(0, str(REPO / "tests/coordinator"))
sys.path.insert(0, str(REPO / "tests/perf"))
import providers as fixtures
import bench

DEFAULT_REF = pathlib.Path("/home/dw/.t3/worktrees/plasma-swarm/t3-c5be12c0-03fb03e67dde3572/tests/parity/node_modules/@vercel/board/dist/cli.mjs")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


def req(port, path, method="GET", body=None, headers=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    h = dict(headers or {})
    if data is not None:
        h.setdefault("Content-Type", "application/json")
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


class BoardRef:
    def __init__(self, ref_cli, node, scratch):
        self.ref_cli = ref_cli.resolve(); self.node = node
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="wire-board-", dir=str(scratch)))
        self.home = self.root / "home"; self.home.mkdir(mode=0o700)
        self.data = self.root / "data"
        self.proc = None; self.port = None; self.url = None; self.token = None
    def start(self):
        self.port = free_port()
        env = {"PATH": str(pathlib.Path(self.node).parent) + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
               "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config"), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
        self.proc = subprocess.Popen([self.node, str(self.ref_cli), "serve", "--dir", str(self.data), "--port", str(self.port), "--no-inspect", "--no-open"],
                                     cwd=str(self.home), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise AssertionError(("board serve failed", self.proc.stderr.read()))
            ready, _, _ = select.select([self.proc.stdout], [], [], 0.2)
            if ready:
                line = self.proc.stdout.readline()
                m = re.search(r"serving a local board at (http://\S+)", line)
                if m: self.url = m.group(1); break
        assert self.url, "board serve did not print URL"
        for _ in range(100):
            for p in self.home.rglob("*.json"):
                try: x = json.loads(p.read_text())
                except Exception: continue
                if isinstance(x, dict) and x.get("url") == self.url and isinstance(x.get("token"), str):
                    self.token = x["token"]; break
            if self.token: break
            time.sleep(0.05)
        assert self.token, "board token missing"
        # parse port from URL
        from urllib.parse import urlsplit
        self.port = urlsplit(self.url).port
        self.base_path = urlsplit(self.url).path.rstrip("/")
    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(__import__("signal").SIGINT)
            try: self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired: self.proc.kill(); self.proc.wait(timeout=5)


def project_author(a):
    if not isinstance(a, dict): return None
    via = a.get("via")
    return {"name_type": type(a.get("name")).__name__, "name_nonempty": bool(a.get("name")),
            "via": None if via is None else {"name_type": type(via.get("name")).__name__, "env_is_null": via.get("environment") is None}}


def project_task(t):
    if not isinstance(t, dict): return None
    return {"state": t.get("state"), "needs_len": len(t.get("needs", [])) if isinstance(t.get("needs"), list) else None,
            "assigned_present": t.get("assigned") is not None if "assigned" in t else None,
            "claim_present": t.get("claim") is not None if "claim" in t else None}


def project_message(m):
    if not isinstance(m, dict): return None
    by = m.get("by") if isinstance(m.get("by"), dict) else {}
    attachments = m.get("attachments") if isinstance(m.get("attachments"), list) else []
    links = m.get("links") if isinstance(m.get("links"), list) else []
    reactions = m.get("reactions") if isinstance(m.get("reactions"), dict) else {}
    labels = m.get("labels") if isinstance(m.get("labels"), dict) else {}
    task = m.get("task")
    out = {
        "id": isinstance(m.get("id"), str) and len(m["id"]) > 0,
        "channel": m.get("channel"),
        "text": m.get("text"),
        "re": None if m.get("re") is None else (isinstance(m.get("re"), str) and len(m["re"]) > 0),
        "by_keys": sorted(by.keys()),
        "by_values_nonempty": {k: isinstance(v, str) and len(v) > 0 for k, v in by.items()},
        "author": project_author(m.get("author")),
        "attachments": [{"name": a.get("name"), "has_id": isinstance(a.get("id"), str) and bool(a.get("id"))} for a in attachments],
        "links": [{"message_present": l.get("message") is not None, "has_url": isinstance(l.get("url"), str)} for l in links],
        "labels": labels,
        "reactions": {k: len(v) for k, v in reactions.items()},
    }
    if isinstance(task, dict):
        out["task"] = project_task(task)
    return out


def project_payload(kind, p):
    if not isinstance(p, dict): return None
    if kind.startswith("task."):
        out = {"keys": sorted(p.keys())}
        if "needs" in p: out["needs_len"] = len(p["needs"]) if isinstance(p["needs"], list) else None
        if "for" in p: out["for_present"] = p["for"] is not None
        if "result" in p: out["result"] = p["result"]
        if "reason" in p: out["reason"] = p["reason"]
        if "kind" in p: out["kind"] = p["kind"]
        if "epoch" in p: out["epoch_type"] = type(p["epoch"]).__name__
        return out
    if kind == "labels.changed":
        return {"set": p.get("set"), "unset": p.get("unset")}
    if kind.startswith("reaction."):
        return {"emoji": p.get("emoji")}
    if kind == "message.sync_failed":
        return {"target": p.get("target"), "error": p.get("error")}
    # posted/edited/deleted/linked: formatter reads the message object
    return None


def project_actor(a):
    if not isinstance(a, dict):
        return None
    via = a.get("via")
    return {"id": isinstance(a.get("id"), str) and len(a.get("id")) > 0,
            "name_type": type(a.get("name")).__name__, "name_nonempty": bool(a.get("name")),
            "via": None if via is None else {"name_type": type(via.get("name")).__name__,
                                              "env_is_null": via.get("environment") is None}}


CLI_EVENT_TYPES = ("message.", "task.", "reaction.", "labels.changed")


def project_events(doc, excluded=None):
    out = []
    for ev in doc.get("events", []):
        kind = ev.get("type", "")
        if not kind.startswith(CLI_EVENT_TYPES):
            if excluded is not None:
                excluded.append(kind)
            continue
        out.append({
            "type": kind,
            "cursor": isinstance(ev.get("cursor"), str) and len(ev["cursor"]) > 0,
            "message": project_message(ev.get("message")),
            "payload": project_payload(kind, ev.get("payload", {})),
            "actor": project_actor(ev.get("actor")),
        })
    return out


def action_sequence(api):
    # api(method, path, body) -> (status, doc)
    ch = {}
    for chn in ("dev", "events"):
        st, doc = api("POST", "/channels", {"path": chn})
        assert st in (200, 201), ("create channel", chn, st, doc)
    def post(channel, text, **extra):
        st, doc = api("POST", "/messages", {"channel": channel, "text": text, **extra})
        assert st in (200, 201), ("post", channel, st, doc)
        return doc["message"]["id"]
    root = post("dev", "root")
    st, doc = api("POST", "/messages", {"re": root, "text": "reply"})
    assert st in (200, 201), ("reply", st, doc)
    reply = doc["message"]["id"]
    first = post("events", "first")
    st, doc = api("POST", f"/messages/{first}/edit", {"text": "edited"})
    assert st == 200, ("edit", st, doc)
    st, doc = api("POST", f"/messages/{first}/labels", {"set": {"stage": "one"}, "unset": []})
    assert st == 200, ("label", st, doc)
    st, doc = api("POST", f"/messages/{first}/reactions", {"emoji": "eyes"})
    assert st in (200, 201), ("react", st, doc)
    st, doc = api("POST", f"/messages/{first}/reactions", {"emoji": "eyes", "remove": True})
    assert st in (200, 201), ("unreact", st, doc)
    gone = post("events", "gone")
    st, doc = api("POST", f"/messages/{gone}/delete", {})
    assert st == 200, ("delete", st, doc)
    st, doc = api("POST", "/tasks", {"channel": "dev", "text": "task one"})
    assert st in (200, 201), ("task", st, doc)
    return {"root": root, "reply": reply, "first": first, "gone": gone}


def snapshot_events(api, ids):
    last_doc = api("GET", "/events?last=50&all=true")[1]
    cursor = last_doc["cursor"]
    # post one more root to compare after cursor
    st, doc = api("POST", "/messages", {"channel": "dev", "text": "after cursor"})
    assert st in (200, 201), ("post after cursor", st, doc)
    after_doc = api("GET", "/events?" + urlencode({"after": cursor, "all": "true"}))[1]
    channel_doc = api("GET", "/events?" + urlencode({"channel": "events", "last": 20, "all": "true"}))[1]
    thread_doc = api("GET", f"/messages/{ids['root']}")[1]
    excluded = []
    snap = {
        "last": project_events(last_doc, excluded),
        "after": project_events(after_doc, excluded),
        "channel_events": project_events(channel_doc, excluded),
        "thread_message": project_message(thread_doc.get("message")),
        "thread_replies": [project_message(x) for x in thread_doc.get("replies", [])],
    }
    return snap, sorted(set(excluded))


@contextlib.contextmanager
def plasma_team(binary, venv, revision, scratch, backend, pg_native):
    db_ctx = fixtures.database(pg_native, True) if backend == "postgres" else contextlib.nullcontext({"BOARD_DB_DRIVER": "sqlite"})
    with tempfile.TemporaryDirectory(dir=scratch, prefix="wire-plasma-") as raw, db_ctx as db_env:
        root = pathlib.Path(raw); packs = root / "providers"; packs.mkdir()
        bench.create_fixture_provider(SimpleNamespace(fixture_repo=REPO, fixture_venv=venv, revision=revision), packs)
        port = bench.free_port(); origin = f"http://127.0.0.1:{port}"
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(root), "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""),
               "BOARD_DATA_DIR": str(root / "data"), "BOARD_STORAGE_DRIVER": "local", "BOARD_BIND": "127.0.0.1", "BOARD_PORT": str(port),
               "BOARD_PUBLIC_URL": origin, "BOARD_AUTH_PROVIDER_ROOT": str(packs), "BOARD_GOOGLE_CLIENT_ID": "perf-fixture.apps.googleusercontent.com",
               "BOARD_GOOGLE_CLIENT_SECRET": secrets.token_urlsafe(32), "BOARD_AUTH_SESSION_KEY": secrets.token_urlsafe(32),
               "BOARD_AUTH_CURSOR_KEY": secrets.token_urlsafe(32), "BOARD_MIGRATIONS": "auto", "BOARD_REQUEST_TIMEOUT_SECONDS": "30",
               "BOARD_STREAM_IDLE_SECONDS": "5", "BLOOD_WORKERS": "8", **db_env}
        bench.operator(binary, "migrate", root, env, 60)
        proof = bench.operator(binary, "bootstrap-owner", root, env, 60).decode().strip()
        with bench.process([binary, "serve"], root, env, port, 60, grace=25):
            owner = bench.Browser(port); base, _ = owner.login(proof, 60); ws = base.rsplit("/", 1)[1]
            def api(method, path, body=None):
                h = owner.headers(method != "GET")
                return req(port, base + path, method, body, h)
            yield port, api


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
    a = ap.parse_args(); os.umask(0o077); a.scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    ref = BoardRef(a.reference_cli, a.node, a.scratch)
    report = {"backend": a.backend, "referenceCli": str(a.reference_cli), "plasmaBinary": str(a.plasma_binary.resolve()),
              "plasmaBinarySha256": subprocess.check_output(["sha256sum", str(a.plasma_binary.resolve())], text=True).split()[0]}
    try:
        ref.start()
        hdr = {"Authorization": "Bearer " + ref.token}
        def ref_api(method, path, body=None):
            return req(ref.port, ref.base_path + path, method, body, hdr)
        ref_ids = action_sequence(ref_api)
        ref_snap, ref_excluded = snapshot_events(ref_api, ref_ids)
        with plasma_team(a.plasma_binary.resolve(), a.venv.resolve(), a.revision, a.scratch, a.backend, a.pg_native) as (port, plasma_api):
            pl_ids = action_sequence(plasma_api)
            pl_snap, pl_excluded = snapshot_events(plasma_api, pl_ids)
        diffs = []
        for key in ("last", "after", "channel_events", "thread_message", "thread_replies"):
            if ref_snap[key] != pl_snap[key]:
                diffs.append({"section": key, "board": ref_snap[key], "plasma": pl_snap[key]})
        report["board_hidden_event_types"] = ref_excluded
        report["plasma_hidden_event_types"] = pl_excluded
        report["sections"] = {k: len(v) if isinstance(v, list) else (1 if v else 0) for k, v in ref_snap.items()}
        report["differences"] = diffs
        report["same"] = not diffs
        if a.report: a.report.write_text(json.dumps(report, indent=2) + "\n")
        if diffs:
            print(json.dumps(report, indent=2)[:4000]); return 1
        print(f"PASS events wire shape vs Board {a.backend}: last={len(ref_snap['last'])} after={len(ref_snap['after'])} channel={len(ref_snap['channel_events'])}")
        return 0
    finally:
        ref.stop()

if __name__ == "__main__":
    try: raise SystemExit(main())
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", file=sys.stderr); raise
