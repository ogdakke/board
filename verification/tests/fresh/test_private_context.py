"""Synthetic V2 trust-boundary tests only. No private repo access or real evidence."""
import copy
import importlib.util
import os
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[2].parent
sys.path.insert(0,str(ROOT/"verification/fresh"))
import gate as g
import private_context as pc
S="a"*40;P="b"*40;RID=12345678;RUN=321;ATT=2
REPO="ogdakke/plasma-verification";WORKFLOW=".github/workflows/plasma-verification.yml"
def env():
    return {"GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":REPO,"GITHUB_REPOSITORY_ID":str(RID),
            "PLASMA_PRIVATE_REPO_ID":str(RID),"PLASMA_FIXTURE_SCOPE":"synthetic-only","PLASMA_SOURCE_SHA":S,
            "GITHUB_SHA":P,"GITHUB_REF":"refs/heads/main","GITHUB_WORKFLOW_REF":REPO+"/"+WORKFLOW+"@refs/heads/main",
            "GITHUB_WORKFLOW_SHA":P,"GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ID":str(RUN),
            "GITHUB_RUN_ATTEMPT":str(ATT),"GITHUB_TOKEN":"synthetic-test-not-secret"}
def metadata():
    repo={"id":RID,"full_name":REPO,"private":True,"visibility":"private","fork":False,"archived":False,
          "disabled":False,"owner":{"login":"ogdakke"}}
    run={"id":RUN,"run_attempt":ATT,"head_sha":P,"head_branch":"main","event":"workflow_dispatch",
         "path":WORKFLOW,"repository":repo.copy(),"head_repository":repo.copy()}
    art={"id":55,"name":f"plasma-private-fresh-build-{S}-{RUN}-{ATT}","expired":False,"digest":"sha256:"+"c"*64,
         "workflow_run":{"id":RUN,"head_sha":P,"head_branch":"main","repository_id":RID,"head_repository_id":RID}}
    return {"":repo,f"actions/runs/{RUN}":run,f"actions/runs/{RUN}/attempts/{ATT}/jobs?per_page=100":{"jobs":[{"name":"fresh-build","conclusion":"success"}]},
            "actions/artifacts/55":art}
def descriptor():
    return {"jobName":"fresh-build","artifactId":55,"name":f"plasma-private-fresh-build-{S}-{RUN}-{ATT}",
            "archiveSha256":"c"*64,"manifestSha256":"d"*64}
class PrivateControls(unittest.TestCase):
    def setUp(self):
        self.e=env();self.data=metadata();self.trust=pc.derive(S,self.e)
    def verifier(self):
        return g.PrivateGitHubRun(self.trust)
    def invoke(self,fn):
        with patch.dict(os.environ,self.e,clear=True),patch.object(g.PrivateGitHubRun,"get",side_effect=lambda key:self.data[key]):
            return fn()
    def test_explicit_private_runner_actual_metadata_shape(self):
        self.invoke(lambda:self.verifier().verify(descriptor()))
        self.assertEqual(self.trust["candidate"],S);self.assertEqual(self.trust["runnerSha"],P)
    def test_missing_approved_repo_id(self):
        self.e.pop("PLASMA_PRIVATE_REPO_ID")
        with self.assertRaises(g.GateError):pc.derive(S,self.e)
    def test_wrong_approved_repo_id(self):
        self.e["PLASMA_PRIVATE_REPO_ID"]="987"
        with self.assertRaises(g.GateError):pc.derive(S,self.e)
    def test_no_production_scope(self):
        self.e["PLASMA_FIXTURE_SCOPE"]="production"
        with self.assertRaises(g.GateError):pc.derive(S,self.e)
    def test_no_retag_candidate_to_runner(self):
        self.trust["candidate"]=P
        with self.assertRaises(g.GateError):g.check_trust(self.trust)
    def test_public_repo_never_admitted(self):
        self.data[""]["private"]=False
        with self.assertRaises(g.GateError):self.invoke(self.verifier)
    def test_internal_visibility_never_admitted(self):
        self.data[""]["visibility"]="internal"
        with self.assertRaises(g.GateError):self.invoke(self.verifier)
    def test_wrong_repo_id(self):
        self.data[""]["id"]+=1
        with self.assertRaises(g.GateError):self.invoke(self.verifier)
    def test_wrong_owner(self):
        self.data[""]["owner"]={"login":"other"}
        with self.assertRaises(g.GateError):self.invoke(self.verifier)
    def test_wrong_run_head(self):
        self.data[f"actions/runs/{RUN}"]["head_sha"]=S
        with self.assertRaises(g.GateError):self.invoke(self.verifier)
    def test_wrong_run_attempt(self):
        self.data[f"actions/runs/{RUN}"]["run_attempt"]=1
        with self.assertRaises(g.GateError):self.invoke(self.verifier)
    def test_wrong_workflow_source(self):
        self.data[f"actions/runs/{RUN}"]["path"]=".github/workflows/other.yml"
        with self.assertRaises(g.GateError):self.invoke(self.verifier)
    def test_wrong_run_repository(self):
        self.data[f"actions/runs/{RUN}"]["head_repository"]["id"]+=1
        with self.assertRaises(g.GateError):self.invoke(self.verifier)
    def test_wrong_event(self):
        self.e["GITHUB_EVENT_NAME"]="push"
        with self.assertRaises(g.GateError):self.invoke(self.verifier)
    def test_wrong_workflow_sha_env(self):
        self.e["GITHUB_WORKFLOW_SHA"]=S
        with self.assertRaises(g.GateError):self.invoke(self.verifier)
    def test_missing_token(self):
        self.e.pop("GITHUB_TOKEN")
        with self.assertRaises(g.GateError):self.invoke(self.verifier)
    def test_wrong_artifact_head(self):
        self.data["actions/artifacts/55"]["workflow_run"]["head_sha"]=S
        with self.assertRaises(g.GateError):self.invoke(lambda:self.verifier().verify(descriptor()))
    def test_wrong_artifact_repository(self):
        self.data["actions/artifacts/55"]["workflow_run"]["repository_id"]+=1
        with self.assertRaises(g.GateError):self.invoke(lambda:self.verifier().verify(descriptor()))
    def test_wrong_artifact_digest(self):
        self.data["actions/artifacts/55"]["digest"]="sha256:"+"d"*64
        with self.assertRaises(g.GateError):self.invoke(lambda:self.verifier().verify(descriptor()))
    def test_expired_artifact(self):
        self.data["actions/artifacts/55"]["expired"]=True
        with self.assertRaises(g.GateError):self.invoke(lambda:self.verifier().verify(descriptor()))
    def test_failed_producer(self):
        self.data[f"actions/runs/{RUN}/attempts/{ATT}/jobs?per_page=100"]["jobs"][0]["conclusion"]="failure"
        with self.assertRaises(g.GateError):self.invoke(lambda:self.verifier().verify(descriptor()))
    def test_visibility_changed_after_preflight(self):
        def run():
            v=self.verifier()
            self.data[""]["visibility"]="public"
            v.verify(descriptor())
        with self.assertRaises(g.GateError):self.invoke(run)
    def test_untrusted_remote_not_contacted(self):
        with patch.object(g,"check_checkout") as check,patch.object(g,"git",return_value="https://example.invalid/repo"):
            with self.assertRaises(g.GateError):g.check_private_source(ROOT,self.trust,final=True)
            check.assert_called_once_with(ROOT,S)
    def test_private_context_secret_exclusion(self):
        with patch.dict(os.environ,{**self.e,"AWS_SECRET_ACCESS_KEY":"synthetic","GOOGLE_CLIENT_SECRET":"synthetic"},clear=True):
            self.assertTrue({"GITHUB_TOKEN","AWS_SECRET_ACCESS_KEY","GOOGLE_CLIENT_SECRET"}.isdisjoint(pc.safe_env()))
    def test_common_cross_version_rejected(self):
        contracts,pins,tools=g.pins_for(ROOT)
        base={"schemaVersion":1,"kind":"build","productSha":S,"verificationSha":S,"checkoutSha":S,"runId":RUN,"runAttempt":ATT,
              "repository":"ogdakke/plasma","jobName":"fresh-build","contracts":contracts,"pins":pins,"toolchain":tools,"status":"pass"}
        m=g.Manifest("build",ROOT,{"jobName":"fresh-build"},base)
        with self.assertRaises(g.GateError):g.check_common(m,self.trust,contracts,pins,tools)
        v2={**base,"schemaVersion":2,**{k:self.trust[k] for k in g.PRIVATE_FIELDS}}
        g.check_common(g.Manifest("build",ROOT,{"jobName":"fresh-build"},v2),self.trust,contracts,pins,tools)
        public={k:v for k,v in self.trust.items() if k not in g.PRIVATE_FIELDS|{"schemaVersion"}}
        with self.assertRaises(g.GateError):g.check_common(g.Manifest("build",ROOT,{"jobName":"fresh-build"},v2),public,contracts,pins,tools)
    def test_private_name_explicit_source(self):
        self.assertEqual(g.expected_artifact_name(self.trust,"build"),descriptor()["name"])
    def synthetic_join(self):
        # Entirely synthetic fixture data authored for this test seam,
        # not retagged actual capture/producer evidence.
        from test_gate import Fixture
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        f=Fixture(pathlib.Path(tmp.name))
        trust=copy.deepcopy(self.trust)
        for slot,m in f.manifests.items():
            m.update(schemaVersion=2,runId=RUN,runAttempt=ATT,**{k:trust[k] for k in g.PRIVATE_FIELDS})
        # Synthetic v2 fixture explicitly represents the maintained runtime
        # artifact relation now required of real private F14 cases. This is
        # a boundary unit test, not an actual runtime or release attestation.
        runtime_id="native-expiry-fixture-runtime"
        runtime=f.products.pop("fixture-runtime");f.products[runtime_id]=runtime
        f.products["mutant"]["runtimeProduct"]=runtime_id
        f.policy["requiredChallenges"]["mutant"]["nativeFixture"]["runtime"]=runtime_id
        case=f.manifests["f14"]["cases"][0]
        ref=f.ref(runtime_id);case["relatedArtifacts"].append(ref)
        suffix=f"; verified native libpq SHA256={runtime['sha256']}; libpqVersion={runtime['libpqVersion']}"
        case["traceToolchain"]+=suffix
        trace=f.root/"f14"/case["trace"]
        import json
        rows=[json.loads(line) for line in trace.read_text().splitlines()]
        for row in rows:row["header"]["toolchain"]+=suffix
        trace.write_text("".join(json.dumps(row)+"\n" for row in rows));case["traceSha256"]=g.digest(trace)
        replay=next(r for r in f.manifests["replay"]["cases"] if r["captureJob"]=="f14")
        replay["relatedArtifacts"]=case["relatedArtifacts"].copy();replay["traceSha256"]=case["traceSha256"]
        witness=f.root/"replay"/replay["witness"];w=json.loads(witness.read_text());w["traceSha256"]=case["traceSha256"]
        witness.write_text(json.dumps(w,sort_keys=True)+"\n");replay["witnessSha256"]=g.digest(witness)
        def seal(slot):
            p=f.root/slot/"manifest.json";p.write_text(__import__("json").dumps(f.manifests[slot],sort_keys=True)+"\n")
            i=list(f.policy["jobs"]).index(slot)+1
            trust["artifacts"][slot]={"jobName":f.policy["jobs"][slot],"artifactId":i,
                "name":f"plasma-private-fresh-{slot}-{S}-{RUN}-{ATT}",
                "archiveSha256":hex(i)[2:]*64,"manifestSha256":g.digest(p)}
        for slot in f.policy["jobs"]:seal(slot)
        for row in f.manifests["replay"]["cases"]:
            row["captureManifestSha256"]=trust["artifacts"][row["captureJob"]]["manifestSha256"]
        seal("replay")
        return f,trust,seal
    def test_entire_v2_join_synthetic_only(self):
        f,trust,seal=self.synthetic_join()
        out=g.evaluate(f.checkout,f.root,trust,f.policy,lambda _t:None)
        self.assertEqual(out["verificationVerdict"],"pass")
        self.assertEqual(out["schemaVersion"],2)
        self.assertEqual(out["candidate"],S);self.assertEqual(out["runnerSha"],P)
    def test_v2_join_refuses_v1_manifest(self):
        f,trust,seal=self.synthetic_join()
        row=f.manifests["product"];row["schemaVersion"]=1
        for key in g.PRIVATE_FIELDS:row.pop(key)
        seal("product")
        out=g.evaluate(f.checkout,f.root,trust,f.policy,lambda _t:None)
        self.assertEqual(out["verificationVerdict"],"blocked")
    def test_v2_join_refuses_public_artifact_name(self):
        f,trust,_=self.synthetic_join()
        trust["artifacts"]["build"]["name"]=f"plasma-fresh-build-{RUN}-{ATT}"
        out=g.evaluate(f.checkout,f.root,trust,f.policy,lambda _t:None)
        self.assertEqual(out["verificationVerdict"],"blocked")
if __name__=="__main__":unittest.main(verbosity=2)
