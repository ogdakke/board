#!/usr/bin/env python3
"""C8 SQLite contract probe, not production Board implementation.

Run: python3 -m unittest discover -s tests/c8 -p 'test_*.py' -v
No external packages; private temporary WAL databases; synthetic identifiers.
"""
import contextlib
import hashlib
import json
import secrets
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


class CursorInvalid(ValueError):
    pass


class CursorExpired(ValueError):
    pass


class CursorScopeChanged(ValueError):
    pass


class PermissionDenied(ValueError):
    pass


SCHEMA = """
CREATE TABLE stream_head(
    workspace TEXT PRIMARY KEY, head INTEGER NOT NULL DEFAULT 0,
    floor INTEGER NOT NULL DEFAULT 0, epoch INTEGER NOT NULL DEFAULT 1,
    CHECK (0 <= floor AND floor <= head)
);
CREATE TABLE membership(
    workspace TEXT, principal TEXT, channel TEXT,
    PRIMARY KEY (workspace, principal, channel)
);
CREATE TABLE messages(
    workspace TEXT, message_id TEXT, channel TEXT, version INTEGER,
    PRIMARY KEY (workspace,message_id)
);
CREATE TABLE event_log(
    workspace TEXT, position INTEGER, event_id TEXT UNIQUE,
    kind TEXT, channel TEXT, subject_id TEXT, version INTEGER,
    PRIMARY KEY (workspace,position)
);
-- Opaque cursor lookup is one permissible model; production C3/C6
-- can use a maintained AEAD-backed envelope instead.
CREATE TABLE cursors(
    token TEXT PRIMARY KEY, namespace TEXT, workspace TEXT,
    principal TEXT, delegation TEXT, filter_hash TEXT,
    epoch INTEGER, position INTEGER, expires_at INTEGER
);
"""


def canonical_filter(kinds=None):
    supported = {"message.created", "message.updated"}
    if kinds is not None and (not isinstance(kinds, (tuple, list))
                             or not kinds
                             or any(k not in supported for k in kinds)):
        raise ValueError("invalid_filter")
    values = tuple(sorted(set(kinds))) if kinds is not None else ()
    digest = hashlib.sha256(json.dumps(values).encode()).hexdigest()
    return values, digest


class Model:
    def __init__(self, path):
        self.path = path
        self.namespace = "probe-installation"
        with contextlib.closing(self.connect()) as db:
            self.assert_wal(db)
            db.executescript(SCHEMA)
            db.executemany("INSERT INTO stream_head(workspace) VALUES (?)",
                           [("w",), ("other",)])
            db.executemany("INSERT INTO membership VALUES (?,?,?)", [
                ("w", "alice", "public"), ("w", "bob", "public"),
                ("w", "bob", "private"), ("other", "alice", "public")
            ])

    def connect(self, timeout=5):
        return sqlite3.connect(self.path, isolation_level=None, timeout=timeout)

    @staticmethod
    def assert_wal(db):
        if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
            raise RuntimeError("WAL required for this probe")

    @staticmethod
    def append_in_tx(db, workspace, message, channel, kind="message.created"):
        """Caller acquired BEGIN IMMEDIATE before domain and append."""
        if not db.in_transaction:
            raise RuntimeError("transaction required")
        p = db.execute("SELECT head FROM stream_head WHERE workspace=?",
                       (workspace,)).fetchone()[0] + 1
        db.execute("INSERT INTO messages VALUES(?,?,?,1)",
                   (workspace, message, channel))
        eid = secrets.token_hex(16)
        db.execute("INSERT INTO event_log VALUES(?,?,?,?,?,?,1)",
                   (workspace, p, eid, kind, channel, message))
        db.execute("UPDATE stream_head SET head=? WHERE workspace=?",
                   (p, workspace))
        return eid

    def append(self, message, channel="public", workspace="w",
               kind="message.created"):
        with contextlib.closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            eid = self.append_in_tx(db, workspace, message, channel, kind)
            db.commit()
            return eid

    def raw(self, workspace="w"):
        with contextlib.closing(self.connect()) as db:
            db.execute("BEGIN")
            head = db.execute("SELECT head,floor FROM stream_head WHERE workspace=?",
                              (workspace,)).fetchone()
            positions = db.execute("SELECT position FROM event_log WHERE workspace=? ORDER BY position",
                                   (workspace,)).fetchall()
            messages = db.execute("SELECT message_id FROM messages WHERE workspace=? ORDER BY message_id",
                                  (workspace,)).fetchall()
            db.commit()
            return head, [r[0] for r in positions], [r[0] for r in messages]

    def _head_and_grants(self, db, workspace, principal):
        channels = {row[0] for row in db.execute(
            "SELECT channel FROM membership WHERE workspace=? AND principal=?",
            (workspace, principal))}
        if not channels:
            raise PermissionDenied()
        head, floor, epoch = db.execute(
            "SELECT head,floor,epoch FROM stream_head WHERE workspace=?",
            (workspace,)).fetchone()
        return head, floor, epoch, channels

    def checkpoint(self, workspace="w", principal="alice", delegation="direct",
                   kinds=None, retained=False):
        _, digest = canonical_filter(kinds)
        with contextlib.closing(self.connect()) as db:
            db.execute("BEGIN")
            head, floor, epoch, _ = self._head_and_grants(db, workspace, principal)
            db.commit()
        return self._issue(workspace, principal, delegation, digest,
                           epoch, floor if retained else head)

    def _issue(self, workspace, principal, delegation, digest, epoch, position):
        token = secrets.token_urlsafe(32)
        with contextlib.closing(self.connect()) as db:
            db.execute("INSERT INTO cursors VALUES(?,?,?,?,?,?,?,?,?)", (
                token, self.namespace, workspace, principal, delegation, digest,
                epoch, position, int(time.time()) + 86400))
        return token

    def poll(self, cursor, workspace="w", principal="alice", delegation="direct",
             kinds=None, scan_limit=256, event_limit=64, byte_limit=512*1024,
             before_delivery=None):
        kinds, digest = canonical_filter(kinds)
        if not (1 <= scan_limit <= 1024 and 1 <= event_limit <= 128 and byte_limit > 0):
            raise ValueError("invalid_limit")
        if not isinstance(cursor, str) or not 1 <= len(cursor) <= 128:
            raise CursorInvalid()
        with contextlib.closing(self.connect()) as db:
            db.execute("BEGIN")
            head, floor, epoch, channels = self._head_and_grants(db, workspace, principal)
            record = db.execute(
                "SELECT namespace,workspace,principal,delegation,filter_hash,epoch,position,expires_at "
                "FROM cursors WHERE token=?", (cursor,)).fetchone()
            if record is None or record[:5] != (
                self.namespace, workspace, principal, delegation, digest
            ):
                raise CursorInvalid()
            _, _, _, _, _, old_epoch, start, expires_at = record
            if old_epoch != epoch:
                raise CursorScopeChanged()
            if start < floor or expires_at <= int(time.time()):
                raise CursorExpired()
            if start > head:
                raise CursorInvalid()
            rows = db.execute(
                "SELECT position,event_id,kind,channel,subject_id,version "
                "FROM event_log WHERE workspace=? AND position>? AND position<=? "
                "ORDER BY position LIMIT ?", (workspace, start, head, scan_limit)).fetchall()
            # Fail closed on impossible physical holes.
            for index, row in enumerate(rows, start+1):
                if row[0] != index:
                    raise RuntimeError("event_log_hole")
            if len(rows) < min(scan_limit, head-start):
                raise RuntimeError("event_log_hole")
            out = []
            position = start
            total_bytes = 0
            for p, eid, kind, channel, subject, version in rows:
                if channel in channels and (not kinds or kind in kinds):
                    event = {"schemaVersion": 1, "id": eid, "kind": kind,
                             "workspaceId": workspace, "channelId": channel,
                             "subject": {"type": "message", "id": subject},
                             "data": {"version": version}}
                    nbytes = len(json.dumps(event).encode())
                    if nbytes > byte_limit and not out:
                        raise ValueError("batch_too_small")
                    if len(out) >= event_limit or total_bytes+nbytes > byte_limit:
                        break
                    out.append(event)
                    total_bytes += nbytes
                position = p
                if len(out) >= event_limit:
                    break
            db.commit()
        # Not a real network transport. Callback exercises grant-change race;
        # fresh epoch check rejects buffered result, not a stale snapshot.
        if before_delivery:
            before_delivery()
        with contextlib.closing(self.connect()) as db:
            _, _, current_epoch, current_channels = self._head_and_grants(db, workspace, principal)
            if current_epoch != epoch or any(e["channelId"] not in current_channels for e in out):
                raise CursorScopeChanged()
        # Internal has_more only. Never return raw positions or counts to wire.
        return out, self._issue(workspace, principal, delegation, digest, epoch, position), position < head

    def prune(self, floor, workspace="w"):
        with contextlib.closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            head, old = db.execute("SELECT head,floor FROM stream_head WHERE workspace=?",
                                   (workspace,)).fetchone()
            if not old <= floor <= head:
                raise ValueError("invalid floor")
            db.execute("DELETE FROM event_log WHERE workspace=? AND position<=?",
                       (workspace, floor))
            db.execute("UPDATE stream_head SET floor=? WHERE workspace=?", (floor, workspace))
            db.commit()

    def revoke(self, workspace, principal, channel):
        with contextlib.closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM membership WHERE workspace=? AND principal=? AND channel=?",
                       (workspace, principal, channel))
            db.execute("UPDATE stream_head SET epoch=epoch+1 WHERE workspace=?", (workspace,))
            db.commit()


class DurableEventsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.model = Model(str(Path(self.temp.name) / "probe.db"))

    def test_negative_control_unconstrained_sequence_loses_late_commit(self):
        # Model independent sequence allocation (outside mutation tx).
        # Two actual connections commit 2 before 1, so a naïve cursor skips 1.
        with contextlib.closing(self.model.connect()) as a, contextlib.closing(self.model.connect()) as b:
            allocated_a = 1
            allocated_b = 2
            b.execute("INSERT INTO event_log VALUES('w',?, 'b','message.created','public','b',1)",
                      (allocated_b,))
            cursor = b.execute("SELECT MAX(position) FROM event_log").fetchone()[0]
            self.assertEqual(cursor, 2)
            a.execute("INSERT INTO event_log VALUES('w',?, 'a','message.created','public','a',1)",
                      (allocated_a,))
            self.assertEqual(a.execute("SELECT position FROM event_log WHERE position>?",
                                       (cursor,)).fetchall(), [])
            self.assertEqual(a.execute("SELECT position FROM event_log ORDER BY position").fetchall(),
                             [(1,), (2,)])

    def test_two_writers_commit_order_and_reconnect(self):
        start = self.model.checkpoint()
        attempted = threading.Event()
        locked = threading.Event()
        with contextlib.closing(self.model.connect()) as first:
            first.execute("BEGIN IMMEDIATE")
            first_id = self.model.append_in_tx(first, "w", "one", "public")
            def second():
                # Prove explicit failure to acquire lock while first is open.
                with contextlib.closing(self.model.connect(timeout=0)) as blocked:
                    try:
                        blocked.execute("BEGIN IMMEDIATE")
                    except sqlite3.OperationalError as ex:
                        if ex.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                            raise
                        locked.set()
                    finally:
                        attempted.set()
                    if blocked.in_transaction:
                        blocked.rollback()
                        raise AssertionError("second writer escaped lock")
                return self.model.append("two")
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(second)
                try:
                    self.assertTrue(attempted.wait(5))
                    self.assertTrue(locked.is_set())
                    self.assertEqual(self.model.raw(), ((0, 0), [], []))
                    self.assertFalse(future.done())
                finally:
                    first.commit()
                second_id = future.result(timeout=5)
        self.assertEqual(self.model.raw(), ((2, 0), [1, 2], ["one", "two"]))
        page, cursor, more = self.model.poll(start)
        self.assertFalse(more)
        self.assertEqual([e["id"] for e in page], [first_id, second_id])
        # Each operation uses a new DB connection. Replaying a prior checkpoint
        # after losing a response produces identical event IDs, not new IDs.
        self.assertEqual(self.model.poll(start)[0], page)
        self.assertEqual(self.model.poll(cursor)[0], [])

    def test_rollback_restores_domain_head_and_log(self):
        start = self.model.checkpoint()
        with contextlib.closing(self.model.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            discarded = self.model.append_in_tx(db, "w", "discarded", "public")
            db.rollback()
        self.assertEqual(self.model.raw(), ((0, 0), [], []))
        committed = self.model.append("kept")
        self.assertNotEqual(discarded, committed)
        self.assertEqual(self.model.raw(), ((1, 0), [1], ["kept"]))
        self.assertEqual([e["id"] for e in self.model.poll(start)[0]], [committed])

    def test_empty_filtered_page_and_event_limit_no_skip(self):
        initial = self.model.checkpoint()
        self.model.append("hidden-1", "private")
        self.model.append("hidden-2", "private")
        one = self.model.append("visible-1")
        two = self.model.append("visible-2")
        events, next_cursor, more = self.model.poll(initial, scan_limit=2)
        self.assertEqual(events, [])
        self.assertTrue(more)  # Internal scan continuation, not a wire count.
        events, next_cursor, more = self.model.poll(next_cursor, event_limit=1)
        self.assertEqual([e["id"] for e in events], [one])
        self.assertTrue(more)
        events, _, more = self.model.poll(next_cursor, event_limit=1)
        self.assertEqual([e["id"] for e in events], [two])
        self.assertFalse(more)

    def test_filter_normalization_and_byte_bound(self):
        start = self.model.checkpoint(kinds=["message.created","message.updated","message.created"])
        a = self.model.append("one")
        b = self.model.append("two", kind="message.updated")
        canonical = ["message.updated","message.created"]
        full, _, _ = self.model.poll(start, kinds=canonical)
        self.assertEqual([x["id"] for x in full], [a,b])
        nbytes = len(json.dumps(full[0]).encode())
        first, next_cursor, more = self.model.poll(start, kinds=canonical, byte_limit=nbytes)
        self.assertEqual([e["id"] for e in first], [a])
        self.assertTrue(more)
        self.assertEqual([e["id"] for e in self.model.poll(next_cursor, kinds=canonical)[0]], [b])
        with self.assertRaises(ValueError):
            self.model.poll(start, kinds=["unknown"])
        with self.assertRaises(ValueError):
            self.model.poll(start, kinds=canonical, byte_limit=1)

    def test_retention_floor_equality_valid_explicit_expiry(self):
        old = self.model.checkpoint()
        self.model.append("one")
        at_floor = self.model.checkpoint()
        eid = self.model.append("two")
        self.model.prune(1)
        with self.assertRaises(CursorExpired):
            self.model.poll(old)
        self.assertEqual([e["id"] for e in self.model.poll(at_floor)[0]], [eid])
        self.assertEqual(self.model.raw(), ((2, 1), [2], ["one", "two"]))
        replay = self.model.checkpoint(retained=True)
        self.assertEqual([e["id"] for e in self.model.poll(replay)[0]], [eid])

    def test_retention_snapshot_and_restart_consistency(self):
        self.model.append("one")
        self.model.append("two")
        with contextlib.closing(self.model.connect()) as reader:
            reader.execute("BEGIN")
            self.assertEqual(reader.execute("SELECT head,floor FROM stream_head WHERE workspace='w'").fetchone(), (2,0))
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(self.model.prune, 1).result(timeout=5)
            self.assertEqual(reader.execute("SELECT position FROM event_log ORDER BY position").fetchall(), [(1,), (2,)])
            reader.commit()
        self.assertEqual(self.model.raw(), ((2,1), [2], ["one", "two"]))

    def test_binding_forgery_expiry_and_revocation(self):
        start = self.model.checkpoint(kinds=["message.created"], delegation="lease-identity")
        self.model.append("public-message")
        for changed in [
            {"workspace": "other"}, {"principal": "bob"},
            {"delegation": "different"}, {"kinds": ["message.updated"]},
        ]:
            options = {"kinds": ["message.created"], "delegation":"lease-identity"}
            options.update(changed)
            with self.assertRaises(CursorInvalid):
                self.model.poll(start, **options)
        with self.assertRaises(CursorInvalid):
            self.model.poll(start+"tampered", kinds=["message.created"], delegation="lease-identity")
        with self.assertRaises(PermissionDenied):
            self.model.poll(start, kinds=["message.created"], delegation="lease-identity",
                            before_delivery=lambda: self.model.revoke("w","alice","public"))
        with self.assertRaises(PermissionDenied):
            self.model.poll(start, kinds=["message.created"], delegation="lease-identity")

    def test_epoch_expansion_or_reduction_no_buffer_reuse(self):
        start = self.model.checkpoint(principal="bob")
        self.model.append("public-message")
        self.model.append("private-message", channel="private")
        with self.assertRaises(CursorScopeChanged):
            self.model.poll(start, principal="bob",
                            before_delivery=lambda: self.model.revoke("w","bob","private"))
        with self.assertRaises(CursorScopeChanged):
            self.model.poll(start, principal="bob")
        new = self.model.checkpoint(principal="bob", retained=True)
        visible, _, _ = self.model.poll(new, principal="bob")
        self.assertEqual([e["subject"]["id"] for e in visible], ["public-message"])
        self.assertNotIn("position", visible[0])
        self.assertNotIn("private-message", json.dumps(visible))

    def test_time_expiry_and_unknown_future_or_hole(self):
        start = self.model.checkpoint()
        expired = self.model.checkpoint()
        future = self.model.checkpoint()
        with contextlib.closing(self.model.connect()) as db:
            db.execute("UPDATE cursors SET expires_at=0 WHERE token=?", (expired,))
            db.execute("UPDATE cursors SET position=100 WHERE token=?", (future,))
        with self.assertRaises(CursorExpired):
            self.model.poll(expired)
        with self.assertRaises(CursorInvalid):
            self.model.poll(future)
        self.model.append("one")
        self.model.append("two")
        with contextlib.closing(self.model.connect()) as db:
            db.execute("DELETE FROM event_log WHERE position=1")
        with self.assertRaisesRegex(RuntimeError, "event_log_hole"):
            self.model.poll(start)


if __name__ == "__main__":
    unittest.main()

