#!/usr/bin/env python3
"""Cheap sleep-job tests for toolchain/heavy in an isolated HEAVY_ROOT."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HEAVY = str(REPO / "toolchain" / "heavy")
ROOT = Path(tempfile.mkdtemp(prefix="heavy-test-", dir="/tmp/opencode"))
BASE_PROBE = ROOT / "probe-base.json"
BASE_PROBE.write_text(json.dumps({"mem_available_mib": 22000, "memory_pressure_avg10": 0.0, "io_pressure_avg10": 0.0, "swap_used_mib": 0.0, "cpu_temp_c": 60.0}))
ENV = dict(os.environ, HEAVY_ROOT=str(ROOT), HEAVY_PROBE_FILE=str(BASE_PROBE))
FAILURES = []


def check(name, condition, detail=""):
    if condition:
        print(f"PASS {name}")
    else:
        print(f"FAIL {name}: {detail}")
        FAILURES.append(name)


def heavy(*args, env=None, cwd=None, check_rc=None):
    proc = subprocess.run([HEAVY, *args], env=env or ENV, cwd=cwd or str(REPO), text=True, capture_output=True)
    if check_rc is not None and proc.returncode != check_rc:
        raise AssertionError(f"expected {check_rc}, got {proc.returncode}: {proc.stdout}\n{proc.stderr}")
    return proc


def wait_for(predicate, timeout=10.0, step=0.05):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        value = predicate()
        if value:
            return value
        time.sleep(step)
    return None


def start_job(lane, command, env=None, cwd=None, priority=None, mem=None):
    args = ["--lane", lane]
    if mem is not None:
        args += ["--mem", str(mem)]
    if priority is not None:
        args += ["--priority", str(priority)]
    args += ["--", *command]
    return subprocess.Popen([HEAVY, *args], env=env or ENV, cwd=cwd or str(REPO), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def read_events(path):
    events = []
    if not Path(path).exists():
        return events
    for line in Path(path).read_text().splitlines():
        parts = line.split()
        if len(parts) == 3:
            events.append((parts[0], parts[1], int(parts[2])))
    return events


def max_overlap(events):
    # events: (kind, id, ns)
    points = []
    for kind, _id, ns in events:
        points.append((ns, 1 if kind == "start" else -1))
    points.sort(key=lambda item: (item[0], item[1]))
    live = peak = 0
    for _ns, delta in points:
        live += delta
        peak = max(peak, live)
    return peak


try:
    # 1. Five callers, three slots: never more than three running, all finish.
    events = ROOT / "five.events"
    procs = []
    for index in range(5):
        cmd = ["sh", "-c", f"echo start {index} $(date +%s%N) >> {events}; sleep 2; echo end {index} $(date +%s%N) >> {events}"]
        procs.append(start_job("five", cmd))
    time.sleep(0.8)
    status = heavy("status", "--json", check_rc=0)
    report = json.loads(status.stdout)
    check("status shows three standard slots plus conditional fourth and queue", len(report["slots"]) == 4 and report["slots"][3]["lock"] == "swarm-heavy-4.lock" and len(report["queue"]) == 2, status.stdout)
    check("at most three running at admission", len(report["running"]) <= 3 and len(report["running"]) >= 1, status.stdout)
    outcomes = [p.wait(timeout=30) for p in procs]
    check("all five callers exit zero", outcomes == [0] * 5, outcomes)
    all_events = read_events(events)
    peak = max_overlap(all_events)
    check("five callers never exceed three concurrent jobs", peak == 3 and len(all_events) == 10, (peak, len(all_events)))
    log_lines = [json.loads(line) for line in (ROOT / "heavy.log").read_text().splitlines()]
    check("one log line per completed job", len(log_lines) == 5, len(log_lines))
    required = {"lane", "commit", "wait_s", "run_s", "peak_mem_mib", "exit_code", "concurrent_jobs_at_start", "concurrent_jobs_at_finish", "slot"}
    check("log line has required fields", all(required <= set(line) for line in log_lines), log_lines[0] if log_lines else {})
    check("log records at most three running", all(line["concurrent_jobs_at_start"] <= 3 for line in log_lines), log_lines)
    check("wait and run seconds are non-negative", all(line["wait_s"] >= 0 and line["run_s"] >= 0 for line in log_lines), log_lines)

    # 2. Priority jumps normal waiters; FIFO among equals.
    events = ROOT / "priority.events"
    holders = [
        start_job("hold", ["sh", "-c", f"echo start h{i} $(date +%s%N) >> {events}; sleep {1 if i == 0 else 4}; echo end h{i} $(date +%s%N) >> {events}"])
        for i in range(3)
    ]
    wait_for(lambda: len(read_events(events)) >= 3, 5)
    a = start_job("fifo", ["sh", "-c", f"echo start A $(date +%s%N) >> {events}; sleep 0.5; echo end A $(date +%s%N) >> {events}"])
    wait_for(lambda: any(item["pid"] == a.pid for item in json.loads(heavy("status", "--json").stdout)["queue"]), 5)
    b = start_job("fifo", ["sh", "-c", f"echo start B $(date +%s%N) >> {events}; sleep 0.5; echo end B $(date +%s%N) >> {events}"])
    wait_for(lambda: any(item["pid"] == b.pid for item in json.loads(heavy("status", "--json").stdout)["queue"]), 5)
    time.sleep(0.1)
    c = start_job("rc", ["sh", "-c", f"echo start C $(date +%s%N) >> {events}; sleep 0.5; echo end C $(date +%s%N) >> {events}"], priority=100)
    for p in holders + [a, b, c]:
        p.wait(timeout=30)
    starts = [event[1] for event in read_events(events) if event[0] == "start"]
    tail = starts[3:]
    check("priority RC job starts before earlier normal waiters", tail == ["C", "A", "B"], tail)

    # 3. External flock holders share the same slot files.
    externals = [
        subprocess.Popen(["flock", "-x", str(ROOT / "locks" / name), "sleep", "30"], start_new_session=True)
        for name in ("swarm-heavy.lock", "swarm-heavy-2.lock", "swarm-heavy-3.lock")
    ]
    time.sleep(0.2)
    started = time.monotonic()
    marker = ROOT / "external.marker"
    job = start_job("interop", ["sh", "-c", f"touch {marker}"])
    check("wrapper waits while all three shared locks are held externally", job.poll() is None and not marker.exists())
    time.sleep(0.3)
    os.killpg(externals[0].pid, signal.SIGTERM)
    externals[0].wait(timeout=5)
    try:
        job.wait(timeout=10)
    finally:
        for proc in externals[1:]:
            os.killpg(proc.pid, signal.SIGTERM)
        for proc in externals[1:]:
            proc.wait(timeout=5)
    waited = time.monotonic() - started
    check("wrapper starts after an external holder releases its shared lock", job.returncode == 0 and marker.exists() and 0.4 <= waited < 5, waited)

    # 4. Low-memory refusal through injectable probe reading.
    probe = ROOT / "probe-lowmem.json"
    probe.write_text(json.dumps({"mem_available_mib": 12000}))
    env_low = dict(ENV, HEAVY_PROBE_FILE=str(probe))
    low_marker = ROOT / "low.marker"
    low = start_job("lowmem", ["sh", "-c", f"touch {low_marker}"], env=env_low)
    time.sleep(1.0)
    check("low-memory job is not admitted", low.poll() is None and not low_marker.exists())
    low.terminate()
    out, err = low.communicate(timeout=5)
    check("low-memory refusal explains headroom", "memory headroom" in err and "12000" in err, err)
    check("canceled waiter logs no job start", not low_marker.exists())

    # 5. Duplicate source tree + command refuses and points at the running job.
    tree = ROOT / "dup-tree"
    tree.mkdir()
    holder = start_job("dup-a", ["sleep", "3"], cwd=str(tree))
    time.sleep(0.8)
    duplicate = heavy("--lane", "dup-b", "--", "sleep", "3", cwd=str(tree))
    check("duplicate refused with exit 75", duplicate.returncode == 75, duplicate.returncode)
    check("duplicate points at running job", "duplicate refused" in duplicate.stderr and "dup-a" in duplicate.stderr and str(holder.pid) in duplicate.stderr, duplicate.stderr)
    other = heavy("--lane", "dup-c", "--", "true", cwd=str(tree), check_rc=0)
    check("different command in same tree admitted", other.returncode == 0, other.stderr)
    holder.wait(timeout=10)

    # 6. Killed holder releases its slot; queued job starts promptly.
    events = ROOT / "kill.events"
    holders = [
        start_job("kill", ["sh", "-c", f"echo $$ > {ROOT}/kill{i}.pid; echo start k{i} $(date +%s%N) >> {events}; sleep 30; echo end k{i} $(date +%s%N) >> {events}"])
        for i in range(3)
    ]
    wait_for(lambda: len(read_events(events)) >= 3 and all((ROOT / f"kill{i}.pid").exists() for i in range(3)), 5)
    queued = start_job("queued", ["sh", "-c", f"echo start Q $(date +%s%N) >> {events}"])
    time.sleep(0.5)
    check("fourth job waits while three holders live", "start Q" not in events.read_text())
    victim = 0
    child_pid = int((ROOT / f"kill{victim}.pid").read_text().strip())
    os.kill(holders[victim].pid, signal.SIGKILL)
    started = time.monotonic()
    started_q = wait_for(lambda: "start Q" in events.read_text(), 5)
    elapsed = time.monotonic() - started
    check("killed holder releases slot for queued job", bool(started_q) and elapsed < 3, elapsed)
    child_gone = wait_for(lambda: not Path(f"/proc/{child_pid}").exists() or "zombie" in Path(f"/proc/{child_pid}/status").read_text().lower(), 3)
    check("killed wrapper's child is terminated", bool(child_gone), child_pid)
    queued.wait(timeout=10)
    for index, holder in enumerate(holders):
        if index != victim:
            holder.terminate()
    for index, holder in enumerate(holders):
        if index != victim:
            holder.wait(timeout=5)
    status = heavy("status", "--json", check_rc=0)
    report = json.loads(status.stdout)
    check("crashed holder cleaned from running records", all(job["job"] != holders[victim].pid for job in report["running"]) and len(report["running"]) == 0, report["running"])
    # 7. External flock holders reserve 4 GiB each in status and admission.
    probe_ext = ROOT / "probe-ext.json"
    probe_ext.write_text(json.dumps({"mem_available_mib": 12288, "memory_pressure_avg10": 0.0, "io_pressure_avg10": 0.0, "swap_used_mib": 0.0, "cpu_temp_c": 60.0}))
    env_ext = dict(ENV, HEAVY_PROBE_FILE=str(probe_ext))
    ext_hold = subprocess.Popen(["flock", "-x", str(ROOT / "locks" / "swarm-heavy.lock"), "sleep", "30"], start_new_session=True)
    time.sleep(0.2)
    st = json.loads(heavy("status", "--json", env=env_ext, check_rc=0).stdout)
    check("external holder is counted as a 4 GiB reservation", st["external_jobs"] == 1 and st["external_reserved_mib"] == 4096 and st["reserved_mib"] >= 4096, st)
    ext_marker = ROOT / "ext.marker"
    ext_job = start_job("ext-acct", ["sh", "-c", f"touch {ext_marker}"], env=env_ext)
    time.sleep(1.0)
    check("external 4 GiB claim blocks memory headroom admission", ext_job.poll() is None and not ext_marker.exists())
    os.killpg(ext_hold.pid, signal.SIGTERM)
    ext_hold.wait(timeout=5)
    ext_job.wait(timeout=10)
    check("job starts once external reservation is released", ext_job.returncode == 0 and ext_marker.exists(), ext_job.stderr if ext_job.stderr else "")

    # 8. Conditional fourth slot: light non-container host job starts when
    #    headroom >= 8 GiB and readings are below WARM limits.
    probe_4 = ROOT / "probe-fourth.json"
    probe_4.write_text(json.dumps({"mem_available_mib": 30000, "memory_pressure_avg10": 0.0, "io_pressure_avg10": 0.0, "swap_used_mib": 0.0, "cpu_temp_c": 60.0}))
    env_4 = dict(ENV, HEAVY_PROBE_FILE=str(probe_4))
    events = ROOT / "fourth.events"
    holders = [
        start_job("four-hold", ["sh", "-c", f"echo start h{i} $(date +%s%N) >> {events}; sleep 5; echo end h{i} $(date +%s%N) >> {events}"], env=env_4)
        for i in range(3)
    ]
    wait_for(lambda: len(read_events(events)) >= 3, 5)
    fourth = start_job("four-light", ["sh", "-c", f"echo \"$HEAVY_SLOT $HEAVY_CPU_SHARES\" > {ROOT}/fourth.env; ps -o ni= -p $$ > {ROOT}/fourth.nice; touch {ROOT}/fourth.marker; sleep 1"], env=env_4, mem="1g")
    wait_for(lambda: (ROOT / "fourth.marker").exists(), 5)
    check("light host job uses conditional fourth slot", (ROOT / "fourth.marker").exists(), (ROOT / "fourth.env").read_text() if (ROOT / "fourth.env").exists() else "no marker")
    check("fourth job gets lower CPU share and nice", (ROOT / "fourth.env").read_text().strip() == "4 64" and (ROOT / "fourth.nice").read_text().strip() == "10", ((ROOT / "fourth.env").exists() and (ROOT / "fourth.env").read_text(), (ROOT / "fourth.nice").read_text() if (ROOT / "fourth.nice").exists() else None))
    st = json.loads(heavy("status", "--json", env=env_4, check_rc=0).stdout)
    check("status reports conditional fourth lock in use", any(job["slot"] == "swarm-heavy-4.lock" for job in st["running"]), st["running"])
    fourth.wait(timeout=10)
    log4 = [json.loads(line) for line in (ROOT / "heavy.log").read_text().splitlines()]
    check("log marks conditional fourth slot", any(line.get("lane") == "four-light" and line.get("slot_kind") == "conditional-fourth" for line in log4), log4[-3:])
    for holder in holders:
        holder.terminate()
    for holder in holders:
        holder.wait(timeout=5)

    # 9. Warm readings deny the fourth slot until readings drop below WARM.
    events = ROOT / "warm.events"
    holders = [
        start_job("warm-hold", ["sh", "-c", f"echo start h{i} $(date +%s%N) >> {events}; sleep 6; echo end h{i} $(date +%s%N) >> {events}"], env=env_4)
        for i in range(3)
    ]
    wait_for(lambda: len(read_events(events)) >= 3, 5)
    probe_warm = ROOT / "probe-warm.json"
    probe_warm.write_text(json.dumps({"mem_available_mib": 30000, "memory_pressure_avg10": 0.0, "io_pressure_avg10": 0.0, "swap_used_mib": 0.0, "cpu_temp_c": 85.0}))
    env_warm = dict(ENV, HEAVY_PROBE_FILE=str(probe_warm))
    warm_marker = ROOT / "warm.marker"
    warm_job = start_job("warm-fourth", ["sh", "-c", f"touch {warm_marker}"], env=env_warm, mem="1g")
    time.sleep(1.2)
    check("warm temperature blocks conditional fourth slot", warm_job.poll() is None and not warm_marker.exists())
    probe_warm.write_text(json.dumps({"mem_available_mib": 30000, "memory_pressure_avg10": 0.0, "io_pressure_avg10": 0.0, "swap_used_mib": 0.0, "cpu_temp_c": 60.0}))
    wait_for(lambda: warm_marker.exists(), 5)
    check("fourth starts once readings fall below WARM", warm_marker.exists())
    warm_job.wait(timeout=10)
    for holder in holders:
        holder.terminate()
    for holder in holders:
        holder.wait(timeout=5)

    # 10. Docker/script commands are capped out of the conditional fourth slot.
    events = ROOT / "docker.events"
    holders = [
        start_job("docker-hold", ["sh", "-c", f"echo start h{i} $(date +%s%N) >> {events}; sleep 4; echo end h{i} $(date +%s%N) >> {events}"], env=env_4)
        for i in range(3)
    ]
    wait_for(lambda: len(read_events(events)) >= 3, 5)
    docker_marker = ROOT / "docker4.marker"
    docker_job = start_job("docker-fourth", ["sh", "-c", f"docker --version >/dev/null 2>&1; touch {docker_marker}"], env=env_4, mem="1g")
    time.sleep(1.0)
    check("docker command is denied the conditional fourth slot", docker_job.poll() is None and not docker_marker.exists(), docker_job.stderr.read() if docker_job.poll() is not None else "")
    docker_job.terminate()
    try: docker_job.wait(timeout=5)
    except subprocess.TimeoutExpired: docker_job.kill(); docker_job.wait(timeout=5)
    for holder in holders:
        holder.terminate()
    for holder in holders:
        holder.wait(timeout=5)

finally:
    shutil.rmtree(ROOT, ignore_errors=True)

if FAILURES:
    print(f"\n{len(FAILURES)} failure(s): {', '.join(FAILURES)}")
    sys.exit(1)
print("\nAll heavy wrapper tests passed.")
