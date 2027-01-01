"""Pure producer boundary tests; no actual native/provider evidence."""
import ast
import pathlib
import stat
import tempfile
import sys
import unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[2]/"fresh"))
import product_producer as p
import gate as g
import oci_clean_install as o

ROOT=pathlib.Path(__file__).resolve().parents[3]

class Controls(unittest.TestCase):
    def test_exact_fresh_summary(self):
        for lane in p.LANES:
            line=f"{lane} {p.MARKER}\n"
            self.assertEqual(p.observed_success(lane,0,line),line)
    def test_failure_even_with_marker(self):
        with self.assertRaises(g.GateError):p.observed_success("pg-s3",1,"pg-s3 "+p.MARKER+"\n")
    def test_missing_marker(self):
        with self.assertRaises(g.GateError):p.observed_success("pg-s3",0,"")
    def test_wrong_provider(self):
        with self.assertRaises(g.GateError):p.observed_success("pg-s3",0,"pg-local "+p.MARKER+"\n")
    def test_raw_transcript_refused(self):
        with self.assertRaises(g.GateError):p.observed_success("pg-s3",0,"raw\npg-s3 "+p.MARKER+"\n")
    def test_duplicate_marker_refused(self):
        with self.assertRaises(g.GateError):p.observed_success("pg-s3",0,("pg-s3 "+p.MARKER+"\n")*2)
    def test_unknown_case(self):
        with self.assertRaises(g.GateError):p.observed_success("q3",0,"q3 "+p.MARKER+"\n")
    def test_invalid_provider_matrix_is_nonempty_and_redacted_log_is_exact(self):
        valid, cases = p.invalid_provider_cases()
        self.assertIn("BOARD_GOOGLE_CLIENT_ID", valid)
        names = [c[0] for c in cases]
        self.assertEqual(len(names), 6)
        self.assertIn("postgres-invalid-scheme", names)
        self.assertIn("storage-invalid-provider-no-fallback".replace("-provider-no-fallback", "-driver"), names)
        log = p.invalid_provider_expected_log(names)
        self.assertTrue(log.startswith(p.INVALID_PROVIDER_HEADER + "\n"))
        self.assertIn("no-fallback files-created=0 redacted=true", log)
        for secret in p.INVALID_PROVIDER_SECRETS:
            self.assertNotIn(secret, log)

    def test_oci_signed_helper_patch_matches_current_fixture(self):
        # Source-only check, no provider, native service or Docker execution.
        source=(ROOT/'tests/a2/helper_fixture.py').read_text()
        marker='        if (method, url) == ("GET", self.jwks) and self.key is not None:\n            return {"keys": [self.key.as_dict(private=False)]}'
        patched='        if (method, url) == ("GET", self.jwks):\n            if self.key is not None:\n                return {"keys": [self.key.as_dict(private=False)]}\n            return {"keys": [json.loads((root / "ready-jwk.json").read_text())]}'
        with tempfile.TemporaryDirectory() as tmp:
            dest=pathlib.Path(tmp)/'helper.py'
            o.google_fixture(ROOT,dest)
            result=dest.read_text()
            self.assertEqual(source.count(marker),1)
            self.assertEqual(result,source.replace(marker,patched).replace('(root / "exchanges.log")','Path("/tmp/plasma-oci-fixture-exchanges.log")'))
            ast.parse(result)
            self.assertEqual(stat.S_IMODE(dest.stat().st_mode),0o644)
    def test_oci_signed_helper_patch_refuses_changed_or_ambiguous_source(self):
        source=(ROOT/'tests/a2/helper_fixture.py').read_text()
        marker='        if (method, url) == ("GET", self.jwks) and self.key is not None:\n            return {"keys": [self.key.as_dict(private=False)]}'
        self.assertEqual(source.count(marker),1)
        variants=(source.replace(marker,marker.replace('self.jwks','h.JWKS')),
                  source.replace(marker,marker+'\n'+marker),
                  source.replace('(root / "exchanges.log")','(root / "changed.log")'))
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);path=root/'tests/a2/helper_fixture.py';path.parent.mkdir(parents=True)
            dest=root/'helper.py'
            for changed in variants:
                path.write_text(changed)
                with self.assertRaisesRegex(g.GateError,'signed Google fixture source changed'):
                    o.google_fixture(root,dest)
                self.assertFalse(dest.exists())
if __name__=="__main__":unittest.main()
