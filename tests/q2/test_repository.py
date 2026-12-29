#!/usr/bin/env python3
"""Independent process-level Q2 conformance harness.
Native backend uses actual D1 source + Q2 test-only caller.
PostgreSQL SQL fixture tests real engine semantics only, NOT D2/D3/B4/E1.
No application or production database accepted.
"""
import argparse
import concurrent.futures
import contextlib
import os
import pathlib
import select
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

HERE = pathlib.Path(__file__).resolve().parent
NATIVE = os.environ.get("Q2_NATIVE")
PG_DSN = os.environ.get("Q2_PG_DSN")
PG_FIXTURE_DIR = os.environ.get("Q2_PG_FIXTURE_DIR")
TEST_EPOCH = 1700000000000

def marker(process, expected, timeout=5):
    """Bounded marker read, never hang on failed helper."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        left = deadline - time.monotonic()
        if not select.select([process.stderr], [], [], max(0, left))[0]:
            break
        line = process.stderr.readline()
        if not line:
            break
        if line.strip() == expected.encode():
            return
    raise AssertionError(f"helper did not reach {expected}; rc={process.poll()}")

class Fixture:
    def __init__(self, path, backend):
        self.path, self.backend = path, backend
        self.ps = []
        if backend == "D1_NATIVE":
            self.command = [NATIVE]
        else:
            assert PG_DSN and PG_FIXTURE_DIR
            self.command = [sys.executable, str(HERE / "pg_fixture.py")]
        self.run("setup")

    def start(self, op, clock="start"):
        env = os.environ.copy()
        p = subprocess.Popen(
            self.command + [op, str(self.path), clock],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, bufsize=0,
        )
        self.ps.append(p)
        return p

    def result(self, proc, timeout=10):
        out, err = proc.communicate(timeout=timeout)
        assert proc.returncode == 0, (proc.returncode, out.decode(errors="replace"), err.decode(errors="replace"))
        lines = err.decode().splitlines()
        return [line for line in lines if line in {"WON", "LOST"} or line.startswith("STATE ")]

    def run(self, op, clock="start"):
        return self.result(self.start(op, clock))

    @contextlib.contextmanager
    def open_reader(self):
        if self.backend == "D1_NATIVE":
            db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, isolation_level=None, timeout=5)
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            try:
                yield db
            finally:
                db.close()
        else:
            import psycopg
            db = psycopg.connect(PG_DSN, autocommit=True)
            try:
                # The harness creates a synthetic schema name; no user-supplied DB identifiers.
                db.execute("SET search_path TO " + self.path.name)
                db.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
                yield db
            finally:
                db.close()

    def snapshot(self, db=None):
        if db is None:
            with self.open_reader() as reader:
                return self.snapshot(reader)
        seq, floor, clock = db.execute("SELECT last_seq, retention_floor, last_wall_ms FROM stream_heads WHERE workspace_id='alpha'").fetchone()
        state, epoch, actor, until, result = db.execute("SELECT state,epoch,claim_actor_id,claim_until_ms,result FROM tasks WHERE workspace_id='alpha' AND root_message_id='task'").fetchone()
        revision, text = db.execute("SELECT revision,text FROM messages WHERE workspace_id='alpha' AND message_id='task'").fetchone()
        events = db.execute("SELECT seq,event_id,kind,actor_id,data_json FROM events WHERE workspace_id='alpha' ORDER BY seq").fetchall()
        # independent SQL observer: no event holes, even across rolled back writes.
        assert [e[0] for e in events] == list(range(floor + 1, seq + 1)), (events, seq, floor)
        for e in events:
            assert "a" * 64 not in e[4] and "b" * 64 not in e[4], "claim digest leaked into event"
        return dict(seq=seq,floor=floor,clock=clock,state=state,epoch=epoch,actor=actor,until=until,result=result,revision=revision,text=text,events=events)

    def close(self):
        for p in self.ps:
            if p.poll() is None:
                p.kill()
            p.communicate(timeout=5)
        if self.backend == "PG_SQL_FIXTURE":
            self.run("cleanup")

class Cases:
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="q2-test-")
        self.addCleanup(self.temp.cleanup)
        # Unique unguessable temp name; PostgreSQL fixture uses only its final segment.
        import uuid
        name = "q2_" + uuid.uuid4().hex
        self.fixture = Fixture(pathlib.Path(self.temp.name) / name, self.backend)
        self.addCleanup(self.fixture.close)

    def test_race_independent_os_clients_and_restart(self):
        f = self.fixture
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            barrier = __import__("threading").Barrier(2)
            def claim(actor):
                barrier.wait(timeout=5)
                return f.run("claim-" + actor)
            results = list(pool.map(claim, ("a", "b")))
        self.assertCountEqual(results, [["WON"], ["LOST"]])
        view = f.snapshot()
        self.assertEqual((view["state"],view["epoch"],view["seq"],view["until"]),("claimed",1,2,TEST_EPOCH + 30000))
        self.assertEqual(view["events"][1][2], "task.claimed")
        self.assertEqual(view["events"][1][3], view["actor"])
        self.assertEqual(f.run("inspect"), ["STATE claimed 1 original 2"])
        self.assertEqual(f.snapshot(),view)

    def test_expiry_boundary_reclaim_and_stale_holder_across_processes(self):
        f = self.fixture
        self.assertEqual(f.run("claim-a"),["WON"])
        initial = f.snapshot()
        self.assertEqual(initial["until"],TEST_EPOCH + 30000)
        self.assertEqual(f.run("finish-a","expiry"),["LOST"])
        self.assertEqual(f.snapshot()["seq"],2)
        self.assertEqual(f.run("reclaim-b","expiry"),["WON"])
        self.assertEqual(f.run("finish-a","postexpiry"),["LOST"])
        self.assertEqual(f.snapshot()["seq"],3)
        self.assertEqual(f.run("finish-b","postexpiry"),["WON"])
        final = f.snapshot()
        self.assertEqual((final["state"],final["epoch"],final["actor"],final["until"],final["result"],final["seq"]),("completed",2,None,None,"done",4))
        self.assertEqual([e[2] for e in final["events"]],["task.created","task.claimed","task.claimed","task.completed"])
        self.assertEqual(f.run("inspect","postexpiry"),["STATE completed 2 original 4"])
        self.assertEqual(f.snapshot(), final)

    def test_kill_uncommitted_writer_no_event_gap(self):
        f = self.fixture
        held = f.start("hold")
        marker(held,"HELD")
        baseline = f.snapshot()
        self.assertEqual((baseline["seq"],baseline["revision"],baseline["text"]),(1,1,"original"))
        second = f.start("update")
        marker(second,"START")
        with self.assertRaises(subprocess.TimeoutExpired):
            second.wait(timeout=0.15)
        # Real abrupt process crash while both mutation and event are uncommitted.
        held.kill()
        held.communicate(timeout=5)
        self.assertEqual(held.returncode,-signal.SIGKILL)
        f.result(second)
        restarted = f.snapshot()
        self.assertEqual((restarted["seq"],restarted["revision"],restarted["text"]),(2,2,"committed"))
        self.assertEqual([e[1] for e in restarted["events"]],["created","update"])
        self.assertEqual(f.run("inspect"),["STATE ready 0 committed 2"])

    def test_commit_order_and_stable_reader_snapshot(self):
        f = self.fixture
        held = f.start("hold")
        marker(held,"HELD")
        with f.open_reader() as reader:
            before = f.snapshot(reader)
            second = f.start("update")
            marker(second,"START")
            with self.assertRaises(subprocess.TimeoutExpired):
                second.wait(timeout=0.15)
            # EOF allows the first real write callback to return and commit.
            f.result(held)
            f.result(second)
            stayed = f.snapshot(reader)
            self.assertEqual(stayed,before)
        after = f.snapshot()
        self.assertEqual((after["seq"],after["revision"],after["text"]),(3,3,"committed"))
        self.assertEqual([e[1] for e in after["events"]],["created","pending","update"])

@unittest.skipUnless(NATIVE, "NOT_RUN: actual D1 native adapter executable absent (set Q2_NATIVE)")
class NativeSQLite(Cases, unittest.TestCase):
    backend = "D1_NATIVE"

@unittest.skipUnless(PG_DSN and PG_FIXTURE_DIR, "NOT_RUN: disposable PostgreSQL fixture server not supplied")
class PostgresSQLFixture(Cases, unittest.TestCase):
    backend = "PG_SQL_FIXTURE"

if __name__ == "__main__":
    if os.environ.get("Q2_REQUIRE_NATIVE") == "1" and not NATIVE:
        raise SystemExit("NOT_RUN: required actual native D1 adapter missing")
    if os.environ.get("Q2_REQUIRE_PG") == "1" and not (PG_DSN and PG_FIXTURE_DIR):
        raise SystemExit("NOT_RUN: required PostgreSQL SQL fixture cluster missing")
    print("Q2 actual D1 native process tests and PG SQL fixture only; integrated D2/D3/B4/E1 NOT_RUN.", flush=True)
    unittest.main(verbosity=2)
