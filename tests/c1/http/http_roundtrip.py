#!/usr/bin/env python3
"""Black-box HTTP concurrency and recovery probe, no network beyond loopback."""
import concurrent.futures
import http.client
import socket
import subprocess
import sys
import time


def probe(binary):
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
    proc = subprocess.Popen([binary, str(port)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def get(path):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    try:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"server exited {proc.returncode}: {proc.stderr.read().decode()}")
            try:
                assert get("/health") == (200, b"ok")
                break
            except OSError:
                time.sleep(.05)
        else:
            raise AssertionError("server did not become ready")
        # Prove the request reactor makes progress while another client waits for
        # the remainder of an incomplete body, not merely that requests can run serially.
        with socket.create_connection(("127.0.0.1", port), timeout=5) as slow:
            slow.sendall(b"POST /slow HTTP/1.1\r\nHost: localhost\r\nContent-Length: 3\r\nConnection: close\r\n\r\na")
            slow.settimeout(.2)
            try:
                data = slow.recv(1)
            except TimeoutError:
                pass
            else:
                raise AssertionError(f"partial request returned early: {data!r}")
            slow.settimeout(5)
            start = time.monotonic()
            with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
                results = list(pool.map(lambda i: get(f"/echo/client-{i}"), range(32)))
            assert results == [(200, f"client-{i}".encode()) for i in range(32)]
            elapsed = time.monotonic() - start
            slow.sendall(b"bc")
            response = http.client.HTTPResponse(slow)
            response.begin()
            assert response.status == 200 and response.read() == b"slow complete"
            response.close()
        # An abandoned incomplete request must not poison future requests.
        with socket.create_connection(("127.0.0.1", port), timeout=5) as abandoned:
            abandoned.sendall(b"POST /slow HTTP/1.1\r\nHost: localhost\r\nContent-Length: 3\r\n\r\na")
        assert get("/health") == (200, b"ok")
        assert get("/does-not-exist")[0] == 404
        assert proc.poll() is None
        print(f"PASS: readiness, 32 independent HTTP roundtrips during incomplete body ({elapsed:.3f}s), resumed body, abandoned connection, and missing route")
    finally:
        proc.terminate()
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate(timeout=5)


if __name__ == "__main__":
    probe(sys.argv[1])
