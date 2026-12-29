"""Real Blood adapter -> isolated Python helper over anonymous pipes."""
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import parse_qs, urlsplit
from test_helper import h, CONFIG, HELPER, WireFixture

BINARY = os.environ.get("A1_NATIVE_PROBE")


@unittest.skipUnless(BINARY, "set A1_NATIVE_PROBE to compiled native adapter fixture")
class NativeIPC(unittest.TestCase):
    def setUp(self):
        self.browser = h.random_token()
        provider = h.Provider(h.Config.load(CONFIG), WireFixture([]))
        start = provider.start({"browserBinding":self.browser,"intent":"signIn","initiatingUserId":None})
        self.attempt = start["attempt"]
        self.state = parse_qs(urlsplit(start["authorizationUrl"]).query)["state"][0]
        prepared = provider.prepare({"attempt": self.attempt,"returnedState":self.state,"browserBinding":self.browser})["consume"]
        self.payload = {"config":CONFIG,"attempt": self.attempt,"returnedState":self.state,"browserBinding":self.browser,
                        "consumption":{**prepared,"consumedAt":int(time.time())}}

    def call(self, operation, payload=None, helper=HELPER, python=sys.executable):
        p = subprocess.run([BINARY, python, str(helper), operation], input=json.dumps(payload or self.payload).encode(),
                           capture_output=True, timeout=25,
                           env={**os.environ,"BOARD_A1_POISON":"must-not-reach-child"})
        self.assertEqual(p.returncode, 0, (p.returncode, p.stderr))
        self.assertEqual(p.stderr, b"")
        return p.stdout.decode()

    def test_native_binding_generation_and_valid_offline_prepare(self):
        self.assertEqual(self.call("binding"), "OK")
        self.assertEqual(self.call("prepare"), "OK")
        self.assertEqual(self.call("digest"), "OK")
        self.assertEqual(self.call("digest", {**self.payload,"returnedState":"invalid"}), "LOGIN_REPLAY")

    def test_bad_state_bad_config_and_consume_proof_fail_closed(self):
        self.assertEqual(self.call("prepare", {**self.payload,"returnedState":h.random_token()}), "LOGIN_REPLAY")
        self.assertEqual(self.call("binding", {**self.payload,"config":{**CONFIG,"sessionKey":"invalid"}}), "INVALID_INPUT")
        self.assertEqual(self.call("exchange", {**self.payload,"consumption":{**self.payload["consumption"],"attemptId":h.random_token()}}), "LOGIN_REPLAY")

    def test_missing_program_malformed_output_bounded_output_and_no_inherited_env(self):
        self.assertEqual(self.call("binding", python="/nonexistent-python-for-board-test"), "AUTH_UNAVAILABLE")
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/"test-only.py"
            path.write_text("import sys; sys.stdin.buffer.read(); print('garbage')")
            self.assertEqual(self.call("binding", helper=path), "AUTH_UNAVAILABLE")
            path.write_text("import sys; sys.stdin.buffer.read(); sys.stdout.write('x' * 200000); sys.stdout.flush()")
            self.assertEqual(self.call("binding", helper=path), "AUTH_UNAVAILABLE")
            path.write_text("import json, os, sys; sys.stdin.buffer.read(); assert 'BOARD_A1_POISON' not in os.environ; print(json.dumps({'ok':False,'error':'LOGIN_REPLAY'}))")
            self.assertEqual(self.call("binding", helper=path), "LOGIN_REPLAY")

    @unittest.skipUnless(os.environ.get("A1_TEST_TIMEOUT"), "optional actual 20 s hard process budget")
    def test_hung_child_budget_kills_and_reaps(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/"test-only.py"
            # pid file is synthetic fixture, not user data. The real helper never writes files.
            pidfile = Path(td)/"pid"
            path.write_text(f"import os, sys, time; sys.stdin.buffer.read(); open({str(pidfile)!r},'w').write(str(os.getpid())); time.sleep(60)")
            started = time.monotonic()
            self.assertEqual(self.call("binding", helper=path), "AUTH_UNAVAILABLE")
            self.assertLess(time.monotonic()-started, 24)
            pid = int(pidfile.read_text())
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    @unittest.skipUnless(os.environ.get("A1_LIVE_GOOGLE_METADATA"), "optional public discovery and JWKS, no OAuth credentials transmitted")
    def test_public_google_metadata_readiness(self):
        self.assertEqual(self.call("ready"), "OK")


if __name__ == "__main__":
    unittest.main(verbosity=2)
