"""Differential grant-write table: pinned Board checkGrantChange vs Plasma.

The same generated matrix of patterns, everyone-grant presence, x-board-can
narrowing, owner/admin roles and create/add/remove/can/revoke operations is
judged by the pinned upstream pure checkGrantChange and by actual native HTTP
grant routes in a disposable SQLite workspace. It fails if Plasma allows any
case Board refuses and prints every case where Plasma is stricter.
"""
import hashlib,json,os,subprocess
from pathlib import Path
from test_native import HttpOAuth, ORIGIN
from grants_explain_oracle import HASHES, PIN

NODE = r"""
import {pathToFileURL} from 'node:url'
const root=process.argv[1]
const {compileAccess,parseCan,checkGrantChange}=await import(pathToFileURL(root+'/src/server/access.ts'))
const {grantAccess}=await import(pathToFileURL(root+'/src/server/grants.ts'))
const NO=compileAccess([])
let input='';for await(const chunk of process.stdin)input+=chunk
const cases=JSON.parse(input)
const result=cases.map((c)=>{
  const scoped=text=>compileAccess(parseCan(text))
  if(c.role==='owner'&&!c.narrowing)return {status:200,reason:null}
  const access=(grants)=>{
    if(c.role==='owner'){const a=scoped(c.narrowing);return {caller:a,own:a}}
    const facts={caller:{kind:'user',userId:c.uid},grants,member:true}
    if(c.narrowing)facts.can=parseCan(c.narrowing)
    return grantAccess(facts)
  }
  const before=access(c.before)
  if(!before)return {status:403,reason:'reach',pattern:null,permission:'manage'}
  const change={caller:before.caller,own:before.own,after:c.after,...c.change}
  if(!c.lockMeOut){
    if(c.role==='owner')change.then={caller:before.caller,own:before.own}
    else{
      const after=access(c.after)
      change.then=after?{caller:after.caller,own:after.own}:{caller:NO,own:NO}
    }
  }
  const refused=checkGrantChange(change)
  if(!refused)return {status:200,reason:null}
  return {status:refused.reason==='lockout'?409:403,reason:refused.reason,pattern:refused.pattern??null,permission:refused.permission??null}
})
console.log(JSON.stringify(result))
"""

PATTERNS=["*","general/","general","general/sub"]
NARROWINGS=[("none",None),("subtree","general/=manage"),("exact","general=manage"),("override","*=manage;general=read")]
ROLES=["owner","admin"]
OPS=["create","add","remove","can","revoke"]

def user(uid):return {"kind":"user","userId":uid}
def grant(gid,principals,can):return {"id":gid,"principals":principals,"can":can}
def written_bits(permissions):
    if permissions=="all":return 63,64
    raw=0
    for p in permissions:raw|={"read":1,"post":2,"react":4,"label":8,"sync":16,"manage":32}[p]
    bits=63 if (raw&32 or raw==64) else ((raw|1) if raw&28 else raw)
    return bits,raw

def clear_and_seed(t,before):
    t.sql("DELETE FROM board_grant_can")
    t.sql("DELETE FROM board_grant_principals")
    t.sql("DELETE FROM board_grants")
    ws=t.ws
    for g in before:
        t.sql("INSERT INTO board_grants(workspace_id,grant_id,updated_by_actor_id,updated_ms) VALUES(?,?,NULL,NULL)",(ws,g["id"]))
        for p in g["principals"]:
            key=p.get("userId","") if p["kind"]=="user" else ""
            t.sql("INSERT INTO board_grant_principals(workspace_id,grant_id,kind,principal_key) VALUES(?,?,?,?)",(ws,g["id"],p["kind"],key))
        for pat,perms in g["can"].items():
            bits,written=written_bits(perms)
            t.sql("INSERT INTO board_grant_can(workspace_id,grant_id,pattern,permissions,written) VALUES(?,?,?,?,?)",(ws,g["id"],pat,bits,written))

def make_case(t,admin_uid,pattern,everyone_present,narrow_name,narrowing,role,op):
    caller_uid=t.uid if role=="owner" else admin_uid
    before=[grant("caller",[user(caller_uid)],{pattern:"all"})]
    if everyone_present:before.append(grant("everyone",[{"kind":"everyone"}],{"*":["read"]}))
    change={}
    if op=="create":
        after=before+[grant("target",[user(caller_uid)],{pattern:["read"]})]
        change={"changed":{"can":{pattern:["read"]}}}
        body={"principals":[user(caller_uid)],"can":{pattern:["read"]}}
        path="/workspaces/"+t.ws+"/grants"
    elif op=="add":
        before.append(grant("target",[user("other-user")],{pattern:["read"]}))
        after=[g for g in before if g["id"]!="target"]+[grant("target",[user("other-user"),{"kind":"all-users"}],{pattern:["read"]})]
        change={"revoked":{"can":{pattern:["read"]}},"changed":{"can":{pattern:["read"]}}}
        body={"add":[{"kind":"all-users"}]}
        path="/workspaces/"+t.ws+"/grants/target/update"
    elif op=="remove":
        before.append(grant("target",[user("other-user"),{"kind":"all-users"}],{pattern:["read"]}))
        after=[g for g in before if g["id"]!="target"]+[grant("target",[user("other-user")],{pattern:["read"]})]
        change={"revoked":{"can":{pattern:["read"]}}}
        body={"remove":[{"kind":"all-users"}]}
        path="/workspaces/"+t.ws+"/grants/target/update"
    elif op=="can":
        before.append(grant("target",[{"kind":"all-users"}],{pattern:["read"]}))
        after=[g for g in before if g["id"]!="target"]+[grant("target",[{"kind":"all-users"}],{pattern:["read","post"]})]
        change={"revoked":{"can":{pattern:["read"]}},"changed":{"can":{pattern:["read","post"]}}}
        body={"can":{pattern:["read","post"]}}
        path="/workspaces/"+t.ws+"/grants/target/update"
    else:
        before.append(grant("target",[{"kind":"all-users"}],{pattern:["read"]}))
        after=[g for g in before if g["id"]!="target"]
        change={"revoked":{"can":{pattern:["read"]}}}
        body={}
        path="/workspaces/"+t.ws+"/grants/target/revoke"
    return dict(before=before,after=after,change=change,role=role,uid=caller_uid,narrowing=narrowing,lockMeOut=False,pattern=pattern,everyone=everyone_present,narrow=narrow_name,op=op,body=body,path=path)

def main():
    upstream=Path(os.environ["BOARD_UPSTREAM_PACKAGE"]).resolve()
    for path,digest in HASHES.items():
        assert hashlib.sha256((upstream/path).read_bytes()).hexdigest()==digest,(PIN,path)
    t=HttpOAuth();t.setUp()
    try:
        admin_uid,owner_session=t.as_grant_admin("admin")
        admin_session=(t.cookies.copy(),t.csrf)
        sessions={"owner":owner_session,"admin":admin_session}
        cases=[]
        for pattern in PATTERNS:
            for everyone_present in (False,True):
                for narrow_name,narrowing in NARROWINGS:
                    for role in ROLES:
                        for op in OPS:
                            cases.append(make_case(t,admin_uid,pattern,everyone_present,narrow_name,narrowing,role,op))
        proc=subprocess.run(["node","--experimental-strip-types","--input-type=module","-e",NODE,str(upstream)],input=json.dumps(cases),text=True,capture_output=True,check=True)
        board=json.loads(proc.stdout)
        assert len(board)==len(cases)
        rows=[]
        for c,b in zip(cases,board,strict=True):
            clear_and_seed(t,c["before"])
            t.cookies,t.csrf=sessions[c["role"]][0].copy(),sessions[c["role"]][1]
            extra=f"X-Board-CSRF: {t.csrf}\r\n"
            if c["narrowing"] is not None:extra+=f"x-board-can: {c['narrowing']}\r\n"
            r=t.request(c["path"],method="POST",body=json.dumps(c["body"]),origin=ORIGIN,ctype="application/json",extra=extra)
            status=r["status"]
            error=None
            if status!=200:
                try:error=json.loads(r["body"]).get("error",{}).get("code")
                except Exception:error="unreadable"
            rows.append(dict(pattern=c["pattern"],everyone="yes" if c["everyone"] else "no",narrow=c["narrow"],role=c["role"],op=c["op"],board=b["status"],plasma=status,board_reason=b["reason"],board_pattern=b.get("pattern"),board_permission=b.get("permission"),plasma_error=error))
        allowed_board_refused=[r for r in rows if r["plasma"]==200 and r["board"]!=200]
        stricter=[r for r in rows if r["board"]==200 and r["plasma"]!=200]
        assert not allowed_board_refused,("Plasma allowed where Board refused",allowed_board_refused[:5])
        print(f"DIFFERENTIAL_TOTAL={len(rows)}")
        pairs={}
        for r in rows:pairs[(r["board"],r["plasma"])]=pairs.get((r["board"],r["plasma"]),0)+1
        print("PAIRS="+json.dumps({f"{a}/{b}":n for (a,b),n in sorted(pairs.items())},sort_keys=True))
        print(f"STRICTER_COUNT={len(stricter)}")
        for r in stricter:print("STRICTER "+json.dumps(r,sort_keys=True))
        print("TABLE_BEGIN")
        print("| op | pattern | everyone | narrowing | role | Plasma | Board |")
        print("|---|---|---|---|---|---|---|")
        for r in rows:
            print(f"| {r['op']} | {r['pattern']} | {r['everyone']} | {r['narrow']} | {r['role']} | {r['plasma']} | {r['board']} |")
        print("TABLE_END")
        print(f"{len(rows)} actual native HTTP grant-write decisions vs pinned {PIN}: zero Plasma-allows/Board-refuses cases; {len(stricter)} Plasma-stricter cases")
    finally:t.doCleanups()
if __name__=="__main__":main()
