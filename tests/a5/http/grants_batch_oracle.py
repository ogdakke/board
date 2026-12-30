"""Differential for supported upstream grant change reach/admission/lockout.
Uses actual signed-in owner/admin requests and pinned pure Vercel functions.
The cases deliberately avoid unsupported hosted identity kinds."""
import json, os, subprocess
from pathlib import Path
from test_native import HttpOAuth, ORIGIN
from grants_explain_oracle import HASHES, PIN
import hashlib

NODE = """
import {pathToFileURL} from 'node:url'
const root=process.argv[1]
const {grantAccess}=await import(pathToFileURL(root+'/src/server/grants.ts'))
const {checkGrantChange}=await import(pathToFileURL(root+'/src/server/access.ts'))
let input='';for await(const chunk of process.stdin)input+=chunk
const cases=JSON.parse(input)
const result=cases.map(({before,after,callerId,changes,goAhead})=>{
  const caller={kind:'user',userId:callerId}
  const access=grants=>grantAccess({caller,grants,member:true})
  const standing=access(before), then=access(after)
  if(!standing)return 403
  for(const change of changes){
    const denied=checkGrantChange({...standing,after,...change,...(!goAhead&&then?{then}:{})})
    if(denied)return denied.reason==='lockout'?409:403
  }
  return 200
})
console.log(JSON.stringify(result))
"""

def main():
    upstream=Path(os.environ["BOARD_UPSTREAM_PACKAGE"]).resolve()
    for path,digest in HASHES.items():
        assert hashlib.sha256((upstream/path).read_bytes()).hexdigest()==digest,(PIN,path)
    t=HttpOAuth();t.setUp()
    try:
        path="/workspaces/"+t.ws+"/grants"
        uid,owner=t.as_grant_admin();admin=t.cookies.copy(),t.csrf
        user=lambda uid:{"kind":"user","userId":uid}
        g=lambda ps,can:{"principals":ps,"can":can}
        own=user(uid);everyone={"kind":"everyone"};group={"kind":"all-users"}
        lock=g([everyone],{"security/":["read"],"security/fold/":[]})
        keep=g([own],{"security/":"all","security/fold/":"all"})
        partial=g([own],{"security/":"all"})
        open_ci=g([group],{"ci/":["post"]})
        deny_own=g([own],{"security/":[]})
        deny_all=g([everyone],{"security/":[]})
        give_all=g([everyone],{"security/":["read"]})
        broad=g([own],{"*":"all"})
        inputs=[
            ([],[lock],False),([], [lock],True),
            ([],[lock,keep],False),([], [keep,lock],False),
            ([],[partial,lock],False),([], [lock,partial],True),
            ([deny_own],[open_ci],False),
            ([deny_own],[open_ci,keep],True),
            ([deny_own,give_all],[open_ci],False),
            ([deny_all],[broad],False),
            ([deny_own],[broad],False),
            ([deny_all],[keep],True),
            ([deny_all,keep],[open_ci],False),
            ([deny_all],[open_ci,partial],False),
        ]
        rows=lambda:t.json_response(t.get(path,origin=ORIGIN))["grants"]
        cases=[];got=[]
        for contains,made,go in inputs:
            # Persistent preconditions are written by the verified owner,
            # each test runs in the actual admin browser context.
            t.cookies,t.csrf=owner[0].copy(),owner[1]
            for old in rows():
                if old["id"]!="default":t.json_response(t.post_json(path+"/"+old["id"]+"/revoke",{}))
            for old in contains:t.json_response(t.post_json(path,old))
            before=rows()
            cases.append(dict(before=before,after=before+made,callerId=uid,changes=[{"changed":g} for g in made],goAhead=go))
            t.cookies,t.csrf=admin[0].copy(),admin[1]
            answer=t.post_json(path+"/batch",{"grants":made,"lockMeOut":go})
            got.append(answer["status"])
            t.cookies,t.csrf=owner[0].copy(),owner[1]
            after=rows()
            if answer["status"]==200: assert len(after)==len(before)+len(made)
            else: assert after==before
        expected=json.loads(subprocess.run(["node","--experimental-strip-types","--input-type=module","-e",NODE,str(upstream)],input=json.dumps(cases),text=True,capture_output=True,check=True).stdout)
        assert expected==got,(expected,got)
        print(f"{len(cases)} actual native HTTP batch decisions and resulting grant sets vs pinned {PIN}: zero differences")
    finally:t.doCleanups()
if __name__=="__main__":main()
