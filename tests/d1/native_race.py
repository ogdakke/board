#!/usr/bin/env python3
"""Exercise the actual native Blood repository via independent OS processes."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import threading

exe, directory = Path(sys.argv[1]), Path(sys.argv[2])
def call(mode, path):
    result = subprocess.run([str(exe), mode, str(path)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, (mode, result.returncode, result.stdout, result.stderr)
    assert "D1 native probe pass" in result.stderr, result.stderr
    return result.stderr.splitlines()

assert not (directory / "expiry.db").exists()
call("expiry", directory / "expiry.db")
print("PASS: schema, scoped isolation, rollback, FTS, lease CAS, dependency cycles, expiry/retention, OIDC/sessions, grants/auth epochs, attachments, inbox/follows")
for n in range(3):
    db = directory / f"race-{n}.db"
    assert not db.exists()
    call("setup", db)
    barrier = threading.Barrier(2)
    def contender(mode):
        barrier.wait(timeout=10)
        return call(mode, db)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = [pool.submit(contender, mode) for mode in ("claim-a", "claim-b")]
        results = [a.result(timeout=40), b.result(timeout=40)]
    assert sum("won" in r for r in results) == 1, results
    assert sum("lost" in r for r in results) == 1, results
    call("inspect", db)
    print(f"PASS: independent native process claim race {n + 1}; restart sees exactly one committed claim")
