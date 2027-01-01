#!/usr/bin/env python3
"""Measure idle cost and ordinary-request latency with the full Board SSE
pool (8) plus the full live web stream pool (16). SQLite and isolated PG.

Reports RSS, CPU over an idle window, DB connections/fds held, and ordinary
GET/write latency before and with every stream slot open, plus /health/live,
/health/ready and an ordinary write while full.
"""
import argparse, contextlib, importlib.util, json, os, pathlib, sys, time
from types import SimpleNamespace

repo = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / "tests/perf"))
sys.path.insert(0, str(repo / "tests/coordinator"))
import bench

spec = importlib.util.spec_from_file_location("events_sse_native", pathlib.Path(__file__).with_name("test_events_sse_native.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

SSE_TOTAL = mod.SSE_TOTAL
SSE_PER_USER = mod.SSE_PER_USER
WEB_PER_USER = 8


def proc_rss_kib(pid):
    rss = hwm = 0
    try:
        for line in pathlib.Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"): rss = int(line.split()[1])
            if line.startswith("VmHWM:"): hwm = int(line.split()[1])
    except OSError:
        pass
    return {"rss_kib": rss, "hwm_kib": hwm}


def proc_cpu_ms(pid):
    try:
        raw = pathlib.Path(f"/proc/{pid}/stat").read_text()
        rest = raw[raw.rindex(")") + 2:].split()
        utime, stime = int(rest[11]), int(rest[12])
        hz = os.sysconf("SC_CLK_TCK")
        return (utime + stime) * 1000.0 / hz
    except Exception:
        return 0.0


def db_fds(pid, backend, sql_query, db_path=None):
    if backend == "postgres":
        return int(sql_query("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()")[0][0])
    fds = []
    try:
        for entry in pathlib.Path(f"/proc/{pid}/fd").iterdir():
            try:
                target = os.readlink(entry)
            except OSError:
                continue
            if "board.sqlite3" in target:
                fds.append(entry.name)
    except OSError:
        pass
    return len(fds)


def sample_connections(pid, backend, sql_query, seconds=2.0):
    samples = []
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        samples.append(db_fds(pid, backend, sql_query))
        time.sleep(0.02)
    return {"samples": len(samples), "max": max(samples or [0]), "nonzero": sum(1 for x in samples if x), "values": samples[:20]}


def latency_ms(port, route, cookie, count=30, method="GET", body=None):
    vals = []
    for i in range(count):
        t0 = time.perf_counter()
        headers = {"Cookie": cookie}
        if method == "GET":
            st, raw, _ = bench.request(port, route, "GET", None, headers, 30)
        else:
            headers.update({"Origin": f"http://127.0.0.1:{port}", "X-Board-CSRF": "", "Content-Type": "application/json"})
            st, raw, _ = bench.request(port, route, method, json.dumps(body(i)).encode(), headers, 30)
        ms = (time.perf_counter() - t0) * 1000.0
        assert st in (200, 201), (route, method, st, raw[:200])
        vals.append(ms)
    vals.sort()
    n = len(vals)
    def pct(p): return vals[min(n - 1, int(round((n - 1) * p)))]
    return {"count": n, "mean_ms": round(sum(vals) / n, 3), "p50_ms": round(pct(0.5), 3),
            "p95_ms": round(pct(0.95), 3), "max_ms": round(vals[-1], 3)}


def write_latency(owner, base, prefix, count=20):
    vals = []
    for i in range(count):
        t0 = time.perf_counter()
        status, raw, _ = bench.request(
            owner.port, base + "/messages", "POST",
            json.dumps({"channel": "general", "text": f"{prefix} {i}", "id": f"{prefix}-{i}"}).encode(),
            {**owner.headers(True), "Content-Type": "application/json"}, 30)
        ms = (time.perf_counter() - t0) * 1000.0
        assert status in (200, 201), (prefix, status, raw[:160])
        vals.append(ms)
    vals.sort(); n = len(vals)
    return {"count": n, "mean_ms": round(sum(vals) / n, 3),
            "p50_ms": round(vals[n // 2], 3),
            "p95_ms": round(vals[min(n - 1, int(round((n - 1) * 0.95)))], 3),
            "max_ms": round(vals[-1], 3)}


def run_backend(binary, venv, revision, scratch, pg_native, backend, report):
    tag = "postgres" if backend == "postgres" else "sqlite"
    with mod.setup_backend(binary, venv, revision, scratch, pg_native, backend,
                           stream_max_seconds=280, stream_idle_seconds=60, request_timeout_seconds=30) as (port, origin, proof, sql_exec, sql_query, proc):
        owner = bench.Browser(port)
        base, _ = owner.login(proof, 60)
        ws = mod.owner_ws(base)
        owner_cookie = mod.cookie_of(owner)
        owner.json_call(base + "/channels", "POST", {"path": "general"})
        inv = mod.invitation(owner, base, ws, "member@example.invalid")
        member, member_base = mod.login_invite(port, ws, inv, "member")
        assert member_base == base
        member_cookie = mod.cookie_of(member)
        owner.json_call(base + "/messages", "POST", {"channel": "general", "text": "seed", "id": "cap-seed"})
        time.sleep(0.3)

        before_rss = proc_rss_kib(proc.pid)
        before_conns = sample_connections(proc.pid, backend, sql_query, 1.0)
        before_get = latency_ms(port, base + "/channels", owner_cookie, 30)
        before_write = write_latency(owner, base, "cap-before", 20)
        c0 = proc_cpu_ms(proc.pid)
        time.sleep(5.0)
        before_cpu = proc_cpu_ms(proc.pid) - c0

        sse_tabs = []
        web_tabs = []
        try:
            for user_idx, cookie in enumerate((owner_cookie, member_cookie)):
                for i in range(SSE_PER_USER):
                    head = json.loads(mod.request(port, base + "/events?wait=0", headers={"Cookie": cookie})[1])["cursor"]
                    s = mod.Sse(port, base + "/events?after=" + mod.quote(head), cookie)
                    assert s.status == 200, ("sse", user_idx, i, s.status, s.body[:120])
                    mod.first_frames(s, f"cap sse {user_idx}/{i}")
                    s.frame(timeout=5)
                    sse_tabs.append(s)
            for user_idx, cookie in enumerate((owner_cookie, member_cookie)):
                for i in range(WEB_PER_USER):
                    s = mod.Sse(port, base + "/events/stream", cookie)
                    assert s.status == 200, ("web", user_idx, i, s.status, s.body[:120])
                    web_tabs.append(s)
            assert len(sse_tabs) == SSE_TOTAL and len(web_tabs) == 16
            time.sleep(0.3)
            mid_rss = proc_rss_kib(proc.pid)
            mid_conns = sample_connections(proc.pid, backend, sql_query, 1.0)
            # 24 waiting streams must not hold a DB connection each; only the
            # short pump revalidation tick may open a connection.
            assert mid_conns["max"] <= 8, ("per-stream DB connection held", mid_conns, len(sse_tabs) + len(web_tabs))
            mid_get = latency_ms(port, base + "/channels", owner_cookie, 30)
            health = {}
            for h in ("/health/live", "/health/ready"):
                st, raw, _ = mod.request(port, h)
                assert st == 200, (h, st, raw[:120])
                health[h] = st
            mid_write = write_latency(owner, base, "cap-mid", 20)
            c1 = proc_cpu_ms(proc.pid)
            time.sleep(5.0)
            mid_cpu = proc_cpu_ms(proc.pid) - c1
            result = {
                "backend": backend,
                "streams": {"sse": len(sse_tabs), "web": len(web_tabs)},
                "rss_kib": {"before": before_rss, "with_streams": mid_rss},
                "cpu_ms_over_5s": {"before": round(before_cpu, 3), "with_streams": round(mid_cpu, 3)},
                "db_connections": {"before": before_conns, "with_streams": mid_conns},
                "latency_get_channels_ms": {"before": before_get, "with_streams": mid_get},
                "latency_write_message_ms": {"before": before_write, "with_streams": mid_write},
                "health": health,
                "ordinary_write_mean_ms": mid_write["mean_ms"],
            }
            report["backends"].append(result)
            print(f"CAPACITY {tag} rss_kib={before_rss['rss_kib']}->{mid_rss['rss_kib']} "
                  f"cpu_5s_ms={before_cpu:.1f}->{mid_cpu:.1f} "
                  f"db_conn/fd_max={mid_conns['max']} nonzero_samples={mid_conns['nonzero']}/{mid_conns['samples']} "
                  f"get_ms_mean={before_get['mean_ms']}->{mid_get['mean_ms']} p95={before_get['p95_ms']}->{mid_get['p95_ms']} "
                  f"write_ms_mean={before_write['mean_ms']}->{mid_write['mean_ms']} p95={before_write['p95_ms']}->{mid_write['p95_ms']} "
                  f"health={health} writes={mid_write['count']}")
        finally:
            for s in sse_tabs:
                s.close()
            for s in web_tabs:
                s.close()
    assert proc.returncode == 0, f"server did not stop cleanly: {proc.returncode}"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--binary", required=True, type=pathlib.Path)
    p.add_argument("--venv", required=True, type=pathlib.Path)
    p.add_argument("--revision", required=True)
    p.add_argument("--scratch", required=True, type=pathlib.Path)
    p.add_argument("--pg-native", type=pathlib.Path)
    p.add_argument("--backend", choices=["sqlite", "postgres", "both"], default="sqlite")
    p.add_argument("--report", type=pathlib.Path)
    a = p.parse_args()
    a.binary = a.binary.resolve(); a.venv = a.venv.resolve(); a.scratch = a.scratch.resolve()
    if a.backend in ("postgres", "both"):
        assert a.pg_native, "--pg-native is required for postgres"
        a.pg_native = a.pg_native.resolve()
    os.umask(0o077); a.scratch.mkdir(parents=True, exist_ok=True)
    report = {"binary": str(a.binary), "revision": a.revision, "backends": []}
    for backend in (["sqlite", "postgres"] if a.backend == "both" else [a.backend]):
        run_backend(a.binary, a.venv, a.revision, a.scratch, a.pg_native, backend, report)
    if a.report:
        a.report.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
