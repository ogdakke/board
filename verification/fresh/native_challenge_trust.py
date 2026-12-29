#!/usr/bin/env python3
"""Build a narrow diagnostic trust document ONLY from CI needs outputs."""
import argparse
import json
import os
from pathlib import Path
import re
import gate as g
p=argparse.ArgumentParser()
p.add_argument("--out",type=Path,required=True)
p.add_argument("--join",action="store_true")
p.add_argument("--product",action="store_true")
p.add_argument("--proof",action="store_true")
a=p.parse_args()
assert os.environ.get("GITHUB_ACTIONS")=="true"
run=int(os.environ["GITHUB_RUN_ID"]);attempt=int(os.environ["GITHUB_RUN_ATTEMPT"])
d={"candidate":os.environ["GITHUB_SHA"],"repository":os.environ["GITHUB_REPOSITORY"],
   "runId":run,"runAttempt":attempt,"artifacts":{}}
if os.environ.get("GITHUB_REPOSITORY")==g.PRIVATE_REPOSITORY:
    import private_context
    d=private_context.derive(os.environ["PLASMA_SOURCE_SHA"])
    g.PrivateGitHubRun(d).verify_private_repo()
assert d["repository"]=="ogdakke/plasma" and re.fullmatch("[0-9a-f]{40}",d["candidate"])
for slot in ("build",)+(("challenge",) if a.join else ())+(("product",) if a.product else ())+(("proof",) if a.proof else ()):
    prefix=slot.upper()
    archive=os.environ[prefix+"_ARCHIVE"].removeprefix("sha256:")
    manifest=os.environ[prefix+"_MANIFEST"]
    aid=int(os.environ[prefix+"_ID"])
    assert aid>0 and re.fullmatch("[0-9a-f]{64}",archive) and re.fullmatch("[0-9a-f]{64}",manifest)
    d["artifacts"][slot]={"jobName":"fresh-"+slot,"artifactId":aid,
      "name":g.expected_artifact_name(d,slot),"archiveSha256":archive,"manifestSha256":manifest}
g.check_trust(d)
with a.out.open("x",encoding="utf-8") as f:json.dump(d,f,sort_keys=True);f.write("\n")
