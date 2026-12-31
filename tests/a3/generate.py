"""Generate native test cases from C3 policy fixture plus explicit independent edge cases.
No policy simulation: expected outcomes are C3 or independently declared fixture assertions.
"""
import json
import sys
import copy
from pathlib import Path
src=Path(sys.argv[1])
dest=Path(sys.argv[2])
data=json.loads(src.read_text())
assert data["contract"]=="board.auth/v1"
base=data["defaults"]
def q(s): return json.dumps(s,ensure_ascii=True)
def opt(s): return ".None" if s is None else ".Some("+q(s)+")"
def vec(v): return "["+",".join(q(s) for s in v)+"]"
def ov(v): return ".None" if v is None else f".Some({vec(v)})"
def can_lines(ids):
    elems = [(x,x) for x in ids] if ids is not None else [("*",None)]
    return "["+",".join(obj("CanLine",dict(pattern=q(path),anchor_id=opt(anchor),permissions="63i64",level="3i64")) for path,anchor in elems)+"]"
def b(x): return "true" if x else "false"
def obj(name,fields): return name+" { "+", ".join(f"{k}:{v}" for k,v in fields.items())+" }"
def some(v): return ".None" if v is None else ".Some("+v+")"
def merge(a,b):
    a=copy.deepcopy(a)
    for k,v in b.items():
        a[k]=merge(a[k],v) if isinstance(v,dict) and isinstance(a.get(k),dict) else copy.deepcopy(v)
    return a
def channel(d):
    if d.get("channelId") is None: return None
    return obj("Channel",dict(workspace_id=q(d.get("channelWorkspace",d["workspaceId"])),id=q(d.get("resolvedChannel",d["channelId"])),path=q(d.get("path",d["channelId"])),visibility=q(d.get("visibility","workspace")),explicit_users=vec(d.get("explicitMembers",[])),explicit_services=vec(d.get("explicitServices",[]))))
def ref(d):
    return obj("ScopedReference",dict(object_id=q(d["objectId"]),exists=b(d.get("exists",True)),visible=b(d.get("visible",True)),workspace_id=q(d["workspaceId"]),channel_id=opt(d.get("channelId")),channel=some(channel(d))))
def grant_record(g):
    return obj("Grant",dict(id=q(g["id"]),actor_id=q(g["actorId"]),workspace_id=q(g["workspaceId"]),owner_user_id=opt(g.get("ownerUserId")),service_actor_id=opt(g.get("serviceActorId")),scopes=vec(g["scopes"]),can=can_lines(g.get("channelIds")),expires_at=".Some("+str(g["expiresAt"])+"i64)",revoked=b(g.get("revoked",False))))
def member_record(m):
    return obj("Membership",dict(id=q(m.get("id","membership-A")),user_id=q(m["userId"]),workspace_id=q(m["workspaceId"]),role=q(m["role"]),active=b(m.get("active",True))))
def service_record(s):
    return obj("ServiceIdentity",dict(actor_id=q(s["actorId"]),workspace_id=q(s["workspaceId"]),role=q(s["role"]),active=b(s.get("active",True))))
def delegation(d):
    return obj("DelegationRequest",dict(actor_id=q(d["actorId"]),kind="PrincipalKind."+d["kind"].title(),owner_membership=some(member_record(d["ownerMembership"]) if d.get("ownerMembership") else None),service=some(service_record(d["service"]) if d.get("service") else None),scopes=vec(d["scopes"]),channel_ids=ov(d.get("channelIds")),bound_can=".None",channels="["+",".join(channel(ch) for ch in d.get("channels",[]))+"]",expires_at=".Some("+str(d["expiresAt"])+"i64)"))
def target(op,d):
    glob=op in ["skills.read","workspace.create","session.revoke_self"]
    if glob:
        d=merge(d,dict(workspaceId=None,channelId=None))
    ws=d.get("workspaceId")
    task=d.get("task")
    if task is None and op=="task.claim":
        task={"ownerUserId":"other","state":"ready","assignedActorId":None}
    lease=task.get("lease") if task else None
    lease_obj=None if lease is None else obj("Lease",dict(actor_id=q(lease["actorId"]),epoch=str(lease["epoch"])+"i64",until=str(lease["until"])+"i64",proof_verified=b(lease["proofVerified"])))
    task_obj=None if task is None else obj("TaskAccess",dict(owner_user_id=q(task["ownerUserId"]),assigned_actor_id=opt(task.get("assignedActorId")),state=q(task["state"]),lease=some(lease_obj)))
    mc=d.get("membershipChange")
    mc_obj=None if mc is None else obj("MembershipChange",dict(target_role=q(mc["targetRole"]),new_role=opt(mc.get("newRole")),active_owner_count=str(mc["activeOwnerCount"])+"u64"))
    return obj("Target",dict(workspace_id=opt(ws),resolved_workspace_id=opt(d.get("resolvedWorkspace",ws)),channel_id=opt(d.get("channelId")),channel=some(channel(d)),object_id=opt(d.get("objectId","obj-A")),exists=b(d.get("exists",True)),visible=b(d.get("visible",True)),owner_actor_id=opt(d.get("ownerActorId")),owner_user_id=opt(d.get("ownerUserId")),references="["+",".join(ref(r) for r in d.get("references",[]))+"]",membership_change=some(mc_obj),task=some(task_obj),label_kind=some("LabelKind."+d["labelKind"] if d.get("labelKind") else None),session_credential_id=opt(d.get("sessionCredentialId")),delegation_request=some(delegation(d["delegationRequest"]) if d.get("delegationRequest") else None),current_grant=some(grant_record(d["currentGrant"]) if d.get("currentGrant") else None)))
def context(d,op):
    p,c,m,g=d["principal"],d["credential"],d["membership"],d["grant"]
    kind=p["kind"]
    ck={"board-access":"BoardAccess","browser-session":"BrowserSession","local-cli":"LocalCli"}[c["kind"]]
    scopes=c["scopes"]
    pscopes=p.get("scopes",scopes)
    principal=obj("Principal",dict(actor_id=q(p["actorId"]),kind="PrincipalKind."+kind.title(),user_id=opt(p.get("userId") if kind=="human" else None),on_behalf_of_user_id=opt(p.get("onBehalfOfUserId") if kind=="agent" else None),grant_id=opt(p.get("grantId") if kind!="human" else None),credential_id=q(p["credentialId"]),credential_kind="CredentialKind."+ck,audience=q(p.get("audience",c["audience"])),scopes=vec(pscopes),expires_at=str(p.get("expiresAt",c["expiresAt"]))+"i64"))
    cred=obj("Credential",dict(id=q(c.get("id",p["credentialId"])),actor_id=q(c.get("actorId",p["actorId"])),kind="CredentialKind."+ck,audience=q(c["audience"]),scopes=vec(scopes),expires_at=str(c["expiresAt"])+"i64",revoked=b(c["revoked"])))
    user=None if kind=="service" else obj("User",dict(id=q(d.get("userId", m["userId"])),active=b(d.get("userActive",True))))
    member=None if kind=="service" or d.get("noMembership") else obj("Membership",dict(id=q(m.get("id","membership-A")),user_id=q(m["userId"]),workspace_id=q(m["workspaceId"]),role=q(m["role"]),active=b(m["active"])))
    service=None
    if kind=="service":
        s=d.get("service",{"actorId":p["actorId"],"workspaceId":g["workspaceId"],"role":"member","active":True})
        service=obj("ServiceIdentity",dict(actor_id=q(s["actorId"]),workspace_id=q(s["workspaceId"]),role=q(s["role"]),active=b(s["active"])))
    grant=None if kind=="human" or d.get("noGrant") else obj("Grant",dict(id=q(g.get("id",p["grantId"])),actor_id=q(g["actorId"]),workspace_id=q(g["workspaceId"]),owner_user_id=opt(g.get("ownerUserId") if kind=="agent" else None),service_actor_id=opt(g.get("serviceActorId",p["actorId"]) if kind=="service" else None),scopes=vec(g["scopes"]),can=can_lines(g.get("channelIds")),expires_at=".Some("+str(g["expiresAt"])+"i64)",revoked=b(not g["active"])))
    board_access=obj("BoardAccess",dict(workspace_id=q(d.get("boardWorkspace",d["target"].get("workspaceId") or m["workspaceId"])),admitted=b(d.get("boardAdmitted",True)),lines="["+",".join(obj("CanLine",dict(pattern=q(p),anchor_id=".None",permissions=str(mask)+"i64",level=str(level)+"i64")) for p,mask,level in d.get("boardRules",[("*",63,3)]))+"]"))
    return obj("AuthContext",dict(available=b(d.get("available",True)),transaction_id=q(d.get("transactionId","tx-A")),request_id=q("req-A"),now=str(d["now"])+"i64",expected_audience=q(d.get("expectedAudience",base["credential"]["audience"])),transport="Transport."+d.get("transport","McpHttp"),principal=some(None if d.get("noPrincipal") else principal),credential=some(None if d.get("noCredential") else cred),user=some(user),membership=some(member),service=some(service),grant=some(grant),board_access=board_access,allow_workspace_create=b(d.get("allowWorkspaceCreate",False))))
# Extra independently declared cases are not a policy-derived expected-value oracle.
cases=list(data["policyCases"])
def add(case,op,expected,ovr):
    cases.append(dict(id=case,operation=op,expected=expected,override=ovr))
allscopes=["board:read","workspace:create","workspace:manage","membership:manage","workspace:owner","message:write","interaction:write","inbox:read","inbox:write","task:read","task:manage","task:work","attachment:write","events:read","skills:read","delegation:manage","session:manage"]
human={"principal":{"kind":"human","actorId":"human-A","userId":"usr-A","onBehalfOfUserId":None,"grantId":None},"credential":{"kind":"browser-session","scopes":allscopes},"transport":"Browser"}
owner=merge(human,{"membership":{"role":"owner"}})
admin=merge(human,{"membership":{"role":"admin"}})
viewer=merge(human,{"membership":{"role":"viewer"}})
service={"principal":{"kind":"service","actorId":"agent-A","onBehalfOfUserId":None},"service":{"actorId":"agent-A","workspaceId":"wk-A","active":True,"role":"member"}}
add("N001","message.read","NOT_FOUND",merge(owner,{"target":{"visibility":"restricted","explicitMembers":[]}}))
add("N002","message.moderate","PERMIT",merge(admin,{"target":{"visibility":"restricted","explicitMembers":["usr-A"]}}))
add("N003","message.moderate","NOT_FOUND",merge(admin,{"target":{"visibility":"restricted","explicitMembers":[]}}))
add("N004","message.create","FORBIDDEN",viewer)
add("N005","message.read","PERMIT",viewer)
add("N006","message.read","NOT_FOUND",merge(human,{"noMembership":True}))
add("N007","message.read","REVOKED_CREDENTIAL",{"userActive":False})
add("N008","message.read","NOT_FOUND",{"target":{"resolvedWorkspace":"wk-B"}})
add("N009","message.read","NOT_FOUND",{"target":{"channelWorkspace":"wk-B"}})
add("N010","message.read","NOT_FOUND",{"target":{"resolvedChannel":"ch-B"}})
add("N011","message.read","NOT_FOUND",{"target":{"channelId":None}})
add("N012","message.read","NOT_FOUND",{"target":{"objectId":None}})
add("N013","message.reply","NOT_FOUND",{"target":{"references":[{"objectId":"msg-B","workspaceId":"wk-B","channelId":"ch-B"}]}})
add("N014","message.reply","NOT_FOUND",{"target":{"references":[{"objectId":"msg-X","workspaceId":"wk-A","channelId":"ch-X","visibility":"restricted"}]}})
add("N015","message.reply","PERMIT",{"target":{"references":[{"objectId":"msg-X","workspaceId":"wk-A","channelId":"ch-X","visibility":"restricted","explicitMembers":["usr-A"]}]}})
add("N016","message.read","INVALID_CREDENTIAL",{"credential":{"actorId":"foreign-actor"}})
add("N017","message.read","INVALID_CREDENTIAL",{"credential":{"id":"foreign-credential"}})
add("N018","message.read","INVALID_CREDENTIAL",{"grant":{"actorId":"foreign-actor"}})
add("N019","message.read","INVALID_CREDENTIAL",{"grant":{"ownerUserId":"foreign-user"}})
add("N020","message.read","INVALID_CREDENTIAL",{"membership":{"workspaceId":"wk-B"}})
add("N021","message.read","AUTH_REQUIRED",{"noPrincipal":True,"noCredential":True})
add("N022","message.read","AUTH_UNAVAILABLE",{"available":False})
add("N023","message.read","REVOKED_CREDENTIAL",{"noCredential":True})
add("N024","message.read","REVOKED_CREDENTIAL",{"noGrant":True})
add("N025","message.read","INVALID_CREDENTIAL",{"credential":{"scopes":["*"]}})
add("N026","message.read","INVALID_CREDENTIAL",{"grant":{"scopes":["*"]}})
add("N027","message.read","NOT_FOUND",{"grant":{"channelIds":["ch-A"]},"target":{"channelId":"ch-B"}})
add("N028","message.read","NOT_FOUND",merge(service,{"target":{"visibility":"restricted","explicitMembers":["agent-A"]}}))
add("N029","message.read","PERMIT",merge(service,{"target":{"visibility":"restricted","explicitServices":["agent-A"]}}))
add("N030","message.read","INVALID_CREDENTIAL",merge(service,{"service":{"role":"owner"}}))
add("N031","workspace.create","PERMIT",merge(human,{"allowWorkspaceCreate":True,"noMembership":True}))
add("N032","workspace.create","FORBIDDEN",human)
add("N033","workspace.create","FORBIDDEN",{"allowWorkspaceCreate":True})
add("N034","membership.change_role","FORBIDDEN",merge(admin,{"target":{"membershipChange":{"targetRole":"admin","newRole":"viewer","activeOwnerCount":1}}}))
add("N035","membership.change_role","FORBIDDEN",merge(admin,{"target":{"membershipChange":{"targetRole":"member","newRole":"admin","activeOwnerCount":1}}}))
add("N036","membership.change_role","PERMIT",merge(owner,{"target":{"membershipChange":{"targetRole":"member","newRole":"admin","activeOwnerCount":1}}}))
add("N037","membership.remove","CONFLICT",merge(owner,{"target":{"membershipChange":{"targetRole":"owner","activeOwnerCount":1}}}))
add("N038","membership.remove","FORBIDDEN",merge(admin,{"target":{"membershipChange":{"targetRole":"owner","activeOwnerCount":2}}}))
add("N039","membership.remove","PERMIT",merge(owner,{"target":{"membershipChange":{"targetRole":"owner","activeOwnerCount":2}}}))
add("N040","session.revoke_self","PERMIT",merge(human,{"target":{"ownerActorId":"human-A","sessionCredentialId":"cred-A"}}))
add("N041","session.revoke_self","FORBIDDEN",merge(human,{"target":{"ownerActorId":"usr-A","sessionCredentialId":"cred-A"}}))
task={"ownerUserId":"usr-B","assignedActorId":None,"state":"claimed","lease":{"actorId":"agent-A","epoch":7,"until":1001,"proofVerified":True}}
add("N042","task.renew","PERMIT",{"target":{"task":task}})
add("N043","task.renew","CONFLICT",{"target":{"task":merge(task,{"lease":{"until":1000}})}})
add("N044","task.complete","CONFLICT",{"target":{"task":merge(task,{"lease":{"proofVerified":False}})}})
add("N045","task.release","FORBIDDEN",{"target":{"task":merge(task,{"lease":{"actorId":"agent-B"}})}})
add("N046","task.claim","FORBIDDEN",{"target":{"task":{"ownerUserId":"usr-B","assignedActorId":"agent-B","state":"ready"}}})
add("N047","task.claim","PERMIT",{"target":{"task":merge(task,{"lease":{"until":1000}})}})
add("N048","task.cancel","FORBIDDEN",merge(human,{"target":{"task":task}}))
add("N049","task.cancel","PERMIT",merge(admin,{"target":{"task":task}}))
# An agent recovers only tasks of its granting user, whatever that user's role.
manage=["board:read","task:read","task:manage"]
own={"credential":{"scopes":manage},"grant":{"scopes":manage},"target":{"task":{"ownerUserId":"usr-A","assignedActorId":None,"state":"blocked"}}}
for op in ("task.cancel","task.unblock","task.reopen"):
    add("N049a-"+op,op,"PERMIT",own)
    add("N049b-"+op,op,"FORBIDDEN",merge(own,{"membership":{"role":"admin"},"target":{"task":{"ownerUserId":"usr-B"}}}))
    add("N049c-"+op,op,"FORBIDDEN",merge(own,{"grant":{"scopes":["board:read","task:read"]}}))
    add("N049d-"+op,op,"FORBIDDEN",merge(own,{"membership":{"role":"viewer"}}))
add("N049e","task.block","FORBIDDEN",own)
add("N050","label.write","FORBIDDEN",merge(human,{"target":{"labelKind":"SystemOwned"}}))
add("N051","label.write","FORBIDDEN",merge(human,{"target":{"labelKind":"AuthorOnly","ownerActorId":"agent-A"}}))
add("N052","label.write","PERMIT",merge(human,{"target":{"labelKind":"AuthorOnly","ownerActorId":"human-A"}}))
add("N053","label.write","PERMIT",merge(admin,{"target":{"labelKind":"AuthorOnly","ownerActorId":"agent-A"}}))
add("N054","events.stream","FORBIDDEN",{"eventOperation":"unknown.event"})
add("N055","events.replay","NOT_FOUND",{"eventOperation":"message.read","target":{"visibility":"restricted"}})
add("N056","events.stream","REVOKED_CREDENTIAL",{"eventOperation":"task.read","grant":{"active":False}})
add("N057","message.read","NOT_FOUND",{"target":{"visibility":"restricted","explicitMembers":[]},"credential":{"scopes":[]}})
# C3 task lifecycle supplement v1.1: reviewed B4 98e3c4e expands the
# previously unsupported operation set. N058 was a pre-B4 unknown-op denial;
# its exact live-holder metadata must now permit the C2 claimed->failed work.
# Retain independent negative cases for all holder/scope/visibility fencing.
add("N058","task.fail","PERMIT",{"target":{"task":task}})
add("N058a","task.fail","FORBIDDEN",{"target":{"task":merge(task,{"lease":{"actorId":"agent-B"}})}})
add("N058b","task.fail","CONFLICT",{"target":{"task":merge(task,{"lease":{"proofVerified":False}})}})
add("N058c","task.fail","CONFLICT",{"target":{"task":merge(task,{"lease":{"until":1000}})}})
add("N058d","task.fail","CONFLICT",{"target":{"task":merge(task,{"lease":{"epoch":0}})}})
add("N058e","task.fail","CONFLICT",{"target":{"task":merge(task,{"state":"ready","lease":None})}})
add("N058f","task.fail","FORBIDDEN",{"target":{"task":task},"credential":{"scopes":["task:read"]}})
add("N058g","task.fail","FORBIDDEN",{"target":{"task":task},"grant":{"scopes":["task:read"]}})
add("N058h","task.fail","FORBIDDEN",{"target":{"task":task},"membership":{"role":"viewer"}})
add("N058i","task.fail","REVOKED_CREDENTIAL",{"target":{"task":task},"credential":{"revoked":True}})
add("N058j","task.fail","NOT_FOUND",{"target":{"task":task,"visibility":"restricted","explicitMembers":[]}})
add("N058k","task.fail","NOT_FOUND",{"target":{"task":task,"resolvedWorkspace":"wk-B"}})
add("N058l","task.fail","REVOKED_CREDENTIAL",{"target":{"task":task},"grant":{"active":False}})
add("N058m","task.block_claimed","PERMIT",{"target":{"task":task}})
add("N058n","task.block_claimed","FORBIDDEN",{"target":{"task":merge(task,{"lease":{"actorId":"agent-B"}})}})
add("N058o","task.block_claimed","CONFLICT",{"target":{"task":merge(task,{"lease":{"proofVerified":False}})}})
add("N058p","task.observe_expiry","CONFLICT",{"target":{"task":task}})
add("N058q","task.observe_expiry","PERMIT",{"target":{"task":merge(task,{"lease":{"until":1000}})}})
add("N058r","task.observe_expiry","CONFLICT",{"target":{"task":merge(task,{"lease":{"until":1000,"proofVerified":False}})}})
add("N058s","task.block","FORBIDDEN",{"target":{"task":task}})
add("N058t","task.block","PERMIT",merge(admin,{"target":{"task":task}}))
add("N058u","task.block","FORBIDDEN",merge(human,{"target":{"task":task}}))
add("N058v","task.unreviewed","FORBIDDEN",{"target":{"task":task}})
add("N059","actor.list","FORBIDDEN",{})
add("N059a","actor.list","PERMIT",merge(human,{"target":{"objectId":None}}))
add("N059b","actor.list","NOT_FOUND",merge(human,{"target":{"channelId":None,"objectId":None}}))
add("N059c","actor.list","NOT_FOUND",merge(human,{"target":{"visibility":"restricted","explicitMembers":[],"objectId":None}}))
add("N059d","actor.list","NOT_FOUND",merge(human,{"target":{"resolvedWorkspace":"wk-B","objectId":None}}))
add("N059e","actor.list","PERMIT",merge(human,{"membership":{"role":"viewer"},"target":{"objectId":None}}))
add("N060","attachment.read","NOT_FOUND",{"target":{"references":[{"objectId":"parent","workspaceId":"wk-A","channelId":"private","visibility":"restricted"}]}})
add("N061","message.read","PERMIT",{"transport":"Stdio","credential":{"kind":"local-cli"}})
add("N062","message.read","INVALID_CREDENTIAL",{"transport":"McpHttp","credential":{"kind":"local-cli"}})
add("N063","message.read","NOT_FOUND",{"target":{"visible":False}})
add("N064","message.read","FORBIDDEN",{"principal":{"scopes":[]}})

dr={"actorId":"agent-new","kind":"agent","ownerMembership":{"userId":"usr-A","workspaceId":"wk-A","role":"member"},"scopes":["board:read","message:write"],"expiresAt":1100}
gr={"id":"obj-A","actorId":"agent-new","workspaceId":"wk-A","ownerUserId":"usr-A","scopes":["board:read","message:write"],"channelIds":["ch-A"],"expiresAt":1200}
def grant_case(base_ctx,req=None,current=None,owner_id="usr-A"):
    return merge(base_ctx,{"target":{"ownerUserId":owner_id,"delegationRequest":req,"currentGrant":current}})
add("N065","grant.create","PERMIT",grant_case(human,dr))
add("N066","grant.create","FORBIDDEN",grant_case(human,merge(dr,{"scopes":["workspace:manage"]})))
# Workspace schema registration is the single delegated manage-scoped API.
# A narrower grant cannot mint it and unsupported membership mutation remains denied.
add("N066a","schema.create","FORBIDDEN",merge(human,{"membership":{"role":"member"},"target":{"channelId":None,"objectId":None}}))
schema_target={"channelId":None,"objectId":None}
add("N066b","schema.create","PERMIT",merge(owner,{"target":schema_target}))
add("N066c","schema.create","FORBIDDEN",merge(owner,{"target":schema_target,"boardRules":[("*",1,3)]}))
schema_agent={"target":schema_target,"membership":{"role":"owner"},"credential":{"scopes":["workspace:manage","board:read"]},"grant":{"scopes":["workspace:manage","board:read"],"channelIds":None}}
add("N066d","schema.create","PERMIT",schema_agent)
add("N066e","schema.create","FORBIDDEN",merge(schema_agent,{"grant":{"channelIds":["ch-A"]}}))
add("N066f","schema.create","FORBIDDEN",merge(schema_agent,{"boardRules":[("*",1,3)]}))
add("N066g","schema.read","PERMIT",merge(schema_agent,{"grant":{"channelIds":["ch-A"]}}))
add("N066h","workspace.update","FORBIDDEN",schema_agent)
add("N067","grant.create","FORBIDDEN",grant_case(human,merge(dr,{"ownerMembership":{"role":"viewer"}})))
add("N068","grant.create","FORBIDDEN",grant_case(human,merge(dr,{"ownerMembership":{"workspaceId":"wk-B"}})))
add("N069","grant.create","FORBIDDEN",grant_case(human,merge(dr,{"ownerMembership":{"active":False}})))
add("N070","grant.create","FORBIDDEN",grant_case(human,merge(dr,{"channelIds":["ch-B"]})))
add("N071","grant.create","FORBIDDEN",grant_case(human,merge(dr,{"channelIds":["ch-B"],"channels":[{"workspaceId":"wk-B","channelId":"ch-B"}]})))
add("N072","grant.create","FORBIDDEN",grant_case(admin,merge(dr,{"channelIds":["ch-B"],"channels":[{"workspaceId":"wk-A","channelId":"ch-B","visibility":"restricted","explicitMembers":["usr-A"]}],"ownerMembership":{"userId":"usr-B"}}),owner_id="usr-B"))
add("N073","grant.create","PERMIT",grant_case(admin,merge(dr,{"channelIds":["ch-B"],"channels":[{"workspaceId":"wk-A","channelId":"ch-B","visibility":"restricted","explicitMembers":["usr-A","usr-B"]}],"ownerMembership":{"userId":"usr-B"}}),owner_id="usr-B"))
add("N074","grant.create","FORBIDDEN",grant_case(human,merge(dr,{"ownerMembership":{"userId":"usr-B"}}),owner_id="usr-B"))
add("N075","grant.create","FORBIDDEN",grant_case(human,None))
add("N076","credential.issue","PERMIT",grant_case(human,merge(dr,{"channelIds":["ch-A"],"channels":[{"workspaceId":"wk-A","channelId":"ch-A"}]}),gr))
add("N077","credential.issue","FORBIDDEN",grant_case(human,dr,gr))
add("N078","credential.issue","FORBIDDEN",grant_case(human,merge(dr,{"scopes":["board:read","task:work"],"channelIds":["ch-A"],"channels":[{"workspaceId":"wk-A","channelId":"ch-A"}]}),gr))
add("N079","credential.issue","FORBIDDEN",grant_case(human,merge(dr,{"expiresAt":1201,"channelIds":["ch-A"],"channels":[{"workspaceId":"wk-A","channelId":"ch-A"}]}),gr))
add("N080","credential.issue","FORBIDDEN",grant_case(human,merge(dr,{"channelIds":["ch-A"],"channels":[{"workspaceId":"wk-A","channelId":"ch-A"}]}),merge(gr,{"revoked":True})))
add("N081","grant.revoke","PERMIT",grant_case(human,None,gr))
add("N082","grant.revoke","FORBIDDEN",grant_case(human,None,merge(gr,{"id":"other-grant"})))
add("N083","grant.revoke","FORBIDDEN",grant_case(human,None,merge(gr,{"ownerUserId":"usr-B"}),owner_id="usr-B"))
sd={"actorId":"service-new","kind":"service","service":{"actorId":"service-new","workspaceId":"wk-A","role":"viewer"},"scopes":["board:read"],"expiresAt":1100}
add("N084","grant.create","PERMIT",grant_case(admin,sd,owner_id=None))
add("N085","grant.create","FORBIDDEN",grant_case(human,sd,owner_id=None))
add("N086","grant.create","FORBIDDEN",grant_case(admin,merge(sd,{"service":{"role":"admin"}}),owner_id=None))
add("N087","skills.read","INVALID_CREDENTIAL",{"membership":{"role":"superadmin"}})
add("N088","message.read","INVALID_CREDENTIAL",{"credential":{"audience":"https://board.example.invalid/mcp/other"}})
add("N089","message.read","REVOKED_CREDENTIAL",merge(service,{"service":{"active":False}}))
add("N090","message.read","NOT_FOUND",merge(human,{"membership":{"role":"unknown"}}))


# Current workspace governance intersects (never unions with) the credential cap.
add("V6-1","message.read","NOT_FOUND",{"boardRules":[("*",0,3)]})
add("V6-2","message.read","NOT_FOUND",{"boardAdmitted":False})
add("V6-3","message.read","NOT_FOUND",{"boardWorkspace":"wk-other"})
add("V6-4","message.read","NOT_FOUND",merge(human,{"boardRules":[("*",2,3)]}))
add("V6-5","message.read","PERMIT",merge(human,{"boardRules":[("*",63,2),("ch-A",1,3)]}))
add("V6-6","message.read","NOT_FOUND",merge(human,{"boardRules":[("*",63,2),("ch-A",0,3)]}))
lines=["namespace plasma.auth.policy", "", "fn result(d: Decision) -> str { match d { .Allowed(_) => \"PERMIT\", .Denied(e) => error_code(e) } }", "fn binding(c:AuthContext,op:str,t:Target)->PermitBinding { request_binding(c,op,t) ?? PermitBinding {transaction_id:\"\",request_id:\"\",actor_id:\"\",operation:\"\",workspace_id:.None,channel_id:.None,object_id:.None,references:[]} }"]
for case in cases:
    d=merge(base,case.get("override",{}))
    op=case["operation"]
    ctx=context(d,op)
    targ=target(op,d["target"])
    call=f"authorize_event(c,{q(op)},t,{q(d['eventOperation'])})" if d.get("eventOperation") else f"authorize(c,{q(op)},t)"
    lines += [f'test "A3 {case["id"]} {op}" {{',f"    let c = {ctx}",f"    let t = {targ}",f"    let decision = {call}",f"    assert result(decision) == {q(case['expected'])}"]
    if case.get("attribution"):
        a=case["attribution"]
        lines += ["    let .Allowed(p) = decision else { assert false; return }",f"    let .Some(actor) = consume_permit(move p,binding(c,{q(op)},t)) else {{ assert false; return }}",f"    assert actor.actor_id == {q(a['actorId'])} && actor.kind == PrincipalKind.Agent",f"    assert actor.credential_id == {q(a['credentialId'])} && actor.grant_id == {opt(a['grantId'])} && actor.on_behalf_of_user_id == {opt(a['onBehalfOfUserId'])}"]
    lines += ["}"]
# Additional exact permit binding test; a mismatched request or op cannot yield attribution.
d=copy.deepcopy(base)
lines += ['test "A3 permit is bound to authorized scope and request" {',f"    let c = {context(d,'message.read')}",f"    let t = {target('message.read',d['target'])}",
"    let .Allowed(p) = authorize(c,\"message.read\",t) else { assert false;return }",
"    assert consume_permit(move p,binding(c,\"message.reply\",t)).is_none()",
"    let .Allowed(p2) = authorize(c,\"message.read\",t) else { assert false;return }",
"    let b2 = binding(c,\"message.read\",t); b2.transaction_id = \"tx-other\"",
"    assert consume_permit(move p2,b2).is_none()",
"    let .Allowed(p3) = authorize(c,\"message.read\",t) else { assert false;return }",
"    let b3 = binding(c,\"message.read\",t); b3.request_id = \"request-other\"",
"    assert consume_permit(move p3,b3).is_none()",
"    let .Allowed(p4) = authorize(c,\"message.read\",t) else { assert false;return }",
"    let b4 = binding(c,\"message.read\",t); b4.actor_id = \"agent-B\"",
"    assert consume_permit(move p4,b4).is_none()",
"    let .Allowed(p5) = authorize(c,\"message.read\",t) else { assert false;return }",
"    let b5 = binding(c,\"message.read\",t); b5.references.push(ReferenceBinding {object_id:\"different\",workspace_id:\"wk-A\",channel_id:.Some(\"ch-A\")})",
"    assert consume_permit(move p5,b5).is_none()",
"}"]
lines += ['test "A3 event permits bind the underlying read rather than admission" {',f"    let c = {context(d,'events.stream')}",f"    let t = {target('events.stream',d['target'])}",
"    let .Allowed(p) = authorize(c,\"events.stream\",t) else { assert false;return }",
"    assert consume_event_permit(move p,binding(c,\"events.stream\",t),\"task.read\").is_none()",
"    let .Allowed(p2) = authorize_event(c,\"events.stream\",t,\"task.read\") else { assert false;return }",
"    assert consume_permit(move p2,binding(c,\"events.stream\",t)).is_none()",
"    let .Allowed(p3) = authorize_event(c,\"events.stream\",t,\"task.read\") else { assert false;return }",
"    assert consume_event_permit(move p3,binding(c,\"events.stream\",t),\"message.read\").is_none()",
"    let .Allowed(p4) = authorize_event(c,\"events.stream\",t,\"task.read\") else { assert false;return }",
"    assert consume_event_permit(move p4,binding(c,\"events.stream\",t),\"task.read\").is_some()", "}"]
# Every expected bit is produced by Vercel Board's pinned grantAccess.
oracle=json.loads(Path(__file__).with_name("can-vectors.json").read_text())
for idx,(group,(cap,masks)) in enumerate(zip(oracle["grants"],oracle["vectors"],strict=True)):
    rules="["+",".join(obj("CanLine",dict(pattern=q(path),anchor_id=".None",level=f"{level}i64",permissions=f"can_expand({bits}i64)")) for level,path,bits in group)+"]"
    lines += [f'test "can pinned upstream group {idx}" {{',f"    let rules:Vec<CanLine>={rules}"]
    for path,mask in zip(oracle["paths"],masks,strict=True):
        lines += [f'    assert can_resolve(rules,{q(path)},"id",can_expand({cap}i64))=={mask}i64']
    lines += ["}"]
lines += ['test "can exact historical ID never revives or follows path reuse" {',
          '    let rules:Vec<CanLine>=[CanLine{pattern:"old",anchor_id:.Some("ch-a"),level:3i64,permissions:2i64}]',
          '    assert can_resolve(rules,"new","ch-a",63i64)==2i64',
          '    assert can_resolve(rules,"old","ch-b",63i64)==0i64',
          '    assert !can_valid_pattern("old/*") && can_valid_pattern("old/")',"}"]
dest.write_text("\n".join(lines)+"\n")
print(f"C3 {len(data['policyCases'])} policy cases, {len(cases)-len(data['policyCases'])} independent cases, 2 permit-binding cases generated; other {len(data['otherCases'])} cross-lane scenarios not asserted as integrated")
