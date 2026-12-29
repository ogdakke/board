#!/usr/bin/env python3
"""SYNTHETIC-only join mechanics. Mock provider metadata and tiny reviewed
handlers; even the green test is not a CI/release claim."""
import copy
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("fresh_gate",pathlib.Path(__file__).resolve().parents[2]/"fresh/gate.py")
g=importlib.util.module_from_spec(spec);sys.modules[spec.name]=g;spec.loader.exec_module(g)
S="a"*40
def dump(p,value):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(value,sort_keys=True)+"\n")
    return g.digest(p)

# Synthetic normalizers for the test seam only. They are never registered in
# shipped policy, they do not prove any actual product semantics.
REPLAY="""import argparse,json,hashlib,pathlib
p=argparse.ArgumentParser()
for x in ('trace','witness','oracle','case'):p.add_argument('--'+x,required=True)
a=p.parse_args()
sha=lambda p:hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
raw=[json.loads(l) for l in pathlib.Path(a.trace).read_text().splitlines()]
w=json.loads(pathlib.Path(a.witness).read_text())
assert w=={'traceSha256':sha(a.trace),'operation':raw[0]['operation'],'expected':'synthetic'}
print(json.dumps({'id':a.case,'traceSha256':sha(a.trace),'witnessSha256':sha(a.witness),'verdict':'accepted','reason':'synthetic-valid'}))
"""
CHALLENGE="""import argparse,json,hashlib,pathlib
p=argparse.ArgumentParser()
for x in ('input','artifact','case'):p.add_argument('--'+x,required=True)
for x in ('baseline-artifact','runtime-artifact','source-patch','runtime-version'):p.add_argument('--'+x)
a=p.parse_args(); data=pathlib.Path(a.input).read_bytes()
assert data==b'deliberate fixture negative'
print(json.dumps({'id':a.case,'inputSha256':hashlib.sha256(data).hexdigest(),'verdict':'rejected','reason':'expected-defect'}))
"""

def oci_archive(path,defect=None):
    """Complete content-addressed synthetic OCI fixture; never a product image."""
    def desc(media,raw):
        return {"mediaType":media,"size":len(raw),"digest":"sha256:"+hashlib.sha256(raw).hexdigest()}
    layer=b"synthetic layer bytes"
    ld=desc("application/vnd.oci.image.layer.v1.tar",layer)
    config=json.dumps({"architecture":"amd64","os":"linux","rootfs":{"type":"layers","diff_ids":[ld["digest"]]}}).encode()
    cd=desc("application/vnd.oci.image.config.v1+json",config)
    m={"schemaVersion":2,"config":cd,"layers":[ld]}
    if defect=="manifest-missing-config":del m["config"]
    if defect=="manifest-missing-layers":del m["layers"]
    if defect=="layer-size":m["layers"]=[dict(ld,size=ld["size"]+1)]
    manifest=json.dumps(m).encode();md=desc("application/vnd.oci.image.manifest.v1+json",manifest)
    index=json.dumps({"schemaVersion":2,"manifests":[md]}).encode()
    nodes=[("index.json",index),("blobs/sha256/"+md["digest"][7:],manifest)]
    if defect!="missing-config":nodes.append(("blobs/sha256/"+cd["digest"][7:],config))
    if defect!="missing-layer":nodes.append(("blobs/sha256/"+ld["digest"][7:],(b"x"+layer[1:]) if defect=="tampered-layer" else layer))
    if defect=="duplicate-member":nodes.append(("./blobs/sha256/"+cd["digest"][7:],config))
    with tarfile.open(path,"w") as t:
        for n,b in nodes:
            ti=tarfile.TarInfo(n);ti.size=len(b);t.addfile(ti,io.BytesIO(b))
    return md["digest"][7:]

class Fixture:
    def __init__(self, base):
        self.checkout=base/"checkout"; self.root=base/"artifacts"
        self.checkout.mkdir();self.root.mkdir()
        for path in set(g.CONTRACT_PATHS.values())|set(g.PIN_PATHS.values()):
            p=self.checkout/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text("synthetic: "+path+"\n")
        (self.checkout/"toolchain/blood.lock").write_text("version=0.0.26\ncommit="+("b"*40)+"\nlinux_x86_64_sha256="+("c"*64)+"\n")
        dump(self.checkout/"verification/toolchain.json",{"leanToolchain":"leanprover/lean4:v4.19.0","leanKernelCommit":"6caaee842e94","observedAssetSha256":"d"*64})
        (self.checkout/"verification/lean-toolchain").write_text("leanprover/lean4:v4.19.0\n")
        (self.checkout/"verification/proof-inventory.tsv").write_text("Synthetic.test\tpropext\n")
        (self.checkout/"handler.py").write_text(REPLAY)
        (self.checkout/"challenge.py").write_text(CHALLENGE)
        (self.checkout/"model.lean").write_text("-- synthetic\n")
        self.contracts,self.pins,self.tools=g.pins_for(self.checkout)
        self.policy={"schemaVersion":1,"jobs":{k:"fresh-"+k for k in ("build","proof","product","f12","f13","f14","replay","challenge")},
          "requiredBuildProducts":{"native-release":"native-release","browser-static":"browser-static","container-oci":"container-oci","sealed-lease-replay":"lean-oracle"},
          "requiredQa":{"Q1":["native-release"],"Q6":["native-release","browser-static"],"docker-clean-install":["container-oci"]},
          "requiredCaptures":{},"requiredChallenges":{
              "invalid":{"kind":"invalid-witness","reason":"expected-defect","handler":"challenge.py","artifact":"sealed-lease-replay"},
              "mutant":{"kind":"implementation-mutant","reason":"expected-defect","handler":"challenge.py","artifact":"mutant","nativeFixture":{"baseline":"fixture-baseline","runtime":"fixture-runtime","release":"native-release","mutationId":"expiry"}}}}
        for slot,backend,client in [('f12','sqlite','native'),('f13','postgres','native'),('f14','sqlite','browser')]:
            self.policy["requiredCaptures"][slot+".synthetic"]={"captureJob":slot,"scenario":"synthetic",
              "adapter":backend+"-"+client+"-release","adapterVersion":"1","backend":backend,"storage":"local",
              "client":client,"layer":"clientCapture" if client=="browser" else "nativeService",
              "artifact":"native-release","handler":{"path":"handler.py","modelFiles":["model.lean"],"oracleArtifact":"sealed-lease-replay"}}
        self.trust={"candidate":S,"repository":"ogdakke/plasma","runId":123,"runAttempt":1,"artifacts":{}}
        self.manifests={}
        for slot in self.policy["jobs"]:
            (self.root/slot).mkdir()
            self.manifests[slot]=dict(schemaVersion=1,kind=slot,productSha=S,verificationSha=S,checkoutSha=S,
              runId=123,runAttempt=1,repository="ogdakke/plasma",jobName="fresh-"+slot,
              contracts=self.contracts.copy(),pins=self.pins.copy(),toolchain=self.tools.copy(),status="pass")
        build=self.manifests["build"]; products={}
        for ident,kind in self.policy["requiredBuildProducts"].items():
            f=self.root/"build"/ident
            if kind=="container-oci":
                image=oci_archive(f)
                products[ident]={"kind":kind,"path":ident,"sha256":g.digest(f),"imageDigest":image}
            else:
                f.write_bytes(("synthetic "+ident).encode());products[ident]={"kind":kind,"path":ident,"sha256":g.digest(f)}
        (self.root/"build/mutant").write_bytes(b"synthetic mutated artifact")
        (self.root/"build/patch").write_bytes(b"synthetic source mutation")
        for name,kind in (("fixture-baseline","native-fixture-baseline"),("fixture-runtime","native-fixture-runtime")):
            f=self.root/"build"/name;f.write_bytes(("synthetic "+name).encode())
            products[name]={"kind":kind,"path":name,"sha256":g.digest(f)}
        products["fixture-runtime"]["libpqVersion"]=190000
        products["mutant"]={"kind":"native-mutant","path":"mutant","sha256":g.digest(self.root/"build/mutant"),
                            "baselineProduct":"fixture-baseline","runtimeProduct":"fixture-runtime","releaseProduct":"native-release","mutationId":"expiry","sourcePatch":"patch",
                            "sourcePatchSha256":g.digest(self.root/"build/patch")}
        build["products"]=products;self.products=products
        proof=self.manifests["proof"]
        audit=self.root/"proof/audit.txt";audit.write_text("'Synthetic.test' depends on axioms: [propext]\n")
        proof.update(audit="audit.txt",auditSha256=g.digest(audit),proofInventorySha256=self.pins["proofInventory"],
                     auditCommand="synthetic",historicalRegression="pass",modelChallengeCount=1)
        log=self.root/"product/log.txt";log.write_text("synthetic QA")
        self.manifests["product"]["cases"]=[
            dict(id=k,status="pass",passed=1,failed=0,skipped=0,artifactRefs=[self.ref(a) for a in artifacts],
                 command="synthetic",log="log.txt",logSha256=g.digest(log))
            for k,artifacts in [("Q1",["native-release"]),("Q6",["native-release","browser-static"]),
                                ("docker-clean-install",["container-oci"])]]
        for ident,req in self.policy["requiredCaptures"].items():
            slot=req["captureJob"]
            header={"version":1,"runId":"synthetic-"+slot,"layer":req["layer"],"backend":req["backend"],"productSha":S,
                    "verificationSha":S,"binarySha256":products["native-release"]["sha256"],
                    "contractSha256":[[k,self.contracts[k]] for k in sorted(g.TRACE_CONTRACTS)],
                    "toolchain":"synthetic pinned compiler"}
            base_record={"header":header,"caller":None,"operation":"synthetic","args":{},"observation":{},"knowledge":None,"decisionTime":None,"happensAfter":[]}
            raw=[dict(base_record,sequence=1,kind="invocation",opId="op",caller={"principal":1,"actor":2,"authEpoch":3}),
                 dict(base_record,sequence=2,kind="response",opId="op",caller={"principal":1,"actor":2,"authEpoch":3},knowledge="success",observation={"acknowledged":True}),
                 dict(base_record,sequence=3,kind="durableReadback",opId="readback",happensAfter=["op"],observation={"scope":"synthetic durable readback","rows":[]})]
            p=self.root/slot/"trace.jsonl";p.write_text("".join(json.dumps(r)+"\n" for r in raw))
            c={k:req[k] for k in ("scenario","adapter","adapterVersion","backend","storage","client","layer","artifact")}
            c.update(id=ident,artifactSha256=products["native-release"]["sha256"],traceRunId=header["runId"],
                     traceToolchain=header["toolchain"],trace="trace.jsonl",traceSha256=g.digest(p),recordCount=3,
                     evidenceClass="release-artifact",status="captured",command="synthetic",
                     relatedArtifacts=[self.ref("browser-static")] if slot=="f14" else [])
            self.manifests[slot]["cases"]=[c]
        # Capture producer digest must be independently bound before replay links it.
        for slot in ("f12","f13","f14"): self.seal(slot)
        rr=[]
        for ident,req in self.policy["requiredCaptures"].items():
            slot=req["captureJob"];c=self.manifests[slot]["cases"][0]
            witness=self.root/"replay"/(slot+".json")
            dump(witness,{"traceSha256":c["traceSha256"],"operation":"synthetic","expected":"synthetic"})
            ass=self.root/"replay/assumptions.txt";ass.write_text("synthetic model only")
            rr.append(dict(id=ident,captureJob=slot,captureManifestSha256=self.trust["artifacts"][slot]["manifestSha256"],
                  traceRunId=c["traceRunId"],traceSha256=c["traceSha256"],artifactSha256=c["artifactSha256"],
                  adapter=c["adapter"],adapterVersion=c["adapterVersion"],relatedArtifacts=c["relatedArtifacts"],
                  handler="handler.py",handlerSha256=g.digest(self.checkout/"handler.py"),
                  modelFiles={"model.lean":g.digest(self.checkout/"model.lean")},
                  oracleArtifact="sealed-lease-replay",oracleSha256=products["sealed-lease-replay"]["sha256"],
                  witness=witness.name,witnessSha256=g.digest(witness),assumptions="assumptions.txt",
                  assumptionsSha256=g.digest(ass),bounds={"synthetic":1},verdict="accepted",reason="synthetic-valid",command="synthetic"))
        self.manifests["replay"]["cases"]=rr
        p=self.root/"challenge/input.bin";p.write_bytes(b"deliberate fixture negative")
        self.manifests["challenge"]["cases"]=[dict(id=k,kind=v["kind"],expectedReason=v["reason"],observedReason=v["reason"],
            verdict="rejected",artifact=a,artifactSha256=products[a]["sha256"],input="input.bin",inputSha256=g.digest(p),
            handler="challenge.py",handlerSha256=g.digest(self.checkout/"challenge.py"),command="synthetic")
            for k,v,a in [("invalid",self.policy["requiredChallenges"]["invalid"],"sealed-lease-replay"),
                          ("mutant",self.policy["requiredChallenges"]["mutant"],"mutant")]]
        for k in self.policy["jobs"]: self.seal(k)
    def ref(self,a):return {"artifact":a,"sha256":self.products[a]["sha256"]}
    def seal(self,slot):
        sha=dump(self.root/slot/"manifest.json",self.manifests[slot]);n=list(self.policy["jobs"]).index(slot)+1
        self.trust["artifacts"][slot]={"jobName":"fresh-"+slot,"artifactId":n,"name":f"plasma-fresh-{slot}-123-1",
                                       "archiveSha256":hex(n)[2:]*64,"manifestSha256":sha}
    def mutate_trace(self,fn):
        p=self.root/"f12/trace.jsonl";rows=[json.loads(x) for x in p.read_text().splitlines()]
        fn(rows);p.write_text("".join(json.dumps(r)+"\n" for r in rows))
        self.manifests["f12"]["cases"][0]["traceSha256"]=g.digest(p)
        self.seal("f12")
    def evaluate(self,verify=lambda t:None):
        return g.evaluate(self.checkout,self.root,self.trust,self.policy,verify)

class GateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.f=Fixture(pathlib.Path(self.temp.name))
    def tearDown(self): self.temp.cleanup()
    def blocked(self,needle="",verify=lambda t:None):
        r=self.f.evaluate(verify);self.assertEqual(r["verificationVerdict"],"blocked")
        self.assertFalse(r["historical"]["acceptedForRelease"])
        self.assertTrue(any(needle in x["reason"] for x in r["blockers"]),r["blockers"])
        return r
    def changed(self,slot,key,value,needle):
        self.f.manifests[slot][key]=value;self.f.seal(slot);self.blocked(needle)
    def test_synthetic_complete_join(self):
        observed=[]
        r=self.f.evaluate(lambda t:observed.append(t["artifactId"]))
        self.assertEqual(r["verificationVerdict"],"pass")
        self.assertEqual(r["counts"]["passedProperties"],3)
        self.assertEqual(len(observed),8);self.assertFalse(r["historical"]["acceptedForRelease"])
    def test_missing_slot(self):
        del self.f.trust["artifacts"]["f12"];self.blocked("mandatory producer artifact missing")
    def test_tampered_manifest(self):
        (self.f.root/"f12/manifest.json").write_text("{}");self.blocked("file digest mismatch")
    def test_provider_rejection(self):
        def verify(t):
            if t["jobName"]=="fresh-f14":raise g.GateError("metadata reject")
        self.blocked("metadata reject",verify)
    def test_wrong_candidate(self):self.changed("f12","productSha","b"*40,"candidate/run")
    def test_wrong_verification(self):self.changed("f12","verificationSha","b"*40,"candidate/run")
    def test_wrong_checkout(self):self.changed("f12","checkoutSha","b"*40,"candidate/run")
    def test_wrong_attempt(self):self.changed("f12","runAttempt",2,"candidate/run")
    def test_wrong_contract(self):
        self.f.manifests["f12"]["contracts"]["C2"]="b"*64;self.f.seal("f12");self.blocked("contract hash")
    def test_wrong_pin(self):
        self.f.manifests["proof"]["pins"]["leanToolchain"]="b"*64;self.f.seal("proof");self.blocked("pins differ")
    def test_missing_build_product(self):
        del self.f.products["native-release"];self.f.seal("build");self.blocked("mandatory built")
    def test_tampered_binary(self):
        (self.f.root/"build/native-release").write_bytes(b"wrong");self.blocked("file digest mismatch")
    def test_wrong_oci_digest(self):
        self.f.products["container-oci"]["imageDigest"]="b"*64;self.f.seal("build");self.blocked("OCI digest not in index")
    def test_skipped_qa(self):
        self.f.manifests["product"]["cases"][0]["skipped"]=1;self.f.seal("product");self.blocked("QA failed/skipped")
    def test_wrong_qa_artifact(self):
        self.f.manifests["product"]["cases"][0]["artifactRefs"]=[self.f.ref("sealed-lease-replay")]
        self.f.seal("product");self.blocked("artifact kinds missing")
    def test_wrong_axioms(self):
        p=self.f.root/"proof/audit.txt";p.write_text("'Synthetic.test' depends on axioms: [sorryAx]\n")
        self.f.manifests["proof"]["auditSha256"]=g.digest(p);self.f.seal("proof");self.blocked("axiom audit mismatch")
    def test_historical_only(self):
        self.f.manifests["f12"]["cases"]=[];self.f.seal("f12");self.blocked("fresh release capture missing")
    def test_instrumented_capture(self):
        self.f.manifests["f12"]["cases"][0]["evidenceClass"]="instrumented"
        self.f.seal("f12");self.blocked("instrumented")
    def test_wrong_adapter(self):
        self.f.manifests["f12"]["cases"][0]["adapterVersion"]="2";self.f.seal("f12");self.blocked("unsupported adapter")
    def test_browser_bundle_missing(self):
        self.f.manifests["f14"]["cases"][0]["relatedArtifacts"]=[]
        self.f.seal("f14");self.blocked("browser bundle provenance missing")
    def test_trace_tamper(self):
        (self.f.root/"f12/trace.jsonl").write_text("bad");self.blocked("file digest mismatch")
    def test_trace_header_sha(self):
        self.f.mutate_trace(lambda rows: rows[0]["header"].update(productSha="b"*40));self.blocked("trace provenance")
    def test_trace_header_run(self):
        self.f.mutate_trace(lambda rows: rows[0]["header"].update(runId="different"));self.blocked("trace provenance")
    def test_trace_header_binary(self):
        self.f.mutate_trace(lambda rows: rows[0]["header"].update(binarySha256="b"*64));self.blocked("trace provenance")
    def test_trace_header_contract(self):
        self.f.mutate_trace(lambda rows: rows[0]["header"]["contractSha256"][0].__setitem__(1,"b"*64));self.blocked("trace contract")
    def test_trace_missing_readback(self):
        self.f.mutate_trace(lambda rows: rows.pop());self.blocked("readback")
    def test_trace_inconclusive(self):
        self.f.mutate_trace(lambda rows: rows[1].update(knowledge="inconclusive"));self.blocked("response pairing")
    def test_interval_invalid(self):
        self.f.mutate_trace(lambda rows: rows[1].update(decisionTime={"lower":5,"upper":4}));self.blocked("invalid time")
    def test_predecessor_unknown(self):
        self.f.mutate_trace(lambda rows: rows[2].update(happensAfter=["missing"]));self.blocked("predecessor missing")
    def test_response_operation_substitution(self):
        self.f.mutate_trace(lambda rows: rows[1].update(operation="wrong"));self.blocked("response operation/caller mismatch")
    def test_response_caller_substitution(self):
        self.f.mutate_trace(lambda rows: rows[1].update(caller={"principal":10,"actor":10,"authEpoch":3}));self.blocked("response operation/caller mismatch")
    def test_caller_malformed(self):
        for caller in ("not-a-caller",{"principal":1,"actor":True,"authEpoch":3},{"principal":1,"actor":2,"authEpoch":-1}):
            with self.subTest(caller=caller),tempfile.TemporaryDirectory() as t:
                f=Fixture(pathlib.Path(t));f.mutate_trace(lambda rows: rows[0].update(caller=caller))
                r=f.evaluate();self.assertEqual(r["verificationVerdict"],"blocked")
                self.assertTrue(any("symbolic caller" in x["reason"] for x in r["blockers"]))
    def test_future_causal_cycle(self):
        self.f.mutate_trace(lambda rows: rows[0].update(happensAfter=["readback"]));self.blocked("predecessor missing")
    def test_duplicate_nonoperation_id(self):
        self.f.mutate_trace(lambda rows: rows[2].update(opId="op",happensAfter=[]));self.blocked("duplicate nonoperation ID")
    def test_empty_readback(self):
        self.f.mutate_trace(lambda rows: rows[2].update(observation={}));self.blocked("missing durable readback")
    def test_empty_response(self):
        self.f.mutate_trace(lambda rows: rows[1].update(observation={}));self.blocked("missing response observation")
    def test_barrier_on_active_operation_not_completion(self):
        case=self.f.manifests["f12"]["cases"][0]
        p=self.f.root/"f12/trace.jsonl";rows=[json.loads(line) for line in p.read_text().splitlines()]
        mark=dict(rows[0],kind="barrier",operation="synthetic marker",caller=None,observation={"scope":"test"})
        rows.insert(1,mark)
        for i,row in enumerate(rows,1):row["sequence"]=i
        p.write_text("".join(json.dumps(r)+"\n" for r in rows));case["recordCount"]=len(rows)
        counts=g.trace_headers(p,case,self.f.trust,self.f.contracts);self.assertEqual(counts["barrier"],1)
        # A marker sharing the invocation ID cannot establish completion.
        second=dict(rows[0],opId="second",happensAfter=["op"])
        rows.insert(2,second)
        for i,row in enumerate(rows,1):row["sequence"]=i
        p.write_text("".join(json.dumps(r)+"\n" for r in rows));case["recordCount"]=len(rows)
        with self.assertRaisesRegex(g.GateError,"predecessor missing"):g.trace_headers(p,case,self.f.trust,self.f.contracts)
    def test_oci_all_referenced_content_verified(self):
        for defect in ("manifest-missing-config","manifest-missing-layers","missing-config","missing-layer","layer-size","tampered-layer","duplicate-member"):
            with self.subTest(defect=defect),tempfile.TemporaryDirectory() as t:
                p=pathlib.Path(t)/"image.tar";d=oci_archive(p,defect)
                with self.assertRaises(g.GateError):g.verify_oci(p,d)
    def test_duplicate_raw_key(self):
        p=self.f.root/"f12/trace.jsonl";p.write_text(p.read_text().replace('"version": 1','"version": 999, "version": 1',1))
        self.f.manifests["f12"]["cases"][0]["traceSha256"]=g.digest(p);self.f.seal("f12");self.blocked("duplicate JSON key")
    def test_replay_wrong_capture_link(self):
        self.f.manifests["replay"]["cases"][0]["captureManifestSha256"]="c"*64;self.f.seal("replay");self.blocked("capture provenance")
    def test_replay_wrong_trace(self):
        self.f.manifests["replay"]["cases"][0]["traceSha256"]="c"*64;self.f.seal("replay");self.blocked("replay provenance")
    def test_replay_wrong_model(self):
        self.f.manifests["replay"]["cases"][0]["modelFiles"]["model.lean"]="c"*64;self.f.seal("replay");self.blocked("model digest")
    def test_replay_unsupported(self):
        self.f.policy["requiredCaptures"]["f12.synthetic"]["handler"]=None;self.blocked("no reviewed handler")
    def test_replay_inconclusive(self):
        self.f.manifests["replay"]["cases"][0]["verdict"]="inconclusive";self.f.seal("replay");self.blocked("replay rejected/inconclusive")
    def test_unconnected_witness(self):
        p=self.f.root/"replay/f12.json";dump(p,{"unrelated":"synthetic"});self.f.manifests["replay"]["cases"][0]["witnessSha256"]=g.digest(p)
        self.f.seal("replay");self.blocked("registered replay failed")
    def test_independent_challenge_wrong_registered_artifact(self):
        self.f.policy["requiredChallenges"]["invalid"]["artifact"]="other-oracle";self.blocked("unexpected independent challenge artifact")
    def test_independent_challenge_missing_registered_artifact(self):
        self.f.policy["requiredChallenges"]["invalid"].pop("artifact");self.blocked("unexpected independent challenge artifact")
    def test_wrong_mutation_reason(self):
        self.f.manifests["challenge"]["cases"][1]["observedReason"]="other";self.f.seal("challenge");self.blocked("intended reason")
    def test_verified_executable_modes_restored(self):
        for name in ("native-release","sealed-lease-replay","fixture-baseline","mutant"):
            (self.f.root/"build"/name).chmod(0o600)
        self.f.evaluate()
        for name in ("native-release","sealed-lease-replay","fixture-baseline","mutant"):
            self.assertEqual((self.f.root/"build"/name).stat().st_mode & 0o777,0o700)
    def test_mutant_wrong_baseline_kind(self):
        self.f.products["mutant"]["baselineProduct"]="native-release";self.f.seal("build")
        self.blocked("fixture artifact kind mismatch")
    def test_mutant_wrong_runtime_kind(self):
        self.f.products["mutant"]["runtimeProduct"]="native-release";self.f.seal("build")
        self.blocked("fixture artifact kind mismatch")
    def test_mutant_wrong_id_policy(self):
        self.f.products["mutant"]["mutationId"]="unrelated";self.f.seal("build")
        self.blocked("unexpected native fixture binding")
    def test_mutant_runtime_version_missing(self):
        self.f.products["fixture-runtime"].pop("libpqVersion");self.f.seal("build")
        self.blocked("maintained fixture runtime version missing")
    def test_mutant_fixture_alias(self):
        self.f.products["fixture-baseline"]["path"]="mutant"
        self.f.products["fixture-baseline"]["sha256"]=self.f.products["mutant"]["sha256"]
        self.f.seal("build");self.blocked("mutant confused")
    def test_mutant_patch_modified(self):
        (self.f.root/"build/patch").write_bytes(b"tamper")
        self.blocked("file digest mismatch")
    def test_mutant_confused_with_release(self):
        p=self.f.root/"build/mutant";p.write_bytes((self.f.root/"build/native-release").read_bytes());self.f.products["mutant"]["sha256"]=g.digest(p)
        self.f.seal("build");self.blocked("mutant confused")
    def test_path_escape(self):
        self.f.products["native-release"]["path"]="../proof/audit.txt";self.f.seal("build");self.blocked("unsafe artifact path")
    def test_symlink(self):
        p=self.f.root/"build/native-release";p.unlink();p.symlink_to(self.f.root/"proof/audit.txt");self.blocked("symlink refused")
    def test_run_artifact_reuse(self):
        self.f.trust["artifacts"]["f13"]["artifactId"]=self.f.trust["artifacts"]["f12"]["artifactId"];self.blocked("reused across")
    def test_nested_json_duplicates(self):
        with self.assertRaises(g.GateError):g.strict_json('{"outer":{"a":1,"\\u0061":2}}')
    def test_nonfinite_json(self):
        for x in ('NaN','1e9999','Infinity'):
            with self.assertRaises(g.GateError):g.strict_json(x)
    def test_ci_requires_authenticated_context(self):
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(g.GateError):g.GitHubRun("ogdakke/plasma",123,1,S)
    def test_authenticated_artifact_metadata(self):
        trust=self.f.trust["artifacts"]["build"]
        fake=g.GitHubRun.__new__(g.GitHubRun)
        fake.run_id=123;fake.candidate=S;fake.jobs=[{"name":"fresh-build","conclusion":"success"}]
        correct={"id":trust["artifactId"],"name":trust["name"],"expired":False,"digest":"sha256:"+trust["archiveSha256"],
                 "workflow_run":{"id":123,"head_sha":S}}
        fake.get=lambda suffix:correct
        fake.verify(trust)
        for k,v in [("expired",True),("digest","sha256:"+"f"*64),("workflow_run",{"id":999,"head_sha":S}),
                    ("workflow_run",{"id":123,"head_sha":"b"*40}),("name","stale")]:
            altered=dict(correct);altered[k]=v;fake.get=lambda suffix:altered
            with self.assertRaises(g.GateError):fake.verify(trust)

if __name__=="__main__":unittest.main(verbosity=2)
