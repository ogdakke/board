#!/usr/bin/env python3
"""Actual partial build/challenge producer and same-run join diagnostic.
This does not evaluate or satisfy the full release gate.
"""
import argparse
import ctypes
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import urllib.request
import gate as g
import producer_common as producer

CASE="native-expiry-comparator-mutant"
IDS=("native-release","native-expiry-fixture-baseline","native-expiry-fixture-runtime",CASE)
JOBS={"build":"fresh-build","challenge":"fresh-challenge","product":"fresh-product","proof":"fresh-proof"}
DIAGNOSTIC_REF="refs/heads/verify/native-product-binding-ci"

class PartialRun(g.GitHubRun):
    """Reuse exact authenticated artifact/job metadata verification. The
    isolated branch exception exists only in this partial diagnostic CLI,
    never in production gate.GitHubRun or its main-only final verdict."""
    def __init__(self,repo,run_id,attempt,candidate):
        if os.environ.get("GITHUB_REF")=="refs/heads/main":
            super().__init__(repo,run_id,attempt,candidate);return
        g.require(os.environ.get("GITHUB_ACTIONS")=="true" and repo=="ogdakke/plasma","CI provenance missing")
        for key,value in {"GITHUB_REPOSITORY":repo,"GITHUB_RUN_ID":str(run_id),"GITHUB_RUN_ATTEMPT":str(attempt),
                          "GITHUB_SHA":candidate,"GITHUB_REF":DIAGNOSTIC_REF}.items():
            g.require(os.environ.get(key)==value,"diagnostic CI environment mismatch")
        self.repo,self.run_id,self.candidate=repo,run_id,candidate
        self.token=os.environ.get("GITHUB_TOKEN")
        g.require(bool(self.token),"CI metadata token missing")
        self.opener=urllib.request.build_opener(g.NoRedirect)
        self.jobs=g.arr(self.get(f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100").get("jobs"),"CI jobs")

def candidate():
    if producer.is_private_runner():
        import private_context
        trust=private_context.derive(os.environ["PLASMA_SOURCE_SHA"])
        trust.pop("artifacts")
        return trust
    return {"candidate":os.environ["GITHUB_SHA"],"repository":os.environ["GITHUB_REPOSITORY"],
            "runId":int(os.environ["GITHUB_RUN_ID"]),"runAttempt":int(os.environ["GITHUB_RUN_ATTEMPT"])}

def verifier_for(trust,partial=False):
    if g.private_trust(trust):return g.PrivateGitHubRun(dict(trust,artifacts=trust.get("artifacts",{})))
    cls=PartialRun if partial else g.GitHubRun
    return cls(trust["repository"],trust["runId"],trust["runAttempt"],trust["candidate"])

def check_source(checkout,trust):
    if g.private_trust(trust):
        g.check_private_source(checkout,dict(trust,artifacts=trust.get("artifacts",{})))
        verifier_for(trust).verify_private_repo()
    else:g.check_checkout(checkout,trust["candidate"])

def fragment_name(trust,private_slot,public_prefix):
    return g.expected_artifact_name(trust,private_slot) if g.private_trust(trust) else f"{public_prefix}-{trust['runId']}-{trust['runAttempt']}"

def common(checkout,slot,trust):
    contracts,pins,tools=g.pins_for(checkout)
    return dict(schemaVersion=2 if g.private_trust(trust) else 1,kind=slot,productSha=trust["candidate"],verificationSha=trust["candidate"],
                checkoutSha=trust["candidate"],runId=trust["runId"],runAttempt=trust["runAttempt"],
                repository=trust["repository"],jobName=JOBS[slot],contracts=contracts,pins=pins,toolchain=tools,status="pass",**({k:trust[k] for k in g.PRIVATE_FIELDS} if g.private_trust(trust) else {}))

def policy(checkout,models=None):
    full=g.read_json(checkout/"verification/fresh/policy.json")
    # Staging is intentionally the partial native-only challenge. Main
    # requires every registered independent challenge and actual Lean oracle.
    if models is None: models=os.environ.get("GITHUB_REF")=="refs/heads/main"
    build={a:full["requiredBuildProducts"][a] for a in IDS}
    if models:build.update({k:v for k,v in full["requiredBuildProducts"].items() if v in ("lean-oracle","browser-static","container-oci")})
    return {"requiredBuildProducts":build,
            "requiredChallenges":full["requiredChallenges"] if models else {CASE:full["requiredChallenges"][CASE]}}

def write(path,d):
    with path.open("x",encoding="utf-8") as f:json.dump(d,f,sort_keys=True);f.write("\n")

def merge_lean_fragment(checkout,root,fragment,m,trust,metadata):
    # The artifact descriptor is built from direct fresh-proof needs outputs,
    # never from the downloaded fragment. Verify provider run/job/name/digest.
    g.fields(metadata,{"artifactId","archiveSha256","manifestSha256"},"trusted Lean fragment output")
    g.require(g.is_nat(metadata["artifactId"]) and metadata["artifactId"]>0 and
              g.is_sha(metadata["archiveSha256"]) and g.is_sha(metadata["manifestSha256"]),
              "invalid Lean fragment trust")
    ci=verifier_for(trust)
    ci.verify({"jobName":"fresh-proof","artifactId":metadata["artifactId"],
               "name":fragment_name(trust,"lean-products","plasma-lean-products"),
               "archiveSha256":metadata["archiveSha256"]})
    path=g.under(fragment,"lean-products.json");g.check_sha(path,metadata["manifestSha256"])
    keys=g.manifest_common(g.Manifest("build",root,{},m))
    row=g.read_json(path);g.fields(row,(keys-{"jobName"})|{"products"},"Lean fragment")
    g.require(row["kind"]=="lean-products" and all(row[k]==m[k] for k in keys-{"jobName","kind"}),
              "Lean fragment candidate/run/pins mismatch")
    expected={n for n,kind in policy(checkout,models=True)["requiredBuildProducts"].items() if kind=="lean-oracle"}
    entries=g.obj(row["products"],"Lean fragment products")
    g.require(expected and set(entries)==expected and not (set(entries)&set(m["products"])),
              "Lean fragment required oracle inventory differs")
    dest=root/"oracles";dest.mkdir(mode=0o700)
    for name,e in entries.items():
        g.fields(e,{"path","kind","sha256"},"Lean product")
        g.require(e["kind"]=="lean-oracle" and e["path"]=="oracles/"+name,"unexpected Lean product path/kind")
        src=g.under(fragment,e["path"]);g.check_sha(src,e["sha256"])
        target=dest/name
        with src.open("rb") as f,target.open("xb") as out:shutil.copyfileobj(f,out)
        target.chmod(0o700);g.check_sha(target,e["sha256"])
        m["products"][name]=e

def merge_browser_fragment(checkout,root,fragment,m,trust,metadata):
    # Independent provider metadata + direct needs, then UI owner's strict
    # actual release Chromium/static archive verifier. No diagnostic receipt.
    import browser_static
    g.fields(metadata,{"artifactId","archiveSha256","manifestSha256"},"trusted browser fragment output")
    g.require(g.is_nat(metadata["artifactId"]) and metadata["artifactId"]>0 and
              g.is_sha(metadata["archiveSha256"]) and g.is_sha(metadata["manifestSha256"]),
              "invalid browser fragment trust")
    ci=verifier_for(trust)
    ci.verify({"jobName":"fresh-browser-build","artifactId":metadata["artifactId"],
               "name":fragment_name(trust,"browser-products","plasma-browser-products"),
               "archiveSha256":metadata["archiveSha256"]})
    path=g.under(fragment,"browser-products.json");g.check_sha(path,metadata["manifestSha256"])
    archive=g.under(fragment,"web.tar")
    row=browser_static.verify_fragment(path,archive,{k:m[k] for k in (browser_static.CTX|g.PRIVATE_FIELDS if g.private_trust(trust) else browser_static.CTX)})
    g.require("browser-static" not in m["products"],"duplicate browser product")
    with archive.open("rb") as f,(root/"web.tar").open("xb") as target:shutil.copyfileobj(f,target)
    g.check_sha(root/"web.tar",row["sha256"]);m["products"]["browser-static"]=row

def merge_oci_fragment(checkout,root,fragment,m,trust,metadata):
    # Authenticate independent source job metadata and actual OCI config/
    # manifest/layers against the exact already-verified native and browser.
    import oci_producer
    g.fields(metadata,{"artifactId","archiveSha256","manifestSha256"},"trusted OCI fragment output")
    g.require(g.is_nat(metadata["artifactId"]) and metadata["artifactId"]>0 and
              g.is_sha(metadata["archiveSha256"]) and g.is_sha(metadata["manifestSha256"]),
              "invalid OCI fragment trust")
    ci=verifier_for(trust)
    ci.verify({"jobName":"fresh-oci-build","artifactId":metadata["artifactId"],
               "name":fragment_name(trust,"oci-products","plasma-oci-products"),
               "archiveSha256":metadata["archiveSha256"]})
    path=g.under(fragment,"oci-products.json");g.check_sha(path,metadata["manifestSha256"])
    archive=g.under(fragment,"plasma.oci.tar")
    native=m["products"]["native-release"];runtime=m["products"]["native-expiry-fixture-runtime"]
    browser=m["products"]["browser-static"]
    browser_archive=g.under(root,browser["path"]);g.check_sha(browser_archive,browser["sha256"])
    row=oci_producer.verify_fragment(path,archive,m,native["sha256"],runtime["sha256"],browser_archive)
    g.require("container-oci" not in m["products"],"duplicate OCI product")
    with archive.open("rb") as f,(root/"plasma.oci.tar").open("xb") as target:shutil.copyfileobj(f,target)
    g.check_sha(root/"plasma.oci.tar",row["sha256"]);m["products"]["container-oci"]=row

def product_manifest(checkout,root,trust,lean_fragment=None,browser_fragment=None,oci_fragment=None):
    files={IDS[0]:"native-release",IDS[1]:"baseline",IDS[2]:"libpq.so.5",IDS[3]:"mutant"}
    kinds=policy(checkout)["requiredBuildProducts"]
    rows={a:{"kind":kinds[a],"path":p,"sha256":g.digest(g.under(root,p))} for a,p in files.items()}
    rows[IDS[2]]["libpqVersion"]=ctypes.CDLL(str(g.under(root,files[IDS[2]]).resolve())).PQlibVersion()
    rows[CASE].update(baselineProduct=IDS[1],runtimeProduct=IDS[2],releaseProduct=IDS[0],
                      mutationId="sqlite-finish-inclusive-expiry",sourcePatch="comparator.patch",
                      sourcePatchSha256=g.digest(g.under(root,"comparator.patch")))
    m=common(checkout,"build",trust);m["products"]=rows
    if os.environ.get("GITHUB_REF")=="refs/heads/main":
        g.require(lean_fragment is not None,"main build requires actual Lean fragment")
        meta={"artifactId":int(os.environ["LEAN_ID"]),"archiveSha256":os.environ["LEAN_ARCHIVE"].removeprefix("sha256:"),
              "manifestSha256":os.environ["LEAN_FRAGMENT"]}
        merge_lean_fragment(checkout,root,lean_fragment,m,trust,meta)
        g.require(browser_fragment is not None,"main build requires actual browser fragment")
        browser_meta={"artifactId":int(os.environ["BROWSER_ID"]),"archiveSha256":os.environ["BROWSER_ARCHIVE"].removeprefix("sha256:"),
                      "manifestSha256":os.environ["BROWSER_FRAGMENT"]}
        merge_browser_fragment(checkout,root,browser_fragment,m,trust,browser_meta)
        g.require(oci_fragment is not None,"main build requires actual OCI fragment")
        oci_meta={"artifactId":int(os.environ["OCI_ID"]),"archiveSha256":os.environ["OCI_ARCHIVE"].removeprefix("sha256:"),
                  "manifestSha256":os.environ["OCI_FRAGMENT"]}
        merge_oci_fragment(checkout,root,oci_fragment,m,trust,oci_meta)
    else:
        g.require(lean_fragment is None and browser_fragment is None and oci_fragment is None,"diagnostic cannot reuse release fragments")
    g.product_index(g.Manifest("build",root,{},m),policy(checkout))
    check_source(checkout,trust)
    write(root/"manifest.json",m)

def load(checkout,root,trust,slots):
    ci=verifier_for(trust,partial=True)
    manifests,errors=g.load_trusted(root,trust,{s:JOBS[s] for s in slots},ci.verify)
    g.require(not errors,"partial producer artifact verification blocked")
    contracts,pins,tools=g.pins_for(checkout)
    for m in manifests.values():g.check_common(m,trust,contracts,pins,tools)
    products=g.product_index(manifests["build"],policy(checkout))
    # actions/download-artifact does not preserve executable modes; exact
    # bytes have already been independently authenticated and checked.
    for ident,(row,path) in products.items():
        if ident in (IDS[0],IDS[1],IDS[3]) or row["kind"]=="lean-oracle":path.chmod(0o700)
    return manifests,products

def challenge(checkout,root,out,trust):
    ms,products=load(checkout,root,trust,("build",))
    rules=policy(checkout)["requiredChallenges"]
    out.mkdir(mode=0o700)
    rows=[]
    for ident,req in rules.items():
        handler=g.under(checkout,req["handler"])
        input_path=out/(ident+".json")
        subprocess.run([sys.executable,str(handler),"--case",ident,"--emit",str(input_path)],check=True,timeout=10,env=producer.env())
        rows.append(dict(id=ident,kind=req["kind"],expectedReason=req["reason"],observedReason=req["reason"],
           verdict="rejected",artifact=req["artifact"],artifactSha256=products[req["artifact"]][0]["sha256"],
           input=input_path.name,inputSha256=g.digest(input_path),handler=req["handler"],
           handlerSha256=g.digest(handler),command="actual independent registered challenge rerun"))
    m=common(checkout,"challenge",trust);m["cases"]=rows
    # Claimed reasons are not evidence until all actual registered handlers
    # rerun against independent artifacts with exact inputs and source binding.
    result=g.check_challenge(checkout,g.Manifest("challenge",out,{},m),policy(checkout),products,ms["build"])
    g.require(set(result)==set(rules) and all(v["verdict"]=="rejected" for v in result.values()),"independent challenge incomplete")
    check_source(checkout,trust)
    write(out/"manifest.json",m)

def join(checkout,root,out,trust):
    main=os.environ.get("GITHUB_REF")=="refs/heads/main"
    slots=("build","challenge","proof") if main else ("build","challenge")
    ms,products=load(checkout,root,trust,slots)
    verdict=g.check_challenge(checkout,ms["challenge"],policy(checkout),products,ms["build"])
    result={"candidate":trust["candidate"],"runId":trust["runId"],"runAttempt":trust["runAttempt"],
            "nativeComparator":verdict[CASE],"scope":"instrumented native fixture",
            "independentChallenges":verdict,"fullReleaseGate":"not-evaluated"}
    if main:result["proof"]=g.check_proof(checkout,ms["proof"])
    check_source(checkout,trust)
    write(out,result);print(json.dumps(result,sort_keys=True))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=("build","challenge","join"))
    p.add_argument("--checkout",type=Path,required=True)
    p.add_argument("--artifacts",type=Path,required=True)
    p.add_argument("--out",type=Path)
    p.add_argument("--lean-fragment",type=Path)
    p.add_argument("--browser-fragment",type=Path)
    p.add_argument("--oci-fragment",type=Path)
    p.add_argument("--trusted-input",type=Path)
    a=p.parse_args()
    try:
        checkout=a.checkout.resolve(strict=True);root=a.artifacts.resolve(strict=True)
        trust=candidate()
        check_source(checkout,trust)
        g.require(not root.is_relative_to(checkout),"artifact root must be external")
        g.require(os.environ.get("GITHUB_REF") in ("refs/heads/main",DIAGNOSTIC_REF),"unexpected diagnostic ref")
        if a.mode=="build":
            fragment=a.lean_fragment.resolve(strict=True) if a.lean_fragment else None
            if fragment:g.require(not fragment.is_relative_to(checkout),"Lean fragment must be external")
            browser=a.browser_fragment.resolve(strict=True) if a.browser_fragment else None
            if browser:g.require(not browser.is_relative_to(checkout),"browser fragment must be external")
            oci=a.oci_fragment.resolve(strict=True) if a.oci_fragment else None
            if oci:g.require(not oci.is_relative_to(checkout),"OCI fragment must be external")
            product_manifest(checkout,root,trust,fragment,browser,oci)
        else:
            g.require(a.out is not None and a.trusted_input is not None,"missing independent inputs")
            trusted=g.read_json(a.trusted_input)
            g.require(all(trusted[k]==v for k,v in trust.items()),"trusted candidate mismatch")
            out=a.out.resolve()
            g.require(not out.is_relative_to(checkout),"output must be external")
            if a.mode=="challenge":challenge(checkout,root,out,trusted)
            else:join(checkout,root,out,trusted)
    except (g.GateError,KeyError,ValueError,TypeError,OSError,subprocess.SubprocessError) as e:
        print("native partial diagnostic blocked: "+type(e).__name__,file=sys.stderr);return 2
    return 0
if __name__=="__main__":sys.exit(main())
