#!/usr/bin/env python3
"""Private verification runner preflight and v2 producer context.

No raw evidence is captured or uploaded by this helper. The private repo
identity must first be verified and explicitly configured by its owner.
Use this before any synthetic capture and again immediately before upload.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import gate as g

def derive(candidate,env=None):
    e=os.environ if env is None else env
    # Positive numeric repo ID must be explicitly configured after the owner
    # creates/verifies the intended private repo. Do not guess its ID from
    # an unverified repository name or accept a caller's visibility assertion.
    approved=e.get("PLASMA_PRIVATE_REPO_ID","")
    actual=e.get("GITHUB_REPOSITORY_ID","")
    g.require(re.fullmatch("[1-9][0-9]{0,18}",approved) is not None and approved==actual,
              "approved private repository ID not configured/matched")
    g.require(e.get("PLASMA_FIXTURE_SCOPE")==g.PRIVATE_SCOPE,
              "private verification must be synthetic-only")
    g.require(e.get("PLASMA_SOURCE_SHA")==candidate and g.is_sha(candidate,40),
              "public source candidate must be exact trusted resolver output")
    for key in ("GITHUB_RUN_ID","GITHUB_RUN_ATTEMPT"):
        g.require(re.fullmatch("[1-9][0-9]{0,18}",e.get(key,"")) is not None,
                  "private run identity missing")
    trust={"schemaVersion":2,"candidate":candidate,"repository":"ogdakke/plasma",
           "runnerRepository":e.get("GITHUB_REPOSITORY"),"runnerRepositoryId":int(approved),
           "runnerSha":e.get("GITHUB_SHA"),"runnerWorkflowPath":g.PRIVATE_WORKFLOW,
           "fixtureScope":g.PRIVATE_SCOPE,"runId":int(e["GITHUB_RUN_ID"]),
           "runAttempt":int(e["GITHUB_RUN_ATTEMPT"]),"artifacts":{}}
    g.check_trust(trust)
    return trust

def context(checkout,candidate):
    """Authenticates actual provider metadata, exact public source tree and
    separate private workflow. Do not call with a diagnostic/fake visibility."""
    root=checkout.resolve(strict=True)
    g.require(root==Path(__file__).resolve().parents[2],"private producer source differs from checkout")
    trust=derive(candidate)
    g.check_private_source(root,trust)
    verifier=g.PrivateGitHubRun(trust)
    contracts,pins,toolchain=g.pins_for(root)
    ctx={"schemaVersion":2,"productSha":candidate,"verificationSha":candidate,"checkoutSha":candidate,
         "repository":trust["repository"],"contracts":contracts,"pins":pins,"toolchain":toolchain,
         "status":"pass","runId":trust["runId"],"runAttempt":trust["runAttempt"],
         **{k:trust[k] for k in g.PRIVATE_FIELDS}}
    return root,ctx,verifier

def safe_env():
    # Capture processes get no CI token, OAuth, deployment, AWS or user
    # credentials. The caller must additionally provide only disposable
    # synthetic local fixtures and any verified artifact/runtime paths.
    e={k:os.environ[k] for k in ("PATH","HOME","LANG","LC_ALL","TMPDIR","XDG_CACHE_HOME") if k in os.environ}
    e["PYTHONDONTWRITEBYTECODE"]="1"
    return e

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--checkout",type=Path,required=True)
    p.add_argument("--candidate",required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    try:
        root,ctx,verifier=context(a.checkout,a.candidate)
        out=a.out.resolve()
        g.require(not a.out.is_symlink() and not out.is_relative_to(root),"private receipt output must be external")
        # Fresh API visibility check, immediately before the caller's next
        # operation. This receipt never attests to actual trace production.
        verifier.verify_private_repo()
        with out.open("x",encoding="utf-8") as f:
            json.dump({"schemaVersion":2,"kind":"private-runner-preflight-not-release",
                       "candidate":a.candidate,"runId":ctx["runId"],"runAttempt":ctx["runAttempt"],
                       **{k:ctx[k] for k in g.PRIVATE_FIELDS},"verifiedPrivate":True},f,sort_keys=True)
            f.write("\n")
        print("Private synthetic runner preflight verified (no evidence produced)")
    except (g.GateError,KeyError,ValueError,TypeError,OSError) as exc:
        # Metadata errors are categorical; never expose tokens or API payloads.
        print("Private synthetic runner preflight blocked: "+type(exc).__name__,file=sys.stderr)
        return 2
    return 0
if __name__=="__main__":sys.exit(main())
