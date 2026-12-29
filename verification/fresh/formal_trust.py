#!/usr/bin/env python3
"""Formal release dispatch trust input solely from genuine direct needs.
Missing producer jobs/artifacts remain missing; never create placeholders.
"""
import argparse
import json
import os
from pathlib import Path
import re
import gate as g

def derive(env,jobs):
    g.require(env.get("GITHUB_ACTIONS")=="true" and env.get("GITHUB_REF")=="refs/heads/main" and
              env.get("GITHUB_EVENT_NAME")=="workflow_dispatch","formal gate requires explicit main CI dispatch")
    if env.get("GITHUB_REPOSITORY")==g.PRIVATE_REPOSITORY:
        import private_context
        d=private_context.derive(env.get("PLASMA_SOURCE_SHA"),env)
    else:
        candidate=env.get("GITHUB_SHA")
        g.require(g.is_sha(candidate,40) and env.get("GITHUB_REPOSITORY")=="ogdakke/plasma","invalid formal candidate")
        run=int(env["GITHUB_RUN_ID"]);attempt=int(env["GITHUB_RUN_ATTEMPT"])
        g.require(run>0 and attempt>0,"invalid formal run/attempt")
        d={"candidate":candidate,"repository":"ogdakke/plasma","runId":run,"runAttempt":attempt,"artifacts":{}}
    omitted=[]
    for slot,job in jobs.items():
        prefix=slot.upper()
        if env.get(prefix+"_RESULT")!="success":
            omitted.append(slot);continue
        aid=env.get(prefix+"_ID","")
        archive=env.get(prefix+"_ARCHIVE","").removeprefix("sha256:")
        manifest=env.get(prefix+"_MANIFEST","")
        if not (re.fullmatch("[1-9][0-9]{0,18}",aid) and g.is_sha(archive) and g.is_sha(manifest)):
            omitted.append(slot);continue
        d["artifacts"][slot]={"jobName":job,"artifactId":int(aid),
          "name":g.expected_artifact_name(d,slot),"archiveSha256":archive,"manifestSha256":manifest}
    g.check_trust(d)
    return d,omitted

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--checkout",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    root=a.checkout.resolve(strict=True);out=a.out.resolve()
    g.require(not out.is_relative_to(root),"formal trust output must be external")
    policy=g.read_json(root/"verification/fresh/policy.json")
    d,omitted=derive(os.environ,policy["jobs"])
    if g.private_trust(d):
        g.check_private_source(root,d)
        g.PrivateGitHubRun(d).verify_private_repo()
    with out.open("x",encoding="utf-8") as f:json.dump(d,f,sort_keys=True);f.write("\n")
    print("Formal gate genuine producer slots:",sorted(d["artifacts"]),"; missing/failed:",sorted(omitted))

if __name__=="__main__":main()
