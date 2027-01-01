"""Differential against the unmodified pinned Vercel board grant explanation.

Run with an isolated upstream package source tree and its locked dependencies,
via BOARD_UPSTREAM_PACKAGE, plus test_native.py's bin/helper/python arguments.
Creates synthetic local fixture identities only; no hosted identity claims.
"""
import hashlib, json, os, subprocess
from pathlib import Path
from urllib.parse import urlencode
from test_native import HttpOAuth

# Exact upstream commit for the grant oracle. These files are unchanged from
# the earlier contract pin, but the checkout must be this commit and no other.
PIN = "4909290067f3c647939959e795be4f6fce93d401"
HASHES = {
    "src/server/access.ts": "2be1c11d6077969f4b49fa85b0cb8bf64a23c4d0bea28b9c5d55a6856e7b736f",
    "src/server/grants.ts": "b5183df6f3033b17c6330e6b2935363f052b30bded6f883cbcf8920a1c00ec0e",
}
ZOD_VERSION = "4.6.5"

def verify_pinned(upstream: Path, check_zod: bool = True):
    """Refuse any checkout except the exact pinned commit and file hashes."""
    git = subprocess.run(
        ["git", "-C", str(upstream), "rev-parse", "HEAD"],
        text=True, capture_output=True,
    )
    assert git.returncode == 0, ("not a git checkout", upstream, git.stderr.strip())
    head = git.stdout.strip()
    assert head == PIN, ("upstream commit is not pinned", head, PIN)
    for path, digest in HASHES.items():
        assert hashlib.sha256((upstream / path).read_bytes()).hexdigest() == digest, (PIN, path)
    if check_zod:
        assert json.loads((upstream / "node_modules/zod/package.json").read_text())["version"] == ZOD_VERSION, (PIN, ZOD_VERSION)
    return head
NODE = """
import {pathToFileURL} from 'node:url'
const {explainGrants} = await import(pathToFileURL(process.argv[1] + '/src/server/grants.ts'))
let input = ''; for await (const chunk of process.stdin) input += chunk
const tests = JSON.parse(input)
const output = tests.map(({facts, path}) => {
  const x = explainGrants(facts, path)
  return [x.pattern, x.over, x.level, x.grants.map(g=>g.id).sort(), x.permissions]
})
console.log(JSON.stringify(output))
"""

def main():
    upstream = Path(os.environ["BOARD_UPSTREAM_PACKAGE"]).resolve()
    verify_pinned(upstream)
    t=HttpOAuth();t.setUp()
    try:
        from test_native import ORIGIN
        base="/workspaces/"+t.ws+"/grants"
        user={"kind":"user","userId":t.uid};app={"kind":"app","app":t.client}
        for ps,can in [
            ([{"kind":"everyone"}],{"security/":[],"ci/":["read"]}),
            ([{"kind":"all-users"}],{"ci/":["post"],"docs/":["react"]}),
            ([user],{"security/":["read"],"ci/test":["post"]}),
            ([user],{"ci/test":["react"],"docs/":["label"]}),
            ([{"kind":"all-apps"}],{"ci/":["post"],"security/":["read"]}),
            ([app],{"security/":[],"docs/":["sync"],"ci/test":["label"]}),
            ([app],{"ci/test":["post"],"docs/":["post"]}),
        ]:
            t.json_response(t.post_json(base,dict(principals=ps,can=can)))
        cases=[];actual=[]
        for phase in [0,1]:
            gs=t.json_response(t.get(base,origin=ORIGIN))["grants"]
            for caller,query in [({"kind":"user","userId":t.uid},{"user":t.uid}),({"kind":"app","clientId":t.client},{"app":t.client})]:
                facts=dict(caller=caller,grants=gs,member=True,teamApp=True)
                for path in ["ci","ci/test","ci/test/deep","ci-other","security","security/incident","docs","docs/sub","other"]:
                    x=t.json_response(t.get(base+"/explain?"+urlencode(dict(channel=path,**query)),origin=ORIGIN))
                    actual.append([x["pattern"],x["over"],x["level"],sorted(g["id"] for g in x["grants"]),x["can"]])
                    cases.append(dict(facts=facts,path=path))
            if phase==0:
                t.json_response(t.post_json(base+"/default/revoke",{}))
        out=subprocess.run(["node","--experimental-strip-types","--input-type=module","-e",NODE,str(upstream)],input=json.dumps(cases),text=True,capture_output=True,check=True)
        expected=json.loads(out.stdout)
        for i,(wanted,got) in enumerate(zip(expected,actual,strict=True)):
            assert wanted==got,(i,wanted,got)
        print(f"{len(cases)} actual native HTTP explanations vs pinned {PIN}: zero differences")
    finally:
        t.doCleanups()
if __name__=="__main__":
    main()
