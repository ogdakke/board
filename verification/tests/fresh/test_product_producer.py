"""Pure producer boundary tests; no actual native/provider evidence."""
import pathlib
import sys
import unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[2]/"fresh"))
import product_producer as p
import gate as g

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
if __name__=="__main__":unittest.main()
