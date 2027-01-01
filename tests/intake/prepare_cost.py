"""Measure inbox_prepare cost with concurrent posting and a held write lock.

Usage: python tests/intake/prepare_cost.py BIN HELPER PYTHON [--pg]
Prints one JSON result line. The same database fixture and request mix are
used for the before (candidate-intake-2 eager write) and after (2b read-first)
binaries.
"""
import base64, importlib.util, json, os, sqlite3, subprocess, sys, threading, time
from pathlib import Path
from urllib.parse import urlencode

if "--pg" in sys.argv:
    sys.argv.remove("--pg"); PG = True
else:
    PG = False
BIN, HELPER, PYTHON = map(os.path.abspath, sys.argv[1:4])
ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "https://board.example.invalid"
CONFIG = {"clientId": "a2-fixture.apps.googleusercontent.com", "clientSecret": "fixture-only-client-secret", "publicOrigin": ORIGIN, "localDevelopment": False, "sessionKey": base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")}
CURSOR_KEY = base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode().rstrip("=")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def absorb(r, cookies):
    for line in r["headers"].splitlines():
        if line.startswith("Set-Cookie: "):
            n, v = line[12:].split("; ")[0].split("=", 1)
            if v: cookies[n] = v
            else: cookies.pop(n, None)


def raw_call(binary, db, pg, cookies, csrf, method, target, body=None, origin=ORIGIN):
    headers = ""
    if origin is not None: headers += f"Origin: {origin}\r\n"
    if cookies:
        headers += "Cookie: " + "; ".join(k + "=" + v for k, v in cookies.items()) + "\r\n"
    if body is not None:
        headers += "Content-Type: application/json\r\n"
        if csrf: headers += f"X-Board-CSRF: {csrf}\r\n"
    payload = {"config": CONFIG, "cursor_key": CURSOR_KEY, "action": "http",
               "method": method, "target": target, "headers": headers,
               "body": json.dumps(body) if body is not None else ""}
    if pg is not None: payload["pg"] = pg
    p = subprocess.run([binary, str(db), PYTHON, HELPER], input=json.dumps(payload), capture_output=True, text=True, timeout=70)
    if p.returncode != 0: raise RuntimeError(f"fixture rc {p.returncode}")
    return json.loads(p.stdout)


def percentile(values, q):
    if not values: return None
    s = sorted(values); i = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return round(s[i], 1)


def setup(binary, mod_cls, pg_cfg):
    inst = mod_cls("test_follow_provenance_post_mention_and_paths")
    if hasattr(inst, "cfg"): inst.cfg = pg_cfg
    inst.binary = binary
    inst.setUp()
    try:
        r = raw_call(binary, inst.db, getattr(inst, "pg", None), inst.cookies, inst.csrf, "POST", inst.route("/channels"), {"path": "dev"})
        if r["status"] not in (200, 201): raise RuntimeError(r["body"][:200])
        owner = (dict(inst.cookies), inst.csrf)
        # Invite member with the fixture's own login flow.
        inv = json.loads(raw_call(binary, inst.db, getattr(inst, "pg", None), owner[0], owner[1], "POST", "/api/invitations/issue", {"workspaceId": inst.ws, "email": "member@example.invalid", "role": "member"})["body"])["token"]
        cookies = {}
        r = raw_call(binary, inst.db, getattr(inst, "pg", None), cookies, None, "GET", "/api/session")
        absorb(r, cookies)
        csrf = json.loads(r["body"])["csrf"]
        r = raw_call(binary, inst.db, getattr(inst, "pg", None), cookies, csrf, "POST", "/auth/google/start", {"enrollment": "invite", "token": inv, "workspaceId": inst.ws})
        absorb(r, cookies)
        login = json.loads(r["body"])
        from urllib.parse import urlsplit, parse_qs
        state = parse_qs(urlsplit(login["authorizationUrl"]).query)["state"][0]
        r = raw_call(binary, inst.db, getattr(inst, "pg", None), cookies, csrf, "GET", "/auth/google/callback?" + urlencode({"state": state, "code": "member"}), origin=None)
        absorb(r, cookies)
        r = raw_call(binary, inst.db, getattr(inst, "pg", None), cookies, None, "GET", "/api/session")
        absorb(r, cookies)
        session = json.loads(r["body"]); csrf = session["csrf"]; base = session["workspaces"][0]["apiBase"]
        member = (dict(cookies), csrf)
        # Member follows dev so concurrent posts are delivered as well.
        r = raw_call(binary, inst.db, getattr(inst, "pg", None), member[0], member[1], "POST", base + "/me/inbox/follow", {"channel": "dev"})
        if r["status"] != 200: raise RuntimeError(r["body"][:200])
        return inst, owner, member, base
    except Exception:
        inst.doCleanups(); raise


def measure_locked(binary, inst, member, base, pg_cfg):
    baseline = []
    for _ in range(3):
        t = time.perf_counter()
        r = raw_call(binary, inst.db, getattr(inst, "pg", None), member[0], member[1], "GET", base + "/me/inbox?limit=20")
        if r["status"] != 200: raise RuntimeError(r["body"][:200])
        baseline.append((time.perf_counter() - t) * 1000)
    base_med = sorted(baseline)[1]
    if not PG:
        # The SQLite fixture's own startup configure() takes an Immediate write
        # transaction before dispatch, so an external writer blocks configure
        # for both binaries. Audit actual stream_heads writes from one inbox
        # request instead: eager inbox_prepare updates it; read-first does not.
        conn = sqlite3.connect(inst.db)
        conn.executescript("""
            CREATE TABLE bench_audit(n INTEGER NOT NULL);
            INSERT INTO bench_audit VALUES(0);
            CREATE TRIGGER bench_audit_trig AFTER UPDATE ON stream_heads BEGIN UPDATE bench_audit SET n=n+1; END;
        """)
        t = time.perf_counter()
        r = raw_call(binary, inst.db, None, member[0], member[1], "GET", base + "/me/inbox?limit=20")
        request_ms = (time.perf_counter() - t) * 1000
        updates = conn.execute("SELECT n FROM bench_audit").fetchone()[0]
        conn.executescript("DROP TRIGGER bench_audit_trig; DROP TABLE bench_audit;")
        conn.close()
        return {"baseline_median_ms": round(base_med, 1), "request_ms": round(request_ms, 1),
                "write_tx_updates_stream_heads": updates, "status": r["status"],
                "note": "SQLite fixture configure() already writes before dispatch; concurrent p95/max above are the lock-wait signal"}
    # PostgreSQL has no per-request configure write. Hold the workspace row
    # that eager inbox_prepare locks (stream_heads FOR UPDATE), for 500ms, and
    # time an inbox request that starts while it is held. Do not hold
    # auth_clock: browser authentication itself takes that global write lock
    # on every cookie request before reaching the inbox route.
    lock_ms = 500
    conn = inst.connect()
    conn.autocommit = False
    cur = conn.cursor()
    cur.execute("SELECT workspace_id FROM stream_heads WHERE workspace_id=%s FOR UPDATE", (inst.ws,))
    started = threading.Event(); result = {}
    def one():
        started.set()
        t = time.perf_counter()
        r = raw_call(binary, inst.db, inst.pg, member[0], member[1], "GET", base + "/me/inbox?limit=20")
        result["ms"] = (time.perf_counter() - t) * 1000
        result["status"] = r["status"]
    th = threading.Thread(target=one); th.start(); started.wait()
    time.sleep(lock_ms / 1000.0)
    conn.commit(); conn.close()
    th.join()
    return {"baseline_median_ms": round(base_med, 1), "request_ms": round(result["ms"], 1),
            "wait_over_baseline_ms": round(max(0.0, result["ms"] - base_med), 1),
            "status": result["status"], "hold_ms": lock_ms}


def measure_concurrent(binary, inst, owner, member, base, seconds=4.0):
    deadline = time.time() + seconds
    lock = threading.Lock(); read_lat = []; write_lat = []; read_errors = 0; write_errors = 0; seq = [0]
    def reader():
        nonlocal read_errors
        while time.time() < deadline:
            t = time.perf_counter()
            try:
                r = raw_call(binary, inst.db, getattr(inst, "pg", None), member[0], member[1], "GET", base + "/me/inbox?limit=20")
                ok = r["status"] == 200
            except Exception:
                ok = False
            dt = (time.perf_counter() - t) * 1000
            with lock:
                read_lat.append(dt)
                if not ok: read_errors += 1
    def writer():
        nonlocal write_errors
        while time.time() < deadline:
            with lock:
                seq[0] += 1; n = seq[0]
            t = time.perf_counter()
            try:
                r = raw_call(binary, inst.db, getattr(inst, "pg", None), owner[0], owner[1], "POST", base + "/messages", {"channel": "dev", "text": f"bench {n}"})
                ok = r["status"] in (200, 201)
            except Exception:
                ok = False
            dt = (time.perf_counter() - t) * 1000
            with lock:
                write_lat.append(dt)
                if not ok: write_errors += 1
    start = time.perf_counter()
    threads = [threading.Thread(target=reader) for _ in range(3)] + [threading.Thread(target=writer)]
    for th in threads: th.start()
    for th in threads: th.join()
    elapsed = time.perf_counter() - start
    return {"seconds": round(elapsed, 2), "inbox_reads": len(read_lat), "reads_per_s": round(len(read_lat) / elapsed, 2),
            "inbox_read_p50_ms": percentile(read_lat, 0.5), "inbox_read_p95_ms": percentile(read_lat, 0.95), "inbox_read_p99_ms": percentile(read_lat, 0.99), "inbox_read_max_ms": round(max(read_lat), 1) if read_lat else None,
            "read_errors": read_errors, "posts": len(write_lat), "posts_per_s": round(len(write_lat) / elapsed, 2),
            "post_p95_ms": percentile(write_lat, 0.95), "post_errors": write_errors}


def main():
    results = {"binary": BIN, "backend": "postgres" if PG else "sqlite"}
    if PG:
        pg = load("cost_pg", ROOT / "tests/intake/pg_native.py")
        with pg.cluster(os.environ["D2_PG_NATIVE"]) as (cfg, data):
            inst, owner, member, base = setup(BIN, pg.PgIntake, cfg)
            try:
                results["locked"] = measure_locked(BIN, inst, member, base, cfg)
                results["concurrent"] = measure_concurrent(BIN, inst, owner, member, base)
            finally:
                inst.doCleanups()
    else:
        base_mod = load("cost_base", ROOT / "tests/intake/test_native.py")
        inst, owner, member, base = setup(BIN, base_mod.Intake, None)
        try:
            results["locked"] = measure_locked(BIN, inst, member, base, None)
            results["concurrent"] = measure_concurrent(BIN, inst, owner, member, base)
        finally:
            inst.doCleanups()
    print(json.dumps(results, sort_keys=True))

if __name__ == "__main__":
    main()
