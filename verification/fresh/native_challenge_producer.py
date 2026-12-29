#!/usr/bin/env python3
"""Actual partial build/challenge producer and same-run join diagnostic.
This does not evaluate or satisfy the full release gate.
"""
import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.request
import gate as g

CASE="native-expiry-comparator-mutant"
IDS=("native-release","native-expiry-fixture-baseline","native-expiry-fixture-runtime",CASE)
JOBS={"build":"fresh-build","challenge":"fresh-challenge","product":"fresh-product"}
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
    return {"candidate":os.environ["GITHUB_SHA"],"repository":os.environ["GITHUB_REPOSITORY"],
            "runId":int(os.environ["GITHUB_RUN_ID"]),"runAttempt":int(os.environ["GITHUB_RUN_ATTEMPT"])}

def common(checkout,slot,trust):
    contracts,pins,tools=g.pins_for(checkout)
    return dict(schemaVersion=1,kind=slot,productSha=trust["candidate"],verificationSha=trust["candidate"],
                checkoutSha=trust["candidate"],runId=trust["runId"],runAttempt=trust["runAttempt"],
                repository=trust["repository"],jobName=JOBS[slot],contracts=contracts,pins=pins,toolchain=tools,status="pass")

def policy(checkout):
    full=g.read_json(checkout/"verification/fresh/policy.json")
    return {"requiredBuildProducts":{a:full["requiredBuildProducts"][a] for a in IDS},
            "requiredChallenges":{CASE:full["requiredChallenges"][CASE]}}

def write(path,d):
    with path.open("x",encoding="utf-8") as f:json.dump(d,f,sort_keys=True);f.write("\n")

def product_manifest(checkout,root,trust):
    files={IDS[0]:"native-release",IDS[1]:"baseline",IDS[2]:"libpq.so.5",IDS[3]:"mutant"}
    kinds=policy(checkout)["requiredBuildProducts"]
    rows={a:{"kind":kinds[a],"path":p,"sha256":g.digest(g.under(root,p))} for a,p in files.items()}
    rows[IDS[2]]["libpqVersion"]=ctypes.CDLL(str(g.under(root,files[IDS[2]]).resolve())).PQlibVersion()
    rows[CASE].update(baselineProduct=IDS[1],runtimeProduct=IDS[2],releaseProduct=IDS[0],
                      mutationId="sqlite-finish-inclusive-expiry",sourcePatch="comparator.patch",
                      sourcePatchSha256=g.digest(g.under(root,"comparator.patch")))
    m=common(checkout,"build",trust);m["products"]=rows
    g.product_index(g.Manifest("build",root,{},m),policy(checkout))
    write(root/"manifest.json",m)

def load(checkout,root,trust,slots):
    ci=PartialRun(trust["repository"],trust["runId"],trust["runAttempt"],trust["candidate"])
    manifests,errors=g.load_trusted(root,trust,{s:JOBS[s] for s in slots},ci.verify)
    g.require(not errors,"partial producer artifact verification blocked")
    contracts,pins,tools=g.pins_for(checkout)
    for m in manifests.values():g.check_common(m,trust,contracts,pins,tools)
    products=g.product_index(manifests["build"],policy(checkout))
    # actions/download-artifact does not preserve executable modes; exact
    # bytes have already been independently authenticated and checked.
    for ident in (IDS[0],IDS[1],IDS[3]):products[ident][1].chmod(0o700)
    return manifests,products

def challenge(checkout,root,out,trust):
    ms,products=load(checkout,root,trust,("build",))
    req=policy(checkout)["requiredChallenges"][CASE]
    handler=g.under(checkout,req["handler"])
    out.mkdir(mode=0o700)
    input_path=out/"challenge-input.json"
    subprocess.run([sys.executable,str(handler),"--emit",str(input_path)],check=True,timeout=10)
    r=dict(id=CASE,kind=req["kind"],expectedReason=req["reason"],observedReason=req["reason"],
           verdict="rejected",artifact=req["artifact"],artifactSha256=products[CASE][0]["sha256"],
           input=input_path.name,inputSha256=g.digest(input_path),handler=req["handler"],
           handlerSha256=g.digest(handler),command="actual independent bound baseline and mutant rerun")
    m=common(checkout,"challenge",trust);m["cases"]=[r]
    # The claimed reason is not evidence until the actual registered handler
    # reruns with independently verified artifact/runtime and source patch.
    result=g.check_challenge(checkout,g.Manifest("challenge",out,{},m),policy(checkout),products,ms["build"])
    g.require(result[CASE]["verdict"]=="rejected","native mutation not rejected")
    write(out/"manifest.json",m)

def join(checkout,root,out,trust):
    ms,products=load(checkout,root,trust,("build","challenge"))
    verdict=g.check_challenge(checkout,ms["challenge"],policy(checkout),products,ms["build"])
    result={"candidate":trust["candidate"],"runId":trust["runId"],"runAttempt":trust["runAttempt"],
            "nativeComparator":verdict[CASE],"scope":"instrumented native fixture",
            "fullReleaseGate":"not-evaluated"}
    write(out,result);print(json.dumps(result,sort_keys=True))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=("build","challenge","join"))
    p.add_argument("--checkout",type=Path,required=True)
    p.add_argument("--artifacts",type=Path,required=True)
    p.add_argument("--out",type=Path)
    p.add_argument("--trusted-input",type=Path)
    a=p.parse_args()
    try:
        checkout=a.checkout.resolve(strict=True);root=a.artifacts.resolve(strict=True)
        trust=candidate()
        g.check_checkout(checkout,trust["candidate"])
        g.require(not root.is_relative_to(checkout),"artifact root must be external")
        g.require(os.environ.get("GITHUB_REF") in ("refs/heads/main",DIAGNOSTIC_REF),"unexpected diagnostic ref")
        if a.mode=="build":
            product_manifest(checkout,root,trust)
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
