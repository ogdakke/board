"""Run exact production Blood/C FFI, with independent hashlib and AESGCM vectors."""
import base64
import hashlib
import os
import pathlib
import subprocess
import tempfile
import unittest

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

BIN = os.environ["A0_NATIVE"]
def enc(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def dec(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
def run(*a, reject=False):
    p = subprocess.run([BIN, *a], capture_output=True, timeout=5)
    if reject:
        assert p.returncode == 1 and p.stdout == b"", p
        assert p.stderr.strip() in (b"INVALID_INPUT", b"UNSAFE_AUTH_INSTALLATION"), p
    else:
        assert p.returncode == 0 and p.stderr == b"", p
    return p.stdout.decode()

class Native(unittest.TestCase):
    def test_digest(self):
        token = enc(bytes(range(32)))
        for op, prefix in [("digest", b""), ("access", b"board-mcp:access\0"), ("code", b"board-mcp:code\0")]:
            self.assertEqual(run(op, token), hashlib.sha256(prefix + token.encode()).hexdigest())
            for bad in [token+"=", token[:-1]+"9", token[:-1], "A"*42+"B", token+"A", "+"*43]:
                run(op, bad, reject=True)
        for value in ["", "abc", "éö", "a"*65536]:
            self.assertEqual(run("hash", value), hashlib.sha256(value.encode()).hexdigest())
    def test_random(self):
        t = [run("random") for _ in range(64)]
        self.assertEqual(len(set(t)), len(t))
        for x in t:
            self.assertNotEqual(x[0], "-")
            self.assertEqual(len(dec(x)), 32)
            self.assertEqual(enc(dec(x)), x)
    def test_equal(self):
        a = "a"*64
        self.assertEqual(run("equal", a, a), "yes")
        for b in ["a"*63+"b", "b"+"a"*63, a.upper(), a+"a", a[:-1], "z"*64]:
            self.assertEqual(run("equal", a, b), "no")
    def test_cursor(self):
        key = bytes(range(32))
        textkey = enc(key)
        payload = "board:principal=fixture:position=42"
        aad = b"board/events/cursor/v1\0"
        wire = run("seal", textkey, payload)
        raw = dec(wire)
        self.assertEqual(raw[0], 1)
        self.assertEqual(AESGCM(key).decrypt(raw[1:13], raw[13:], aad), payload.encode())
        self.assertEqual(run("open", textkey, wire), payload)
        self.assertNotEqual(run("seal", textkey, payload), wire)
        nonce = bytes(range(12))
        external = enc(b"\x01"+nonce+AESGCM(key).encrypt(nonce, payload.encode(), aad))
        self.assertEqual(run("open", textkey, external), payload)
        for at in [0, 1, 13, len(raw)-1]:
            bad = bytearray(raw); bad[at] ^= 1
            run("open", textkey, enc(bad), reject=True)
        run("open", enc(b"z"*32), wire, reject=True)
        run("open", textkey, wire+"=", reject=True)
        run("open", textkey, "A"*5501, reject=True)
        run("seal", textkey, "", reject=True)
        run("seal", textkey, "a"*4097, reject=True)
        self.assertEqual(run("open", textkey, run("seal", textkey, "a"*4096)), "a"*4096)
    def test_installation(self):
        # The runner must be under a trusted, non-group/world-writable directory,
        # not /tmp or a symlink.
        with tempfile.TemporaryDirectory(dir=os.environ["A0_FIXTURE_ROOT"]) as temp:
            root = pathlib.Path(temp)
            py = root / "python"; py.write_text("fixture"); py.chmod(0o700)
            helper = root / "helper.py"; helper.write_text("fixture")
            run("tree", str(root)); run("install", str(py), str(helper))
            py.chmod(0o600); run("install", str(py), str(helper), reject=True)
            py.chmod(0o700)
            helper.chmod(0o666); run("tree", str(root), reject=True)
            helper.chmod(0o644)
            link = root / "link"; link.symlink_to(helper)
            run("tree", str(root), reject=True); run("install", str(py), str(link), reject=True)
            link.unlink()
            fifo = root / "fifo"; os.mkfifo(fifo)
            run("tree", str(root), reject=True); fifo.unlink()
            run("tree", str(root)+"/../"+root.name, reject=True)
            root.chmod(0o777); run("tree", str(root), reject=True); root.chmod(0o700)
            if os.stat(root).st_uid != 0:
                run("prod-tree", str(root), reject=True)

if __name__ == "__main__":
    unittest.main()
