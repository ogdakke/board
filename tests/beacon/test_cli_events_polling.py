#!/usr/bin/env python3
"""Measure idle tail/wait request rate and SIGINT exit latency against pinned Board local server.

Uses the same pinned Board local server and CLI-only temporary bypass build as the
differential test. A loopback proxy counts HTTP requests and timestamps them.
"""
import argparse
import json
import os
import pathlib
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit, parse_qs

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_cli_events_differential as diff  # noqa: E402


def wait_params(line):
    try:
        target = line.split(" ")[1]
        q = parse_qs(urlsplit(target).query, keep_blank_values=True)
        if "wait" in q:
            return q["after"][0] if "after" in q else "", q["wait"][0]
        return (q["after"][0] if "after" in q else ""), None
    except Exception:
        return "", None


def measure(h, sp, name, argv, seconds, scratch_line):
    proxy = diff.Proxy(sp.port)
    env = h.env()
    env["BOARD_URL"] = f"http://127.0.0.1:{proxy.port}{sp.path}"
    lp = h.tail_start("plasma", argv, env=env)
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        time.sleep(min(0.1, max(0.0, seconds - (time.monotonic() - t0))))
    t_before = time.monotonic()
    with proxy.lock:
        requests = proxy.requests
        lines = list(proxy.lines)
        times = list(proxy.times)
    t_sig = time.monotonic()
    lp.p.send_signal(signal.SIGINT)
    try:
        lp.p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        lp.p.kill(); lp.p.wait(timeout=5)
        raise AssertionError(f"{name}: did not exit after SIGINT")
    t_exit = time.monotonic()
    lp.drain()
    rc = lp.p.returncode
    proxy.close()
    waits = [wait_params(line)[1] for line in lines]
    intervals_ms = [round((times[i] - times[i-1]) * 1000.0, 1) for i in range(1, len(times))]
    row = {
        "name": name,
        "argv": argv,
        "window_seconds": round(t_before - t0, 3),
        "requests": requests,
        "requests_per_minute": round(requests * 60.0 / max(0.001, seconds), 2),
        "request_lines": lines,
        "wait_parameters": waits,
        "request_intervals_ms": intervals_ms,
        "sigint_to_exit_130_ms": round((t_exit - t_sig) * 1000.0, 1),
        "exit": rc,
        "stdout": lp.buf[lp.p.stdout.fileno()].decode("utf-8", "replace"),
        "stderr": lp.buf[lp.p.stderr.fileno()].decode("utf-8", "replace"),
    }
    ok = rc == 130 and row["sigint_to_exit_130_ms"] < 1000.0 and requests >= 1
    # Long-poll requests after the initial wait=0 cursor/last request must use wait=25.
    long_waits = [w for a, w in (wait_params(line) for line in lines) if w not in (None, "0")]
    ok = ok and all(w == "25" for w in long_waits)
    row["ok"] = ok
    print(json.dumps(row, indent=2))
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plasma-binary", required=True, type=pathlib.Path)
    ap.add_argument("--reference-cli", type=pathlib.Path, default=diff.DEFAULT_REF)
    ap.add_argument("--node", default="/home/dw/.nvm/versions/node/v26.14.0/bin/node")
    ap.add_argument("--scratch", required=True, type=pathlib.Path)
    ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--report", type=pathlib.Path)
    a = ap.parse_args()
    os.umask(0o077)
    a.scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    h = diff.Harness(a.reference_cli, a.node, a.scratch)
    h.plasma = str(a.plasma_binary.resolve())
    rows = []
    try:
        h.start_server()
        h.seed()
        sp = urlsplit(h.url)
        rows.append(measure(h, sp, "idle-tail", ["tail", "dev"], a.seconds, a.scratch))
        rows.append(measure(h, sp, "idle-wait", ["wait", "dev", "--timeout", "10m"], a.seconds, a.scratch))
        report = {"plasmaBinary": h.plasma,
                  "plasmaBinarySha256": subprocess.check_output(["sha256sum", h.plasma], text=True).split()[0],
                  "seconds": a.seconds, "rows": rows,
                  "evidenceClass": "events-2 polling metrics against pinned Board local server; CLI-only temp bypass build, live bearer login blocked"}
        if a.report:
            a.report.write_text(json.dumps(report, indent=2) + "\n")
        return 0 if all(r["ok"] for r in rows) else 1
    finally:
        h.stop_server()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}", file=sys.stderr)
        raise
