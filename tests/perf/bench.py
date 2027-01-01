#!/usr/bin/env python3
"""Disposable loopback Board performance measurements (Linux, stdlib only).

Never target a supplied URL or an existing database; launch an isolated binary.
No production credentials, cookies, request bodies or arbitrary process args in
reports. All measurements are labelled by mode; fixture results are not Board
product throughput. Run on a quiet machine for comparable release measurements.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import contextlib
import errno
import fcntl
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import platform
import resource
import re
import secrets
import shutil
import signal
import socket
import sqlite3
import statistics
import subprocess
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit

HZ = os.sysconf("SC_CLK_TCK")
PAGE_KIB = os.sysconf("SC_PAGE_SIZE") // 1024
POLL_S = .02


def percentile(values, p):
    """Nearest-rank quantile; report n alongside (small n makes p99 noisy)."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * p) - 1)] if ordered else None


def distribution(values):
    return {"n": len(values), "min": min(values, default=None),
            "p50": percentile(values, .50), "p95": percentile(values, .95),
            "p99": percentile(values, .99), "max": max(values, default=None)}


def read_text(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def machine():
    model = next((line.split(":", 1)[1].strip() for line in
                  (read_text("/proc/cpuinfo") or "").splitlines()
                  if line.startswith("model name")), None)
    mem = dict(line.split(":", 1) for line in
               (read_text("/proc/meminfo") or "").splitlines() if ":" in line)
    return {"system": platform.system(), "kernel": platform.release(),
            "architecture": platform.machine(), "cpu_model": model,
            "logical_cpus_available": len(os.sched_getaffinity(0)),
            "memory_total": mem.get("MemTotal", "").strip(),
            "memory_available_at_start": mem.get("MemAvailable", "").strip(),
            "load_average_at_start": os.getloadavg(),
            "proc_clock_ticks_per_sec": HZ, "page_kib": PAGE_KIB,
            "cgroup_cpu_max": read_text("/sys/fs/cgroup/cpu.max"),
            "cgroup_memory_max": read_text("/sys/fs/cgroup/memory.max"),
            "cgroup_cpu_quota_v1": read_text("/sys/fs/cgroup/cpu/cpu.cfs_quota_us"),
            "cgroup_cpu_period_v1": read_text("/sys/fs/cgroup/cpu/cpu.cfs_period_us"),
            "cgroup_memory_limit_v1": read_text("/sys/fs/cgroup/memory/memory.limit_in_bytes")}


def proc_stats(pid):
    """Only aggregate numeric process stats; never read cmdline or environment."""
    raw = read_text(f"/proc/{pid}/stat")
    if raw is None:
        return None
    try:
        # comm is parenthesized and may contain spaces/parentheses.
        parts = raw[raw.rfind(")") + 2:].split()
        # offsets are field number minus 3 (state is field 3)
        return {"pid": pid, "ppid": int(parts[1]), "pgid": int(parts[2]),
                "sid": int(parts[3]), "ticks": sum(map(int, parts[11:15])),
                "start": int(parts[19]), "rss": int(parts[21])*PAGE_KIB}
    except (ValueError, IndexError):
        return None


def pss(pid):
    raw = read_text(f"/proc/{pid}/smaps_rollup")
    if raw:
        for line in raw.splitlines():
            if line.startswith("Pss:"):
                return int(line.split()[1])
    return None


class Monitor:
    """Process group + descendant closure; helper CPU from reaped child ticks.

    RSS is sum (shared pages double-counted), PSS apportions shared pages.
    Samples can miss short-lived helpers; peaks are sampled lower bounds.
    CPU ticks sum own + reaped-child ticks over live tree, avoiding double
    counting child own ticks until reaped by the parent.
    """
    def __init__(self, process, interval=.10):
        self.p = process
        self.interval = interval
        self.rows = []
        self.end = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def sample(self):
        stats = []
        for proc in os.scandir("/proc"):
            if proc.name.isdecimal():
                row = proc_stats(int(proc.name))
                if row is not None:
                    stats.append(row)
        ids = {x["pid"] for x in stats
               if x["pid"] == self.p.pid or x["pgid"] == self.p.pid or x["sid"] == self.p.pid}
        while True:
            expanded = ids | {x["pid"] for x in stats if x["ppid"] in ids}
            if expanded == ids:
                break
            ids = expanded
        tree = [x for x in stats if x["pid"] in ids]
        if not tree:
            return
        values = [pss(x["pid"]) for x in tree]
        root = next((x for x in tree if x["pid"] == self.p.pid), None)
        self.rows.append({"t": time.monotonic(),
                          "root_rss_kib": root["rss"] if root else None,
                          "root_pss_kib": values[tree.index(root)] if root else None,
                          "tree_rss_kib": sum(x["rss"] for x in tree),
                          "tree_pss_kib": sum(values) if all(x is not None for x in values) else None,
                          "tree_processes": len(tree),
                          "cpu_ticks": sum(x["ticks"] for x in tree),
                          "helper_processes": len(tree) - int(root is not None)})

    def _loop(self):
        while not self.end.is_set():
            self.sample()
            self.end.wait(self.interval)

    def stop(self):
        self.end.set()
        self.thread.join(timeout=3)

    def summary(self, start, end):
        rows = [r for r in self.rows if start <= r["t"] <= end]
        ret = {"duration_s": round(end-start, 3), "samples": len(rows),
               "sampling_interval_s": self.interval}
        for key in ("root_rss_kib", "root_pss_kib", "tree_rss_kib", "tree_pss_kib",
                    "tree_processes", "helper_processes"):
            vals = [r[key] for r in rows if r[key] is not None]
            ret[key] = {"last": vals[-1] if vals else None,
                        "median": statistics.median(vals) if vals else None,
                        "peak": max(vals, default=None)}
        # For short phases with <2 samples there is no measured CPU rate.
        if len(rows) >= 2 and rows[-1]["cpu_ticks"] >= rows[0]["cpu_ticks"]:
            elapsed = rows[-1]["t"]-rows[0]["t"]
            cpu_s = (rows[-1]["cpu_ticks"]-rows[0]["cpu_ticks"])/HZ
            ret.update(cpu_seconds=round(cpu_s, 4),
                       cpu_core_percent=round(100*cpu_s/elapsed, 3) if elapsed else None)
        else:
            ret.update(cpu_seconds=None, cpu_core_percent=None)
        return ret


PORT_RESERVATION_START = 10000
PORT_RESERVATION_SIZE = 9000
_RESERVED_PORT_FDS: list[int] = []


def _reserved_free_port(directory: str) -> int:
    reservation_dir = Path(directory)
    reservation_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(reservation_dir, 0o700)
    with (reservation_dir / ".alloc.lock").open("a+") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            next_path = reservation_dir / "next"
            try:
                cursor = int(next_path.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                cursor = 0
            for offset in range(PORT_RESERVATION_SIZE):
                port = PORT_RESERVATION_START + ((cursor + offset) % PORT_RESERVATION_SIZE)
                port_lock_path = reservation_dir / f"port-{port}.lock"
                fd = os.open(port_lock_path, os.O_CREAT | os.O_RDWR, 0o600)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    os.close(fd)
                    continue
                try:
                    with socket.socket() as probe:
                        probe.bind(("127.0.0.1", port))
                except OSError:
                    os.close(fd)
                    continue
                _RESERVED_PORT_FDS.append(fd)
                next_path.write_text(str(port + 1) + "\n", encoding="utf-8")
                return port
            raise RuntimeError(
                f"no free reserved loopback port in {PORT_RESERVATION_START}-"
                f"{PORT_RESERVATION_START + PORT_RESERVATION_SIZE - 1}"
            )
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def free_port():
    reservation_dir = os.environ.get("PLASMA_PORT_RESERVATION_DIR")
    if reservation_dir:
        return _reserved_free_port(reservation_dir)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def request(port, route, method="GET", body=None, headers=None, timeout=30):
    """Fresh HTTP connection each request; intentionally includes TCP setup."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(method, route, body, headers or {})
        response = conn.getresponse()
        return response.status, response.read(100*1024*1024+1), response.getheaders()
    finally:
        conn.close()


def phase_sleep(monitor, seconds):
    start = time.monotonic()
    time.sleep(seconds)
    return monitor.summary(start, time.monotonic())


SAFE_STDERR_CODE = re.compile(r"^[a-z][a-z0-9]*: [A-Z0-9_]+$")


class ServerStartupError(RuntimeError):
    """Startup failure with only a redacted class and fixed product code.

    Raw server logs stay in the private temporary file and are never included.
    """

    def __init__(self, message, *, status=None, codes=(), port_state="none",
                 error_class="unknown", confirmed_address_in_use=False):
        super().__init__(message)
        self.status = status
        self.codes = tuple(codes)
        self.port_state = port_state
        self.error_class = error_class
        self.confirmed_address_in_use = confirmed_address_in_use


def _safe_error_codes(logs):
    """Read only fixed product error codes (never paths, URLs or secrets)."""
    try:
        logs.flush()
        logs.seek(0)
        text = logs.read(65_536).decode("utf-8", "replace")
    except OSError:
        return []
    codes = []
    for line in text.splitlines():
        code = line.strip()
        if SAFE_STDERR_CODE.match(code) and code not in codes:
            codes.append(code)
    return codes


def _port_busy(port):
    """True only when binding the loopback port currently fails EADDRINUSE."""
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", int(port)))
            return False
        except OSError as exc:
            return exc.errno == errno.EADDRINUSE


def _startup_error(status, logs, port):
    codes = _safe_error_codes(logs)
    busy = _port_busy(port) if port is not None else None
    port_state = "none" if busy is None else ("in_use" if busy else "free")
    # Occupied-port serve exits 70 and prints only the generic STARTUP_FAILED
    # code; require both that exact code and current EADDRINUSE to retry.
    confirmed = (status == 70 and "serve: STARTUP_FAILED" in codes and busy is True)
    label = [f"exit_{status}"]
    label.extend(c.replace(": ", ":") for c in codes)
    if busy is not None:
        label.append("port_" + port_state)
    error_class = "+".join(label)
    return ServerStartupError(
        f"server exited before readiness (status {status}; class={error_class})",
        status=status, codes=codes, port_state=port_state,
        error_class=error_class, confirmed_address_in_use=confirmed)


@contextlib.contextmanager
def process(argv, cwd, env, port=None, startup_timeout=45, grace=10, interval=.1):
    """Only kill our own new process group; never touch any existing process."""
    with tempfile.TemporaryFile() as logs:
        try:
            os.fchmod(logs.fileno(), 0o600)
        except OSError:
            pass
        started = time.monotonic()
        p = subprocess.Popen([str(s) for s in argv], cwd=cwd, env=env,
                             stdin=subprocess.DEVNULL, stdout=logs, stderr=logs,
                             start_new_session=True)
        monitor = Monitor(p, interval)
        try:
            if port is not None:
                while True:
                    if p.poll() is not None:
                        raise _startup_error(p.returncode, logs, port)
                    if time.monotonic()-started > startup_timeout:
                        raise RuntimeError("server readiness timeout")
                    try:
                        status, _, _ = request(port, "/health/ready", timeout=.25)
                        if status == 200:
                            break
                    except (OSError, http.client.HTTPException):
                        pass
                    time.sleep(POLL_S)
            ready = time.monotonic()
            yield p, monitor, started, ready
        finally:
            monitor.stop()
            if p.poll() is None:
                try: os.killpg(p.pid, signal.SIGTERM)
                except ProcessLookupError: pass
                try:
                    p.wait(timeout=grace)
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGKILL)
                    p.wait(timeout=5)


@contextlib.contextmanager
def serve(binary, cwd, env, port, startup_timeout=60, grace=25,
          max_attempts=3, interval=.1):
    """Start serve, retrying a fresh port ONLY on confirmed EADDRINUSE.

    Yields (proc, monitor, started, ready, port, origin). On retry the child
    env and yielded origin are updated; callers must use the yielded port and
    origin for all requests after entering the context.
    """
    child_env = dict(env)
    attempt = 0
    reserved_ports = bool(os.environ.get("PLASMA_PORT_RESERVATION_DIR"))
    while True:
        attempt += 1
        origin = f"http://127.0.0.1:{port}"
        child_env["BOARD_PORT"] = str(port)
        if "BOARD_PUBLIC_URL" in child_env:
            child_env["BOARD_PUBLIC_URL"] = origin
        entered = False
        try:
            with process([binary, "serve"], cwd, child_env, port,
                         startup_timeout, grace=grace, interval=interval) as started_proc:
                entered = True
                yield (*started_proc, port, origin)
            return
        except ServerStartupError as exc:
            if (reserved_ports or entered or not exc.confirmed_address_in_use
                    or attempt >= max_attempts):
                raise
            port = free_port()


def execute(port, spec, total, concurrency, timeout):
    """Closed-loop fixed count; no retry or omission. Success and all-attempt
    latencies reported separately, including errors and timeouts."""
    jobs = iter(range(total))
    lock = threading.Lock()
    barrier = threading.Barrier(concurrency+1)
    def worker():
        readings = []
        barrier.wait()
        while True:
            with lock:
                i = next(jobs, None)
            if i is None:
                return readings
            method, route, body, headers, expect = spec(i)
            start = time.perf_counter_ns()
            status = None
            try:
                status, data, _ = request(port, route, method, body, headers, timeout)
                error = None if expect(status, data) else f"unexpected_http_{status}"
                count = len(data)
            except (TimeoutError, socket.timeout):
                error, count, status = "timeout", 0, None
            except (OSError, http.client.HTTPException):
                error, count, status = "transport_error", 0, None
            except (ValueError, KeyError, TypeError):
                error, count = "response_validation_error", 0
            readings.append(((time.perf_counter_ns()-start)/1e6, error, count, status))
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(worker) for _ in range(concurrency)]
        begin = time.monotonic()
        barrier.wait()
        samples = [v for f in futures for v in f.result()]
        end = time.monotonic()
    successes = [r for r in samples if r[1] is None]
    elapsed = end-begin
    return {"attempts": len(samples), "successes":len(successes),
            "errors":dict(collections.Counter(r[1] for r in samples if r[1] is not None)),
            "status_counts":dict(collections.Counter(str(r[3]) for r in samples)),
            "concurrency":concurrency, "elapsed_s":elapsed,
            "attempts_per_s":len(samples)/elapsed,
            "successful_requests_per_s":len(successes)/elapsed,
            "all_attempt_latency_ms":distribution([r[0] for r in samples]),
            "success_latency_ms":distribution([r[0] for r in successes]),
            "response_bytes":sum(r[2] for r in samples)}, begin, end


def transport(args, report):
    report["product_coverage"] = "transport-only R2 fixture; no auth/domain/DB/storage"
    report["fixture_limits"] = {"max_connections":8, "max_operations":4,
                                "body_bytes":1024, "request_ms":1000,
                                "worker_count":1, "BLOOD_WORKERS":8}
    report["trials"] = []
    for trial in range(args.trials):
        with tempfile.TemporaryDirectory(prefix="board-perf-transport-", dir=args.scratch_dir) as raw:
            root = Path(raw)
            dep = root/"ready"; dep.write_text("ok")
            port = free_port()
            env = {"PATH":os.environ.get("PATH","/usr/bin:/bin"),"BLOOD_WORKERS":"8",
                   "HOME":str(root)}
            with process([args.binary, str(port), dep],root,env,port,interval=args.sample_interval) as (p, monitor, begin, ready):
                row = {"trial":trial+1,"load_average":os.getloadavg(),"startup_to_ready_ms":(ready-begin)*1000,
                       "startup_resources":monitor.summary(begin,ready),
                       "idle_resources":phase_sleep(monitor,args.idle_seconds),"workloads":[]}
                def ping(_): return "GET","/ping",None,{},lambda s,b:s==200 and b==b"pong"
                payload=b"x"*256
                def echo(_): return "POST","/echo",payload,{},lambda s,b:s==200 and b==payload
                for name, spec in [("ping",ping),("echo_256B",echo)]:
                    for c in args.concurrency:
                        execute(port,spec,min(30,args.requests),c,args.timeout)
                        metrics,start,end=execute(port,spec,args.requests,c,args.timeout)
                        metrics.update(workload=name,load_resources=monitor.summary(start,end),
                                       recovery_resources=phase_sleep(monitor,args.recovery_seconds))
                        row["workloads"].append(metrics)
                report["trials"].append(row)
                print(f"transport trial {trial+1}/{args.trials} complete",flush=True)


def migrate(args, report):
    report["product_coverage"]="actual Board migrate CLI, SQLite; not a running service"
    report["trials"]=[]
    for trial in range(args.trials):
        with tempfile.TemporaryDirectory(prefix="board-perf-migrate-", dir=args.scratch_dir) as raw:
            root=Path(raw); data=root/"data"
            row={"trial":trial+1,"runs":[]}
            for kind,mode in [("clean_install","auto"),("existing_check","check"),("existing_auto","auto")]:
                env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":str(root),
                     "LD_LIBRARY_PATH":os.environ.get("LD_LIBRARY_PATH",""),
                     "BOARD_DATA_DIR":str(data),"BOARD_MIGRATIONS":mode,
                     "BOARD_DB_DRIVER":"sqlite"}
                previous=resource.getrusage(resource.RUSAGE_CHILDREN)
                with process([args.binary,"migrate"],root,env,interval=min(.01,args.sample_interval)) as (p, monitor, start, _):
                    rc=p.wait(timeout=args.startup_timeout)
                    end=time.monotonic()
                    usage=resource.getrusage(resource.RUSAGE_CHILDREN)
                    result={"operation":kind,"exit_code":rc,"elapsed_ms":(end-start)*1000,
                            "child_cpu_seconds":usage.ru_utime+usage.ru_stime-previous.ru_utime-previous.ru_stime,
                            "resources":monitor.summary(start,end)}
                    row["runs"].append(result)
                if rc != 0:
                    raise RuntimeError(f"migrate {kind} exited {rc}; not a migration-capable binary")
                db=data/"board.sqlite3"
                with sqlite3.connect(db) as con:
                    version=con.execute("SELECT version,driver FROM schema_migrations").fetchall()
                    if not version or version[-1][1]!="sqlite":
                        raise RuntimeError("unexpected migration history")
                    result["schema_versions"]=version
                    if kind=="clean_install":
                        # Only a synthetic row through a separate fixture connection.
                        con.execute("INSERT INTO workspaces(workspace_id,slug,display_name,created_ms) VALUES('fixture-w','fixture','Fixture',1)")
                    elif con.execute("SELECT count(*) FROM workspaces WHERE workspace_id='fixture-w'").fetchone()[0]!=1:
                        raise RuntimeError("persisted fixture row not retained")
                result["db_bytes"]=db.stat().st_size
            report["trials"].append(row)
            print(f"migration trial {trial+1}/{args.trials} complete",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["transport","migration","board"])
    parser.add_argument("--binary",required=True,type=lambda p:Path(p).resolve(strict=True))
    parser.add_argument("--revision",required=True,help="exact source SHA associated with binary")
    parser.add_argument("--out",required=True,type=Path,help="new JSON report path")
    parser.add_argument("--build-command",default="not recorded",
                        choices=["not recorded","blood --frozen build","blood --frozen build --dev --opt 0 --lto off"],
                        help="recorded build invocation; fixed allowed labels only, never executed")
    parser.add_argument("--trials",type=int,default=3)
    parser.add_argument("--requests",type=int,default=300)
    parser.add_argument("--concurrency",type=int,nargs="+",default=[1,4,8])
    parser.add_argument("--idle-seconds",type=float,default=3)
    parser.add_argument("--recovery-seconds",type=float,default=1.5)
    parser.add_argument("--sample-interval",type=float,default=.1)
    parser.add_argument("--timeout",type=float,default=5)
    parser.add_argument("--startup-timeout",type=float,default=60)
    parser.add_argument("--scratch-dir",type=lambda p:Path(p).resolve(strict=True),default=None,
                        help="existing private disk directory for disposable data")
    parser.add_argument("--fixture-venv",type=lambda p:Path(p).resolve(strict=True),
                        help="already provisioned Python venv with pinned A1 fixture dependencies")
    parser.add_argument("--fixture-repo",type=lambda p:Path(p).resolve(strict=True),
                        default=Path(__file__).resolve().parents[2],
                        help="Board checkout at binary revision, source of A1/A2 signed fixture")
    parser.add_argument("--channels",type=int,default=4)
    parser.add_argument("--threads",type=int,default=100)
    parser.add_argument("--replies",type=int,default=4)
    args=parser.parse_args()
    if not (1<=args.trials<=10 and 1<=args.requests<=10000 and args.concurrency and len(set(args.concurrency))==len(args.concurrency) and
            all(1<=n<=min(8 if args.mode=="transport" else 16,args.requests) for n in args.concurrency)
            and .01<=args.sample_interval<=1 and 0<=args.recovery_seconds<=30
            and 1<=args.idle_seconds<=60 and .1<=args.timeout<=180 and 1<=args.startup_timeout<=180
            and 1<=args.channels<=100 and 1<=args.threads<=1000 and 0<=args.replies<=20):
        parser.error("bounded measurement arguments exceeded")
    if not re.fullmatch(r"[a-fA-F0-9]{40}",args.revision):
        parser.error("--revision must be a full Git commit SHA") 
    if args.mode=="board" and (args.fixture_venv is None or args.scratch_dir is None):
        parser.error("board mode requires --fixture-venv and a private disk --scratch-dir")
    if args.out.exists():
        parser.error("refusing overwrite of report")
    if platform.system()!="Linux":
        parser.error("Linux /proc sampling is required")
    os.umask(0o077)
    report={"schema":1,"mode":args.mode,"revision":args.revision,
            "binary_sha256":digest(args.binary),"binary_bytes":args.binary.stat().st_size,
            "harness_sha256":digest(Path(__file__).resolve()),
            "build_command":args.build_command,
            "time_utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),
            "machine":machine(),"settings":{"trials":args.trials,"requests":args.requests,
            "concurrency":args.concurrency,"idle_seconds":args.idle_seconds,
            "recovery_seconds":args.recovery_seconds,"sample_interval":args.sample_interval,
            "http_fresh_connection":True,"timeout_seconds":args.timeout},
            "result":"incomplete"}
    try:
        if args.mode=="transport":transport(args,report)
        elif args.mode=="migration":migrate(args,report)
        else:board(args,report)
        report["result"]="complete"
        report["workload_errors_total"]=sum(w["attempts"]-w["successes"]
            for t in report.get("trials",[]) for w in t.get("workloads",[]))
    finally:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(json.dumps(report,indent=2)+"\n")
    print(f"report written: {args.out}")


def create_fixture_provider(args, root):
    """Private test installation only. Preserve A1 verifier/token handling,
    replacing only Google HTTPS transport with the established signed A2 fixture.
    No symlink in the copied bundle; A0 still verifies complete installation.
    For readiness, fixture JWKS uses a one-off public test key, generated before
    startup so RSA generation does not distort timed readiness or idle CPU.
    """
    repo=args.fixture_repo
    google=root/"google"; google.mkdir(parents=True)
    source=args.fixture_venv
    dest=google/"venv"
    shutil.copytree(source,dest,symlinks=False,
                    ignore=lambda path,names: ["lib64"] if Path(path)==source and "lib64" in names else [])
    python=dest/"bin/python"
    key_command="import json;from joserfc.jwk import RSAKey;print(json.dumps(RSAKey.generate_key(2048,parameters={'kid':'perf-ready-key'}).as_dict(private=False)))"
    r=subprocess.run([python,"-I","-c",key_command],capture_output=True,timeout=30,check=True)
    ready_key=json.loads(r.stdout)
    (google/"ready-jwk.json").write_text(json.dumps(ready_key))
    def source_file(path):
        result=subprocess.run(["git","-C",str(repo),"show",args.revision+":"+path],
                              capture_output=True,timeout=10)
        if result.returncode:
            raise RuntimeError("fixture source unavailable at exact binary revision")
        return result.stdout
    (google/"provider.py").write_bytes(source_file("src/auth/google/helper.py"))
    fixture=source_file("tests/a2/helper_fixture.py").decode()
    old='        if (method, url) == ("GET", self.jwks) and self.key is not None:\n            return {"keys": [self.key.as_dict(private=False)]}'
    new='        if (method, url) == ("GET", self.jwks):\n            if self.key is not None:\n                return {"keys": [self.key.as_dict(private=False)]}\n            return {"keys": [json.loads((root / "ready-jwk.json").read_text())]}'
    if fixture.count(old)!=1:
        raise RuntimeError("A2 signed fixture transport shape changed; review adapter")
    (google/"helper.py").write_text(fixture.replace(old,new))
    # Fail closed if copied source has unsafe modes or unexpected filesystem nodes.
    for path in [root,*root.rglob("*")]:
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise RuntimeError("invalid fixture bundle node")
        if path.stat().st_mode & 0o6022:
            raise RuntimeError("unsafe fixture bundle permissions")
    return {"a1_provider_sha256":digest(google/"provider.py"),
            "signed_fixture_helper_sha256":digest(google/"helper.py"),
            "fixture_python_version":subprocess.check_output([python,"--version"],text=True,timeout=5).strip(),
            "fixture_python_packages":json.loads(subprocess.check_output([python,"-I","-c","import json,importlib.metadata as m;print(json.dumps({n:m.version(n) for n in ('joserfc','cryptography','requests','certifi')}))"],text=True,timeout=10))}


def operator(binary, action, root, env, timeout):
    with subprocess.Popen([str(binary),action],cwd=root,env=env,stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True) as p:
        try:
            stdout,_=p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            p.wait(timeout=5)
            raise RuntimeError(f"Board operator command {action} timed out") from None
        if p.returncode:
            raise RuntimeError(f"Board operator command {action} failed (status {p.returncode})")
        return stdout



def dcr_register(browser, name, redirect, scopes):
    """Actual OAuth DCR at the disposable listener; never pre-create actors."""
    status,raw,_=request(browser.port,"/oauth/register","POST",json.dumps({
        "client_name":name,"redirect_uris":[redirect],"grant_types":["authorization_code","refresh_token"],
        "response_types":["code"],"token_endpoint_auth_method":"none","scope":" ".join(scopes)
    }).encode(),{"Content-Type":"application/json"},30)
    assert status==201, ("DCR registration",status)
    data=json.loads(raw)
    assert data["client_id"].startswith("dcr1-") and data["token_endpoint_auth_method"]=="none"
    assert set(data["scope"].split())==set(scopes) and data["redirect_uris"]==[redirect]
    return data["client_id"]


def dcr_enroll(browser, client, redirect, scopes, channels=None, choice="0"):
    """First owner consent with PKCE and an explicit per-pattern verb mask."""
    if channels is None:
        cap=0
        for scope in scopes:
            if scope in ("board:read","task:read","actor:read","inbox:read","inbox:write","events:read"):cap|=1
            if scope in ("message:write","attachment:write","task:manage"):cap|=2
            if scope=="interaction:write":cap|=1|4|8
            if scope in ("task:work","task:manage"):cap|=1|8
        channels=f"e0:{cap}"
    import base64
    from html.parser import HTMLParser
    class Review(HTMLParser):
        def __init__(self):super().__init__();self.review=None
        def handle_starttag(self,tag,attrs):
            a=dict(attrs)
            if tag=="input" and a.get("name")=="review":self.review=a.get("value")
    verifier=secrets.token_urlsafe(48)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    q={"response_type":"code","client_id":client,"redirect_uri":redirect,"scope":" ".join(scopes),
       "state":secrets.token_urlsafe(24),"resource":browser.origin+"/mcp","code_challenge":challenge,"code_challenge_method":"S256"}
    status,raw,_=browser.call("/oauth/authorize?"+urlencode(q));page=Review();page.feed(raw.decode())
    assert status==200 and page.review, ("DCR consent review", status)
    headers=browser.headers();headers.update({"Content-Type":"application/x-www-form-urlencoded","Origin":browser.origin})
    values={"review":page.review,"query":urlencode(q),"choice":choice,"decision":"approve",
            "csrf":browser.csrf,"confirm":"yes","channels":channels}
    status,_,headers=request(browser.port,"/oauth/authorize","POST",urlencode(values).encode(),headers,30)
    assert status==303, ("DCR consent approval",status)
    loc=urlsplit(dict((k.lower(),v) for k,v in headers)["location"])
    expected=urlsplit(redirect);back=parse_qs(loc.query)
    assert (loc.scheme,loc.netloc,loc.path)==(expected.scheme,expected.netloc,expected.path)
    assert back["state"]==[q["state"]] and back["iss"]==[browser.origin]
    return q,verifier,back["code"][0]


def dcr_actor_grant(browser, workspace, client):
    """Independently read the resulting client and active grant via owner API."""
    data=browser.json_call("/api/grants/manage/"+workspace)
    actor=next(c["actorId"] for c in data["clients"] if c["clientId"]==client and c["active"])
    grant=next(g["grantId"] for g in data["grants"] if g["actorId"]==actor and g["state"]=="active")
    return actor,grant

class Browser:
    """Single synthetic user via the live H2 HTTP login flow, no cookie output."""
    def __init__(self, port):
        self.port=port
        self.origin=f"http://127.0.0.1:{port}"
        self.cookies={}
        self.csrf=None

    def headers(self, unsafe=False):
        headers={"Cookie":"; ".join(k+"="+v for k,v in self.cookies.items())} if self.cookies else {}
        if unsafe:
            headers.update({"Origin":self.origin,"X-Board-CSRF":self.csrf or "",
                            "Content-Type":"application/json"})
        return headers

    def call(self,route,method="GET",body=None,timeout=30):
        status,raw,headers=request(self.port,route,method,
                                    json.dumps(body).encode() if body is not None else None,
                                    self.headers(method!="GET"),timeout)
        for k,v in headers:
            if k.lower()=="set-cookie":
                name,value=v.split(";",1)[0].split("=",1)
                if not name.startswith("board-local-"):
                    raise RuntimeError("unexpected fixture cookie scope")
                if value:self.cookies[name]=value
                else:self.cookies.pop(name,None)
        return status,raw,headers

    def json_call(self,route,method="GET",body=None,timeout=30):
        status,raw,_=self.call(route,method,body,timeout)
        if status not in (200,201):
            raise RuntimeError(f"fixture HTTP operation failed (status {status})")
        try:
            return json.loads(raw)
        except (ValueError,TypeError):
            raise RuntimeError("fixture HTTP response not JSON") from None

    def login(self,proof,timeout):
        start=time.monotonic()
        session=self.json_call("/api/session",timeout=timeout)
        if session.get("state")!="signedOut":
            raise RuntimeError("fixture expected signed-out session")
        self.csrf=session["csrf"]
        reply=self.json_call("/auth/google/start","POST",
                             {"enrollment":"bootstrap","token":proof},timeout)
        auth=urlsplit(reply["authorizationUrl"])
        if auth.scheme!="https" or auth.hostname!="accounts.google.com":
            raise RuntimeError("unexpected fixture Google authorization origin")
        state=parse_qs(auth.query)["state"][0]
        # Never visit Google; fixture callback code is synthetic and signed
        # by the maintained A2 fixture HTTPS transport inside the helper.
        status,_,headers=self.call("/auth/google/callback?"+urlencode({"state":state,"code":"owner"}),timeout=timeout)
        if status!=303 or not any(k.lower()=="location" and v=="/board/workspaces" for k,v in headers):
            raise RuntimeError("fixture OAuth signature verification/redirect failed")
        session=self.json_call("/api/session",timeout=timeout)
        if session.get("state")!="signedIn" or len(session.get("workspaces",[]))!=1:
            raise RuntimeError("fixture session not authenticated")
        self.csrf=session["csrf"]
        base=session["workspaces"][0]["apiBase"]
        if not re.fullmatch(r"/workspaces/[A-Za-z0-9_-]{1,128}",base):
            raise RuntimeError("unexpected workspace API base")
        required={"channels","createChannel","channelMessages","post","message","threads"}
        if not required<=set(session["workspaces"][0]["operations"]):
            raise RuntimeError("required product capabilities not registered")
        return base,(time.monotonic()-start)*1000


def valid_json_response(status,body,key):
    return status in (200,201) and key in json.loads(body)


def board(args, report):
    report["product_coverage"]="actual Board serve binary, HTTP loopback, real H2/H1/A2/A3/B1/B2/E1/D1 with synthetic signed Google transport only; SQLite/local, no deployment"
    report["fixture_limits"]={"max_request_bytes":104857600,"max_connections":16,
                              "max_operations":8,"BLOOD_WORKERS":8,"database":"sqlite","storage":"local"}
    report["dataset"]={"channels":args.channels,"roots":args.threads,
                       "replies_per_root":args.replies,"seed_messages":args.threads*(args.replies+1),
                       "body_bytes":256,"page_limit":20}
    report["trials"]=[]
    with tempfile.TemporaryDirectory(prefix="board-perf-provider-",dir=args.scratch_dir) as provider_raw:
        provider=Path(provider_raw)
        report["fixture_provider"]=create_fixture_provider(args,provider)
        for trial in range(args.trials):
            with tempfile.TemporaryDirectory(prefix="board-perf-board-",dir=args.scratch_dir) as raw:
                root=Path(raw); port=free_port(); browser=Browser(port); data=root/"data"
                env={"PATH":os.environ.get("PATH","/usr/bin:/bin"),"HOME":str(root),
                     "LD_LIBRARY_PATH":os.environ.get("LD_LIBRARY_PATH",""),
                     "BOARD_DATA_DIR":str(data),"BOARD_DB_DRIVER":"sqlite",
                     "BOARD_STORAGE_DRIVER":"local","BOARD_BIND":"127.0.0.1",
                     "BOARD_PORT":str(port),"BOARD_PUBLIC_URL":browser.origin,
                     "BOARD_AUTH_PROVIDER_ROOT":str(provider),
                     "BOARD_GOOGLE_CLIENT_ID":"perf-fixture.apps.googleusercontent.com",
                     "BOARD_GOOGLE_CLIENT_SECRET":secrets.token_urlsafe(32),
                     "BOARD_AUTH_SESSION_KEY":secrets.token_urlsafe(32),
                     "BOARD_AUTH_CURSOR_KEY":secrets.token_urlsafe(32),
                     "BOARD_MIGRATIONS":"auto","BOARD_REQUEST_TIMEOUT_SECONDS":"30",
                     "BLOOD_WORKERS":"8"}
                op_begin=time.monotonic()
                operator(args.binary,"migrate",root,env,args.startup_timeout)
                migrate_ms=(time.monotonic()-op_begin)*1000
                op_begin=time.monotonic()
                proof=operator(args.binary,"bootstrap-owner",root,env,args.startup_timeout).decode().strip()
                if not re.fullmatch(r"[A-Za-z0-9_-]{43}",proof):
                    raise RuntimeError("bootstrap proof format invalid")
                row={"trial":trial+1,"load_average":os.getloadavg(),"migrate_ms":migrate_ms,
                     "bootstrap_seed_ms":(time.monotonic()-op_begin)*1000,"workloads":[]}
                report["trials"].append(row)
                paths=[f"perf-{i:03d}" for i in range(args.channels)]
                roots=[]
                txt="x"*256
                with process([args.binary,"serve"],root,env,port,args.startup_timeout,grace=25,interval=args.sample_interval) as (p,monitor,begin,ready):
                    row.update(startup_to_ready_ms=(ready-begin)*1000,
                               startup_resources=monitor.summary(begin,ready),
                               empty_idle_resources=phase_sleep(monitor,args.idle_seconds))
                    base,login_ms=browser.login(proof,args.startup_timeout)
                    del proof
                    row["fixture_login_ms"]=login_ms
                    seed_start=time.monotonic()
                    for path in paths:
                        ch=browser.json_call(base+"/channels","POST",{"path":path},args.timeout)
                        if ch["channel"]["path"]!=path:raise RuntimeError("channel creation mismatch")
                    for i in range(args.threads):
                        m=browser.json_call(base+"/messages","POST",
                            {"channel":paths[i%len(paths)],"text":txt,"id":f"seed-root-{i}"},args.timeout)["message"]
                        root_id=m["id"]; roots.append(root_id)
                        for j in range(args.replies):
                            r=browser.json_call(base+"/messages","POST",
                                {"re":root_id,"text":txt,"id":f"seed-reply-{i}-{j}"},args.timeout)["message"]
                            if r.get("re")!=root_id:raise RuntimeError("reply attribution changed")
                    row["seed_elapsed_s"]=time.monotonic()-seed_start
                row["initial_shutdown_exit_code"]=p.returncode
                if p.returncode!=0:raise RuntimeError("initial Board shutdown failed")
                # Persisted dataset and same verified session on restart.
                env["BOARD_MIGRATIONS"]="check"
                with process([args.binary,"serve"],root,env,port,args.startup_timeout,grace=25,interval=args.sample_interval) as (p,monitor,begin,ready):
                    row.update(restart_to_ready_ms=(ready-begin)*1000,
                               restart_resources=monitor.summary(begin,ready))
                    thread=browser.json_call(base+"/messages/"+roots[0],timeout=args.timeout)
                    if thread["message"]["id"]!=roots[0] or len(thread["replies"])!=args.replies:
                        raise RuntimeError("persisted thread not recovered on restart")
                    row["persisted_thread_verified"]=True
                    row["populated_idle_resources"]=phase_sleep(monitor,args.idle_seconds)
                    reads=browser.headers()
                    writes=browser.headers(True)
                    def channels(_):return "GET",base+"/channels?limit=20",None,reads,lambda s,b:valid_json_response(s,b,"channels")
                    def messages(i):return "GET",base+"/messages?"+urlencode({"channel":paths[i%len(paths)],"limit":20}),None,reads,lambda s,b:valid_json_response(s,b,"messages")
                    def threads(i):return "GET",base+"/threads?"+urlencode({"channel":paths[i%len(paths)],"limit":20}),None,reads,lambda s,b:valid_json_response(s,b,"threads")
                    def thread_read(i):
                        rid=roots[i%len(roots)]
                        return "GET",base+"/messages/"+rid,None,reads,lambda s,b:s==200 and json.loads(b)["message"]["id"]==rid
                    successful_writes=0
                    for name,spec in [("channel_list",channels),("channel_messages_page",messages),
                                      ("channel_threads_page",threads),("thread_read",thread_read)]:
                        for c in args.concurrency:
                            execute(port,spec,min(5,args.requests),c,args.timeout)
                            metrics,start,end=execute(port,spec,args.requests,c,args.timeout)
                            metrics.update(workload=name,load_resources=monitor.summary(start,end),
                                           recovery_resources=phase_sleep(monitor,args.recovery_seconds))
                            row["workloads"].append(metrics)
                    for c in args.concurrency:
                        def mutation(i,c=c):
                            body=json.dumps({"channel":paths[i%len(paths)],"text":txt,"id":f"bench-post-{trial}-{c}-{i}"}).encode()
                            return "POST",base+"/messages",body,writes,lambda s,b:valid_json_response(s,b,"message")
                        metrics,start,end=execute(port,mutation,args.requests,c,args.timeout)
                        successful_writes+=metrics["successes"]
                        metrics.update(workload="post_root",load_resources=monitor.summary(start,end),
                                       recovery_resources=phase_sleep(monitor,args.recovery_seconds))
                        row["workloads"].append(metrics)
                    # Verify actual committed posts by a client key lookup; all
                    # errors still reported, including possible unknown commits.
                    if successful_writes:
                        for c in args.concurrency:
                            reply=browser.call(base+"/posts/"+f"bench-post-{trial}-{c}-0",timeout=args.timeout)
                            if reply[0]==200:
                                if not valid_json_response(reply[0],reply[1],"message"):
                                    raise RuntimeError("post lookup invalid")
                                row["post_key_verified"]=True;break
                    row["after_load_resources"]=phase_sleep(monitor,args.idle_seconds)
                row["shutdown_exit_code"]=p.returncode
                if p.returncode!=0:raise RuntimeError("Board shutdown failed")
                db=data/"board.sqlite3"
                with sqlite3.connect(f"file:{db}?mode=ro",uri=True) as con:
                    row["db_rows"]={tbl:con.execute("SELECT count(*) FROM "+tbl).fetchone()[0]
                                    for tbl in ("workspaces","channels","messages","events","idempotency")}
                row["db_bytes"]=db.stat().st_size
                row["successful_mutations_reported"]=successful_writes
                row["actual_new_messages"]=row["db_rows"]["messages"]-report["dataset"]["seed_messages"]
                if row["actual_new_messages"]<successful_writes:
                    raise RuntimeError("acknowledged writes missing from persisted dataset")
                if row["db_rows"]["events"]!=row["db_rows"]["messages"] or row["db_rows"]["idempotency"]!=row["db_rows"]["messages"]:
                    raise RuntimeError("message/event/idempotency projection counts diverged")
                print(f"Board trial {trial+1}/{args.trials} complete",flush=True)


if __name__=="__main__":
    main()
