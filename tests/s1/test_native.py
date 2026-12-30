"""Black-box checks against actual Blood S1 driver, not a Python implementation."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

BINARY = os.environ.get("S1_NATIVE")
KEY = "objects/v1/ab/ab000000000000000000000000000000"
KEY2 = "objects/v1/ab/ab000000000000000000000000000001"
MAX_BYTES = 100 * 1024 * 1024
FRAME = 48

def data(size):
    block = bytes((i * 17 + 13) % 256 for i in range(256))
    return block * (size // 256) + block[:size % 256]

def digest(size):
    block = data(65536)
    sha = hashlib.sha256()
    for _ in range(size // len(block)):
        sha.update(block)
    sha.update(block[:size % len(block)])
    return sha.hexdigest()

class S1Native(unittest.TestCase):
    def setUp(self):
        if not BINARY:
            self.fail("Set S1_NATIVE to the compiled real native harness; do not silently skip")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "store"

    def call(self, *args, root=None, error=None, timeout=30):
        result = subprocess.run([BINARY, str(root or self.root), *map(str, args)],
                                capture_output=True, timeout=timeout)
        if error is None:
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        else:
            self.assertEqual(result.returncode, 1, (result.returncode, result.stderr))
            self.assertEqual(result.stderr.decode().strip(), error)
        return result.stdout

    def put(self, key, size, limit=None, sha="-", declared="-", **kw):
        return self.call("put", key, size, size or 1 if limit is None else limit, declared, sha, **kw)

    def committed(self, key=KEY):
        return self.root / key

    def no_stage(self):
        self.assertEqual(list((self.root / ".staging").iterdir()), [])

    def test_startup_ready_and_random_keys(self):
        self.call("ready")
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.root / ".board-blob.lock").stat().st_mode & 0o777, 0o600)
        self.no_stage()
        self.assertFalse(any(p.is_file() for p in (self.root / "objects" / "v1").rglob("*")))
        keys = [self.call("key").decode() for _ in range(8)]
        self.assertEqual(len(set(keys)), 8)
        for k in keys:
            self.assertRegex(k, r"^objects/v1/[0-9a-f]{2}/[0-9a-f]{32}$")
            self.assertEqual(k[11:13], k[14:16])

    def test_multichunk_restart_range_and_delete(self):
        size = 123456
        sha = digest(size)
        meta = f"{size} {sha}\n".encode()
        self.assertEqual(self.put(KEY, size, sha=sha, declared=size), meta)
        self.assertEqual(self.committed().stat().st_size, FRAME + size)
        self.assertEqual(self.committed().stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.committed().parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.call("stat", KEY), meta)
        self.assertEqual(self.call("read", KEY, size, sha), data(size))
        self.assertEqual(self.call("read", KEY, size, sha, 1000, 3002), data(size)[1000:4002])
        self.assertEqual(self.call("read", KEY, size, sha, size-1, 1), data(size)[-1:])
        self.put(KEY, 5, error="ALREADY_EXISTS")
        self.assertEqual(self.call("read", KEY, size, sha), data(size))
        self.call("delete", KEY)
        self.call("delete", KEY)
        self.call("stat", KEY, error="NOT_FOUND")
        self.no_stage()

    def test_empty_and_invalid_ranges_metadata(self):
        sha = digest(0)
        self.assertEqual(self.put(KEY, 0, declared=0, sha=sha), f"0 {sha}\n".encode())
        self.assertEqual(self.call("read", KEY, 0, sha), b"")
        self.call("read", KEY, 0, sha, 0, 1, error="INVALID_RANGE")
        self.call("delete", KEY)
        self.put(KEY, 5)
        sha = digest(5)
        for offset, length in ((0, 0), (5, 1), (4, 2), (2**64-1, 1), (1, 2**64-1)):
            self.call("read", KEY, 5, sha, offset, length, error="INVALID_RANGE")
        self.call("read", KEY, 6, sha, error="CORRUPT")
        self.call("read", KEY, 5, "0"*64, error="CORRUPT")

    def test_limits_wrong_hash_length_cancel_source_error_and_retry(self):
        self.put(KEY, 2049, limit=2048, error="LIMIT_EXCEEDED")
        self.put(KEY, 1, limit=MAX_BYTES+1, error="LIMIT_EXCEEDED")
        self.put(KEY, 2, limit=4, declared=3, error="INVALID_CONTENT")
        self.put(KEY, 2, limit=4, declared=5, error="LIMIT_EXCEEDED")
        self.put(KEY, 2, sha="0"*64, error="INVALID_CONTENT")
        self.put(KEY, 2, sha="A"*64, error="INVALID_CONTENT")
        for op, code in (("cancel","CANCELLED"), ("source_error","UNAVAILABLE"),
                         ("bad_chunk","INVALID_CONTENT"), ("deadline","UNAVAILABLE")):
            self.call(op, KEY, error=code)
            self.call("stat", KEY, error="NOT_FOUND")
            self.no_stage()
        self.put(KEY, 2048, sha=digest(2048))
        self.call("cancel_read", KEY)
        self.assertEqual(self.call("read", KEY, 2048, digest(2048)), data(2048))

    def test_maximum_payload_boundary(self):
        sha = digest(MAX_BYTES)
        self.assertEqual(self.put(KEY, MAX_BYTES, sha=sha, declared=MAX_BYTES, timeout=60),
                         f"{MAX_BYTES} {sha}\n".encode())
        self.assertEqual(self.call("read", KEY, MAX_BYTES, sha, MAX_BYTES-997, 997), data(1024)[27:])
        proc = subprocess.Popen([BINARY, str(self.root), "read", KEY, str(MAX_BYTES), sha],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            actual = hashlib.sha256()
            count = 0
            while True:
                block = proc.stdout.read(65536)
                if not block: break
                actual.update(block)
                count += len(block)
                self.assertLessEqual(count, MAX_BYTES)
            self.assertEqual(proc.wait(timeout=30), 0, proc.stderr.read())
            self.assertEqual(count, MAX_BYTES)
            self.assertEqual(actual.hexdigest(), sha)
        finally:
            if proc.poll() is None: proc.kill()
            proc.communicate(timeout=5)
        self.put(KEY2, MAX_BYTES+1, limit=MAX_BYTES, error="LIMIT_EXCEEDED", timeout=60)
        self.call("stat", KEY2, error="NOT_FOUND")
        self.no_stage()

    def test_real_threaded_duplicate_create(self):
        self.call("race", KEY, timeout=15)
        self.assertEqual(self.call("read", KEY, 4096, digest(4096)), data(4096))
        self.no_stage()

    def test_staging_budget_and_concurrency_release(self):
        self.call("quota", KEY)
        self.call("concurrency", KEY2)
        self.assertEqual(self.call("stat", KEY), f"0 {digest(0)}\n".encode())
        self.assertEqual(self.call("stat", KEY2), f"0 {digest(0)}\n".encode())
        self.no_stage()

    def test_invalid_key_paths_and_nul(self):
        for key in ("../escape", "/tmp/file", "objects/v1/ab/../escape", KEY+"/",
                    KEY.replace("/ab/", "/ac/"), KEY.replace("ab000", "AB000"),
                    KEY.replace("objects", "objｅcts"), KEY.replace("/", "\\"),
                    KEY.replace("/ab/", "/%61b/"), KEY[:-1], KEY+"0"):
            self.put(key, 1, error="INVALID_KEY")
            self.call("stat", key, error="INVALID_KEY")
            self.call("delete", key, error="INVALID_KEY")
        self.call("nul_key")
        self.no_stage()

    def test_root_component_symlinks_permissions_and_foreign_paths(self):
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir(mode=0o700)
        sentinel = outside / "sentinel"
        sentinel.write_bytes(b"keep")
        self.root.symlink_to(outside, target_is_directory=True)
        self.call("ready", error="CORRUPT")
        self.root.unlink()
        self.root.mkdir(mode=0o755)
        self.call("ready", error="FORBIDDEN")
        self.root.chmod(0o700)
        self.call("ready")
        self.call("ready", root=outside / "new")
        # A symlink in an ancestor, rather than only final pathname, is also refused.
        alias = Path(self.tmp.name) / "alias"
        alias.symlink_to(outside, target_is_directory=True)
        self.call("ready", root=alias / "new", error="CORRUPT")
        unsafe = Path(self.tmp.name) / "unsafe"
        unsafe.mkdir(mode=0o700)
        unsafe.chmod(0o777)
        self.call("ready", root=unsafe / "new", error="FORBIDDEN")
        self.assertEqual(sentinel.read_bytes(), b"keep")
        poisoned = Path(self.tmp.name) / "poisoned-root"
        poisoned.mkdir(mode=0o700)
        (poisoned / ".board-blob.lock").symlink_to(sentinel)
        self.call("ready", root=poisoned, error="CORRUPT")
        self.assertEqual(sentinel.read_bytes(), b"keep")

    def test_shard_final_symlink_fifo_and_permissions(self):
        self.call("ready")
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir(mode=0o700)
        victim = outside / "victim"
        victim.write_bytes(b"keep me")
        victim.chmod(0o600)
        shard = self.committed().parent
        # Probe readiness may randomly have created this shard; clear if empty.
        if shard.exists():
            shard.rmdir()
        shard.symlink_to(outside, target_is_directory=True)
        self.put(KEY, 1, error="CORRUPT")
        self.call("stat", KEY, error="CORRUPT")
        self.call("delete", KEY, error="CORRUPT")
        shard.unlink()
        shard.mkdir(mode=0o700)
        self.committed().symlink_to(victim)
        self.put(KEY, 1, error="CORRUPT")
        self.call("stat", KEY, error="CORRUPT")
        self.call("delete", KEY, error="CORRUPT")
        self.committed().unlink()
        os.mkfifo(self.committed(), 0o600)
        self.call("stat", KEY, error="CORRUPT", timeout=2)
        self.call("delete", KEY, error="CORRUPT", timeout=2)
        self.committed().unlink()
        self.put(KEY, 10)
        self.committed().chmod(0o644)
        self.call("stat", KEY, error="FORBIDDEN")
        self.call("delete", KEY, error="FORBIDDEN")
        self.committed().chmod(0o600)
        shard.chmod(0o755)
        self.call("stat", KEY, error="FORBIDDEN")
        self.no_stage()
        self.assertEqual(victim.read_bytes(), b"keep me")

    def test_corruption_full_read_and_malformed_frame(self):
        self.put(KEY, 4096)
        with self.committed().open("r+b") as f:
            f.seek(FRAME + 4095)
            f.write(b"\x00")
            f.flush()
            os.fsync(f.fileno())
        self.assertEqual(self.call("read", KEY, 4096, digest(4096), 0, 16), data(16))
        partial = self.call("read", KEY, 4096, digest(4096), error="CORRUPT")
        self.assertGreater(len(partial), 0)
        self.assertLess(len(partial), 4096)
        with self.committed().open("ab") as f:
            f.write(b"x")
        self.call("stat", KEY, error="CORRUPT")
        self.call("delete", KEY, error="CORRUPT")
        self.call("read", KEY, 4096, digest(4096), error="CORRUPT")
        with self.committed().open("wb") as f:
            f.write(b"malformed")
        self.put(KEY, 1, error="CORRUPT")
        self.no_stage()

    def test_delete_while_reader_already_open(self):
        self.assertEqual(self.call("delete_open", KEY), data(4096))
        self.call("stat", KEY, error="NOT_FOUND")
        self.no_stage()

    def test_real_process_interruption_and_stable_lock(self):
        self.call("ready")
        lock_inode = (self.root / ".board-blob.lock").stat().st_ino
        proc = subprocess.Popen([BINARY, str(self.root), "interrupt", KEY],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            until = time.monotonic() + 8
            while time.monotonic() < until:
                listing = list((self.root / ".staging").iterdir())
                if listing and listing[0].stat().st_size > FRAME:
                    break
                self.assertIsNone(proc.poll(), proc.stderr.read() if proc.poll() is not None else "")
                time.sleep(0.01)
            else:
                self.fail("interrupted native upload never reached staging bytes")
            self.assertFalse(self.committed().exists())
            self.call("ready", error="RESOURCE_EXHAUSTED")
        finally:
            proc.kill()
            proc.communicate(timeout=5)
        self.call("ready")
        self.assertEqual((self.root / ".board-blob.lock").stat().st_ino, lock_inode)
        self.no_stage()
        self.call("stat", KEY, error="NOT_FOUND")
        self.put(KEY, 123)

    def test_recovery_hardlink_and_unknown_stage_name(self):
        self.put(KEY, 123)
        stage = self.root / ".staging" / ("s-" + "0"*32)
        os.link(self.committed(), stage)
        self.call("ready")
        self.no_stage()
        self.assertEqual(self.call("read", KEY, 123, digest(123)), data(123))
        unknown = self.root / ".staging" / "unmanaged"
        unknown.write_bytes(b"keep")
        unknown.chmod(0o600)
        self.call("ready", error="CORRUPT")
        self.assertEqual(unknown.read_bytes(), b"keep")
        unknown.unlink()
        outside = Path(self.tmp.name) / "outside"
        outside.write_bytes(b"keep")
        stage.symlink_to(outside)
        self.call("ready", error="CORRUPT")
        self.assertTrue(stage.is_symlink())
        self.assertEqual(outside.read_bytes(), b"keep")

if __name__ == "__main__":
    unittest.main()
