"""Synthetic disposable localhost server; no real user data, no production auth."""
import concurrent.futures
import contextlib
import http.client
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time

BIN = Path(sys.argv[1]).resolve()

def port_number():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

def req(port, route, method="GET", body=None, headers=None, timeout=2):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(method, route, body, headers or {})
        response = conn.getresponse()
        return response.status, response.read(), dict(response.getheaders())
    finally:
        conn.close()

def eventually(fn, timeout=4):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        try:
            if fn():
                return
        except (ConnectionError, OSError, http.client.HTTPException):
            pass
        time.sleep(0.03)
    raise AssertionError("eventual condition expired")

@contextlib.contextmanager
def process(root):
    port = port_number()
    dependency = root / "probe-dependency"
    dependency.unlink(missing_ok=True)
    env = {**os.environ, "BLOOD_WORKERS":"8"}
    with subprocess.Popen([BIN, str(port), dependency], env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as p:
        try:
            eventually(lambda: req(port, "/health/live")[:2] == (200, b'{"state":"live"}'))
            yield p, port, dependency
        finally:
            if p.poll() is None:
                p.kill()
            p.wait(timeout=5)
            if p.returncode not in (0, 75, -signal.SIGKILL):
                print("probe stderr:", p.stderr.read().decode(errors="replace"))

def hdr(result, name):
    return next((v for k,v in result[2].items() if k.lower() == name.lower()), None)

def ready(port):
    return req(port, "/health/ready")[0] == 200

def start_ready(port, dependency):
    assert req(port, "/health/ready")[:2] == (503, b'{"state":"not_ready"}')
    assert req(port, "/ping")[0] == 503
    dependency.write_text("ok")
    eventually(lambda: ready(port))

with tempfile.TemporaryDirectory(prefix="board-r2-fixture-") as tmp:
    root = Path(tmp)
    with process(root) as (p, port, dep):
        start_ready(port, dep)
        r = req(port, "/health/ready")
        assert r[:2] == (200, b'{"state":"ready"}'), r
        assert hdr(r, "content-type") == "application/json", r
        assert hdr(r, "cache-control") == "no-store", r
        assert req(port, "/ping")[:2] == (200, b"pong")
        dep.unlink()
        eventually(lambda: req(port, "/health/ready")[0] == 503)
        unready = req(port, "/ping")
        assert unready[0] == 503 and hdr(unready, "retry-after") == "1", unready
        dep.write_text("ok")
        eventually(lambda: ready(port))
        # Capture body before dispatch; reject overlong body AND header.
        assert req(port, "/echo", "POST", b"x"*1025)[0] == 413
        assert req(port, "/ping", headers={"X-Large":"x"*1500})[0] == 431
        assert req(port, "/echo", "POST", b"yes")[:2] == (200, b"yes")
        with socket.create_connection(("127.0.0.1", port), timeout=1) as stalled:
            stalled.sendall(b"POST /echo HTTP/1.1\r\nHost: localhost\r\nContent-Length: 4\r\n\r\na")
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                futures = [ex.submit(req, port, "/health/live") for _ in range(24)]
                assert all(f.result()[0] == 200 for f in futures)
            # Drop partially received body; no application admission is acquired.
        assert req(port, "/active")[:2] == (200, b"idle")
        assert req(port, "/stream")[:2] == (200, b"stream data")
        with socket.create_connection(("127.0.0.1", port), timeout=1) as stream:
            stream.sendall(b"GET /pending-stream HTTP/1.1\r\nHost: localhost\r\n\r\n")
            stream.recv(4096)
        eventually(lambda: req(port, "/stream-closed")[:2] == (200,b"closed"))
        # HTTP request arrival has a hard deadline; an incomplete body cannot
        # monopolize an application permit or reset the arrival timer.
        with socket.create_connection(("127.0.0.1",port),timeout=2) as expired:
            expired.sendall(b"POST /echo HTTP/1.1\r\nHost: localhost\r\nContent-Length: 4\r\n\r\na")
            time.sleep(1.15)
            data = expired.recv(4096)
            assert not data or b"408" in data, data
        assert req(port, "/active")[:2] == (200,b"idle")
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            slow = ex.submit(req, port, "/slow", "POST", b"300")
            eventually(lambda: req(port, "/active")[:2] == (200, b"busy"))
            assert req(port, "/health/live")[0] == 200
            assert slow.result()[:2] == (200, b"complete")
        eventually(lambda: req(port, "/active")[:2] == (200, b"idle"))
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=3) == 0
    print("PASS dependency loss/recovery, health headers, hard size limits, 24 concurrent requests, partial disconnect, stream and offloaded admission")
    with process(root) as (p, port, dep):
        start_ready(port, dep)
        p.send_signal(signal.SIGINT)
        assert p.wait(timeout=3) == 0
    print("PASS real SIGTERM and SIGINT clean shutdown")
    with process(root) as (p, port, dep):
        start_ready(port, dep)
        slow = socket.create_connection(("127.0.0.1",port),timeout=1)
        try:
            slow.sendall(b"POST /slow HTTP/1.1\r\nHost: localhost\r\nContent-Length: 4\r\n\r\n5000")
            eventually(lambda: req(port, "/active")[:2] == (200,b"busy"))
            begin = time.monotonic()
            p.send_signal(signal.SIGTERM)
            rc = p.wait(timeout=3)
            elapsed = time.monotonic()-begin
            assert rc == 75 and elapsed < 1.8, (rc,elapsed)
        finally:
            slow.close()
    print("PASS deadline kills hung worker with explicit nonzero 75")
    with process(root) as (p, port, dep):
        start_ready(port, dep)
        slow = socket.create_connection(("127.0.0.1",port),timeout=1)
        try:
            slow.sendall(b"POST /slow HTTP/1.1\r\nHost: localhost\r\nContent-Length: 4\r\n\r\n5000")
            eventually(lambda: req(port, "/active")[:2] == (200,b"busy"))
            begin = time.monotonic()
            p.send_signal(signal.SIGTERM)
            time.sleep(.15)
            p.send_signal(signal.SIGINT)
            rc = p.wait(timeout=3)
            elapsed = time.monotonic()-begin
            assert rc == 75 and elapsed < .8, (rc,elapsed)
        finally:
            slow.close()
    print("PASS distinct second signal forces nonzero stop before grace deadline")
