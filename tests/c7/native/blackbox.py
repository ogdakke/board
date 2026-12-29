#!/usr/bin/env python3
"""Exercise the pinned native feasibility probe, not the Board application."""
import http.client
import os
import signal
import socket
import subprocess
import tempfile
import sys
import time
from pathlib import Path

EXECUTABLE = Path(sys.argv[1]).resolve()

def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]

def request(port, path, method="GET", body=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()

def run_one(sig):
    port = free_port()
    proc = subprocess.Popen([str(EXECUTABLE), str(port)], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE)
    pending = None
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"probe exited before ready: {proc.communicate()}")
            try:
                if request(port, "/health/ready") == (200, b"ready"):
                    break
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(0.02)
        else:
            raise TimeoutError("probe did not become ready")
        assert request(port, "/health/live") == (200, b"live")
        assert request(port, "/echo", "POST", b"ok") == (200, b"accepted")
        assert request(port, "/echo", "POST", b"A" * 2048)[0] == 413
        assert request(port, "/health/live", headers={"X-Fixture": "A" * 2048})[0] == 431
        # A deliberately partial body should not prevent a second client from
        # completing a health request. It is not an admitted application operation.
        pending = socket.create_connection(("127.0.0.1", port), timeout=1)
        pending.sendall(b"POST /echo HTTP/1.1\r\nHost: localhost\r\nContent-Length: 9\r\n\r\nA")
        assert request(port, "/health/ready") == (200, b"ready")
        start = time.monotonic()
        proc.send_signal(sig)
        out, err = proc.communicate(timeout=3)
        elapsed = time.monotonic() - start
        assert proc.returncode == 0, (proc.returncode, out, err)
        assert out == b"drained\n", (out, err)
        assert elapsed < 3, elapsed
        # Gone, not a lingering idle server. Confirm port can be rebound without
        # relying on an HTTP status that can no longer be served after close.
        with socket.socket() as check:
            check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            check.bind(("127.0.0.1", port))
        print(f"{sig.name}: health/limits/partial body/drain/rebind pass ({elapsed:.3f}s)")
    finally:
        if pending:
            pending.close()
        if proc.poll() is None:
            proc.kill()
            proc.communicate()
def test_lock_and_secret_file():
    with tempfile.TemporaryDirectory(prefix="board-c7-") as directory:
        root = Path(directory)
        lock = root / "instance.lock"
        first = subprocess.Popen([str(EXECUTABLE), "lock", str(lock)], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            assert first.stdout.readline() == b"locked\n"
            duplicate = subprocess.run([str(EXECUTABLE), "lock", str(lock)], input=b"",
                                       capture_output=True, timeout=2)
            assert duplicate.returncode == 75
            # Releasing the descriptor frees the lock; leave the inode intact.
            first.communicate(input=b"", timeout=2)
            assert first.returncode == 0
            same = subprocess.run([str(EXECUTABLE), "lock", str(lock)], input=b"",
                                  capture_output=True, timeout=2)
            assert same.returncode == 0 and same.stdout == b"locked\n"
            sym = root / "lock-link"
            sym.symlink_to(lock)
            assert subprocess.run([str(EXECUTABLE), "lock", str(sym)], input=b"",
                                  capture_output=True, timeout=2).returncode == 75
        finally:
            if first.poll() is None:
                first.kill()
                first.communicate()
        # Verify the bounded nofollow reader without leaking any payload.
        secret = root / "secret"
        secret.write_text("test-only-value\n")
        secret.chmod(0o600)
        def read_check(path):
            result = subprocess.run([str(EXECUTABLE), "read-file", str(path)],
                                    capture_output=True, timeout=2)
            assert b"test-only-value" not in result.stdout + result.stderr
            return result.returncode
        assert read_check(secret) == 0
        big = root / "too-big"
        big.write_bytes(b"A" * 65537)
        assert read_check(big) == 78
        secret_link = root / "secret-link"
        secret_link.symlink_to(secret)
        assert read_check(secret_link) == 78
        fifo = root / "fifo"
        os.mkfifo(fifo)
        assert read_check(fifo) == 78
        assert read_check(root / "absent") == 78
        print("lock contention/reacquire/nofollow and secret file bounds/nofollow/nonregular pass")

if __name__ == "__main__":
    run_one(signal.SIGTERM)
    run_one(signal.SIGINT)
    test_lock_and_secret_file()
