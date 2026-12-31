import {useState} from "react"
import {Button} from "../components/ui/button"
import {ErrorNote} from "../components/common"
import {ApiError,getOwnerGrantManagement,revokeGrant,type ManagedGrant,type ManagedClient,type Session,type Workspace} from "../lib/api"
import {useAction,useView} from "../lib/hooks"

export function GrantPanel({session,workspace,onSessionEnd}:{session:Extract<Session,{state:"signedIn"}>;workspace:Workspace;onSessionEnd:()=>void}){
  const management=useView("owner-grants|"+workspace.id,s=>getOwnerGrantManagement(session,workspace.id,s),onSessionEnd)
  if(management.view.kind==="error")return <ErrorNote error={management.view.error} retry={management.reload}/>
  if(management.view.kind!=="value")return <p>Loading connected apps…</p>
  const data=management.view.data
  return <section className="grant-history" aria-labelledby="grant-history-heading">
    <h3 id="grant-history-heading">Connected apps</h3><p className="muted">Choose access when connecting an app through OAuth. Review or revoke it here.</p>
    {!data.grants.length?<p>No grants yet.</p>:data.grants.map(g=><ManagedGrantRow key={g.grantId} grant={g} clients={data.clients} session={session} workspace={workspace} onReload={management.reload} onSessionEnd={onSessionEnd}/>)}
    {(data.moreClients||data.moreGrants)&&<p>Showing the first 100 records.</p>}<Button type="button" variant="outline" onClick={management.reload}>Refresh grant status</Button>
  </section>
}

function ManagedGrantRow({grant,clients,session,workspace,onReload,onSessionEnd}:{grant:ManagedGrant;clients:ManagedClient[];session:Extract<Session,{state:"signedIn"}>;workspace:Workspace;onReload:()=>void;onSessionEnd:()=>void}){
  const [confirm,setConfirm]=useState(false),action=useAction(onSessionEnd)
  const blocked=action.error instanceof ApiError&&action.error.kind==="unknownCommit"
  const labels=clients.filter(c=>c.actorId===grant.actorId).map(c=>c.displayName)
  return <article className="grant-history-row"><div><strong>{labels.join(", ")||"Registered agent"}</strong> · {grant.state}</div><span className="grant-identifier">{grant.actorId}</span><p className="muted">{grant.scopes.join(", ")} · {Object.entries(grant.can).map(([pattern,verbs])=>pattern+": "+(verbs.join(", ")||"no access")).join("; ")||"No visible rules"}{grant.hiddenRules>0?` · ${grant.hiddenRules} hidden rule(s)`:""} · {grant.expiresMs===null?"Until revoked":"Expires "+new Date(grant.expiresMs).toLocaleString()}</p>{grant.state==="active"&&<><label className="grant-checkbox"><input type="checkbox" checked={confirm} onChange={e=>setConfirm(e.target.checked)} disabled={action.busy||blocked}/><span>Revoke this grant and stop its current access.</span></label>{!!action.error&&<ErrorNote error={action.error}/>}<Button type="button" variant="outline" disabled={!confirm||action.busy||blocked} onClick={()=>action.run(s=>revokeGrant(session,workspace.id,grant.grantId,s),()=>{setConfirm(false);onReload()})}>{action.busy?"Revoking…":"Revoke this grant"}</Button></>}</article>
}
