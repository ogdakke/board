#!/usr/bin/env python3
"""Authenticate actual same-run native/browser producer artifacts before packaging OCI.
Only direct needs outputs/provider metadata; no raw data or runtime credentials.
"""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import gate as g

def verify(checkout,candidate,env=os.environ,root_only=False):
    g.check_checkout(checkout,candidate)
    run=int(env["GITHUB_RUN_ID"]);attempt=int(env["GITHUB_RUN_ATTEMPT"])
    if env.get("GITHUB_REPOSITORY")==g.PRIVATE_REPOSITORY:
        import private_context
        trust=private_context.derive(candidate,env)
        g.check_private_source(checkout,trust)
        ci=g.PrivateGitHubRun(trust)
    else:
        trust={"candidate":candidate,"repository":env["GITHUB_REPOSITORY"],"runId":run,"runAttempt":attempt}
        ci=g.GitHubRun(trust["repository"],run,attempt,candidate)
    members=(("ROOT","native-root-build","plasma-root","root"),
             ("BROWSER","fresh-browser-build","plasma-browser-products","browser-products"))
    for prefix,job,name,slot in members[:1] if root_only else members:
        ident=int(env[prefix+"_ID"]);archive=env[prefix+"_ARCHIVE"].removeprefix("sha256:")
        g.require(ident>0 and g.is_sha(archive),"invalid OCI direct needs input")
        name=g.expected_artifact_name(trust,slot) if g.private_trust(trust) else f"{name}-{run}-{attempt}"
        ci.verify({"jobName":job,"artifactId":ident,"name":name,"archiveSha256":archive})

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--checkout",type=Path,required=True)
    p.add_argument("--candidate",required=True)
    p.add_argument("--root-only",action="store_true")
    a=p.parse_args()
    verify(a.checkout,a.candidate,root_only=a.root_only)
    print("Authenticated exact same-run native and browser producer artifacts")
if __name__=="__main__":main()
