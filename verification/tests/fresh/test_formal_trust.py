"""Pure fail-closed tests of direct needs binding (never a release result)."""
import pathlib
import sys
import unittest
ROOT=pathlib.Path(__file__).resolve().parents[2].parent
sys.path.insert(0,str(ROOT/"verification/fresh"))
import gate as g
import formal_trust as t
class Controls(unittest.TestCase):
    def setUp(self):
        self.jobs=g.read_json(ROOT/"verification/fresh/policy.json")["jobs"]
        self.env={"GITHUB_ACTIONS":"true","GITHUB_REF":"refs/heads/main","GITHUB_EVENT_NAME":"workflow_dispatch",
                  "GITHUB_SHA":"b"*40,"GITHUB_REPOSITORY":"ogdakke/plasma","GITHUB_RUN_ID":"12","GITHUB_RUN_ATTEMPT":"1",
                  "BUILD_RESULT":"success","BUILD_ID":"99","BUILD_ARCHIVE":"sha256:"+"a"*64,"BUILD_MANIFEST":"c"*64}
    def test_only_actual_needs(self):
        trust,missing=t.derive(self.env,self.jobs)
        self.assertEqual(set(trust["artifacts"]),{"build"})
        self.assertEqual(set(missing),set(self.jobs)-{"build"})
        self.assertEqual(trust["artifacts"]["build"]["artifactId"],99)
    def test_failed_producer_not_placeholder(self):
        self.env["BUILD_RESULT"]="failure"
        trust,missing=t.derive(self.env,self.jobs);self.assertEqual(trust["artifacts"],{});self.assertEqual(set(missing),set(self.jobs))
    def test_bad_output_omitted_and_blocked(self):
        self.env["BUILD_MANIFEST"]="not-a-digest"
        trust,missing=t.derive(self.env,self.jobs);self.assertEqual(trust["artifacts"],{});self.assertIn("build",missing)
    def test_push_cannot_emit_formal_trust(self):
        self.env["GITHUB_EVENT_NAME"]="push"
        with self.assertRaises(g.GateError):t.derive(self.env,self.jobs)
    def test_nonmain_rejected(self):
        self.env["GITHUB_REF"]="refs/heads/verify/x"
        with self.assertRaises(g.GateError):t.derive(self.env,self.jobs)
    def test_explicit_private_context_distinct_runner(self):
        self.env.update(GITHUB_REPOSITORY=g.PRIVATE_REPOSITORY,GITHUB_REPOSITORY_ID="1516849799",PLASMA_PRIVATE_REPO_ID="1516849799",PLASMA_FIXTURE_SCOPE=g.PRIVATE_SCOPE,PLASMA_SOURCE_SHA="a"*40)
        trust,missing=t.derive(self.env,self.jobs)
        self.assertEqual(trust["candidate"],"a"*40);self.assertEqual(trust["runnerSha"],"b"*40)
        self.assertEqual(trust["artifacts"]["build"]["name"],"plasma-private-fresh-build-"+"a"*40+"-12-1")
        self.assertEqual(set(missing),set(self.jobs)-{"build"})
    def test_private_context_incomplete_refused(self):
        self.env["GITHUB_REPOSITORY"]=g.PRIVATE_REPOSITORY
        with self.assertRaises((g.GateError,KeyError)):t.derive(self.env,self.jobs)
if __name__=="__main__":unittest.main(verbosity=2)
