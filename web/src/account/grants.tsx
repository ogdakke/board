import {useEffect,useState} from "react"
import {Button} from "../components/ui/button"
import {Input} from "../components/ui/input"
import {ErrorNote} from "../components/common"
import {ApiError,createReadGrant,getOwnerGrantManagement,grantActorId,revokeReadGrant,type Channels,type ManagedGrant,type ManagedClient,type ReadGrant,type Session,type Workspace} from "../lib/api"
import {useAction,useView} from "../lib/hooks"

export function ReadGrantPanel({session,workspace,grantActor,channels,channelsLoading,onSessionEnd}:{session:Extract<Session,{state:"signedIn"}>;workspace:Workspace;grantActor?:string;channels:Channels["channels"];channelsLoading:boolean;onSessionEnd:()=>void}){
  const [actor,setActor]=useState(grantActor??""),[lookup,setLookup]=useState(grantActor??""),[expanded,setExpanded]=useState<boolean|undefined>(),[selected,setSelected]=useState<string[]>([]),[confirmed,setConfirmed]=useState(false),[grant,setGrant]=useState<ReadGrant|null>(null),[revoked,setRevoked]=useState(false),[revokeConfirmed,setRevokeConfirmed]=useState(false)
  const create=useAction(onSessionEnd),revoke=useAction(onSessionEnd)
  const management=useView("owner-grants|"+workspace.id+"|"+lookup,s=>getOwnerGrantManagement(session,workspace.id,lookup,s),onSessionEnd)
  const data=management.view.kind==="value"?management.view.data:null
  const denied=management.view.kind==="error"&&management.view.error instanceof ApiError&&["denied","missing","signedOut"].includes(management.view.error.kind)
  useEffect(()=>{if(denied){setGrant(null);setRevoked(false);setRevokeConfirmed(false);setSelected([]);setConfirmed(false);setActor("");setExpanded(false);create.clear();revoke.clear()}},[denied])
  const verified=data?.clients.filter(c=>c.actorId===actor&&c.active&&c.scopes.includes("board:read"))??[]
  const visible=channels.filter((c,i)=>grantActorId(c.id)&&channels.findIndex(x=>x.id===c.id)===i)
  const selectedVisible=selected.filter(id=>visible.some(c=>c.id===id))
  const ambiguous=create.error instanceof ApiError&&create.error.kind==="unknownCommit"
  const revokeAmbiguous=revoke.error instanceof ApiError&&revoke.error.kind==="unknownCommit"
  const showCreate=expanded??(!!grantActor&&actor===grantActor&&verified.length>0)
  const canCreate=verified.length>0&&grantActorId(actor)&&selectedVisible.length>0&&selectedVisible.length===selected.length&&confirmed&&!create.busy&&!ambiguous&&!grant
  function changeActor(value:string){setExpanded(true);setActor(value);setConfirmed(false);create.clear()}
  function selectChannel(id:string,checked:boolean){setSelected(v=>checked?[...new Set([...v,id])]:v.filter(x=>x!==id));setConfirmed(false);create.clear()}
  if(denied)return <p className="muted">Only the active workspace owner may manage registered agents.</p>
  if(management.view.kind==="loading"&&!grant)return <p role="status">Checking owner permissions…</p>
  if(management.view.kind==="error"&&!grant)return <><p className="muted">Only the active workspace owner may manage registered agents.</p>{!(management.view.error instanceof ApiError&&management.view.error.kind==="denied")&&<ErrorNote error={management.view.error} retry={management.reload}/>}</>
  return <section className="grant-panel" aria-labelledby="grant-heading">
    <h3 id="grant-heading">Read-only agent access</h3>
    {data&&<section className="grant-history" aria-labelledby="grant-history-heading"><h3 id="grant-history-heading">Existing grants</h3>{!data.grants.length?<p className="muted">No grants yet.</p>:data.grants.map(g=><ManagedGrantRow key={g.grantId} grant={g} clients={data.clients} session={session} workspace={workspace} onReload={management.reload} onSessionEnd={onSessionEnd}/>)}{(data.moreClients||data.moreGrants)&&<p className="muted">Showing at most 100 records of each type. Contact your operator to manage additional records.</p>}<Button type="button" variant="outline" onClick={management.reload}>Refresh grant status</Button></section>}
    {!grant&&<Button type="button" variant="outline" aria-expanded={showCreate} onClick={()=>setExpanded(!showCreate)}>{showCreate?"Close new grant":"New read-only grant"}</Button>}
    {grant&&<Button type="button" variant="outline" disabled={create.busy||revoke.busy||revokeAmbiguous} onClick={()=>{setGrant(null);setRevoked(false);setRevokeConfirmed(false);setSelected([]);setConfirmed(false);create.clear();revoke.clear();setExpanded(true)}}>New read-only grant</Button>}
    {!grant?(showCreate?<form className="grant-form" onSubmit={e=>{e.preventDefault();if(!canCreate)return;create.run(s=>createReadGrant(session,workspace.id,actor,[...selectedVisible],s),g=>{setGrant(g);management.reload()})}}>
      <p className="muted">Select a previously registered client or enter the exact agent ID from your trusted operator. A link never creates permission.</p>
      {!!data?.clients.length&&<div className="grant-client-list" aria-label="Verified registered clients">{data.clients.map(c=><Button key={c.clientId} type="button" variant="outline" disabled={!c.active||!c.scopes.includes("board:read")||create.busy||ambiguous} onClick={()=>changeActor(c.actorId)}>{c.displayName} ({c.clientId})</Button>)}</div>}
      <label htmlFor="grant-agent">Registered agent ID</label>
      <Input id="grant-agent" className="grant-identifier" value={actor} onChange={e=>changeActor(e.target.value)} autoComplete="off" spellCheck={false} maxLength={128} required disabled={create.busy||ambiguous}/>
      <Button type="button" variant="outline" disabled={!grantActorId(actor)||create.busy||ambiguous} onClick={()=>{setConfirmed(false);if(actor===lookup)management.reload();else setLookup(actor)}}>Verify agent</Button>
      {verified.length>0?<p className="muted">Verified registered client{verified.length>1?"s":""}: {verified.map(c=>`${c.displayName} (${c.clientId})`).join(", ")}. Permission is attached to the actor; each OAuth client still requires explicit consent.</p>:<p className="muted">No verified active registered client for this exact actor and read-only scope.</p>}
      <dl className="task-facts grant-facts"><div><dt>Workspace</dt><dd>{workspace.name}</dd></div><div><dt>Permission</dt><dd><code>board:read</code> (no writes)</dd></div><div><dt>Duration</dt><dd>30 days</dd></div></dl>
      <fieldset className="grant-channels" disabled={create.busy||ambiguous||channelsLoading}><legend>Channels to allow</legend>
        {channelsLoading?<p role="status">Loading channels…</p>:visible.length?visible.map(c=><label className="grant-checkbox" key={c.id}><input type="checkbox" checked={selected.includes(c.id!)} onChange={e=>selectChannel(c.id!,e.target.checked)}/><span>#{c.path}</span></label>):<p className="muted">No verified channels available. Open a workspace with channels and try again.</p>}
      </fieldset>
      <p className="muted">Only selected, currently visible channels are included. No automatic access to future channels.</p>
      <label className="grant-checkbox grant-confirm"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)} disabled={create.busy||ambiguous}/><span>I recognize this exact registered agent ID and approve read-only access to the selected channels for 30 days.</span></label>
      {!!create.error&&<ErrorNote error={create.error}/>}
      {ambiguous&&<p className="notice" role="alert">The grant outcome could not be verified. Do not retry until you or your operator have checked its status.</p>}
      <Button type="submit" disabled={!canCreate}>{create.busy?"Creating grant…":"Create read-only grant"}</Button>
    </form>:null):<div className="grant-result" role="status">
      <p className="grant-success">{revoked?"Grant revoked.":"Read-only grant created."}</p>
      <dl className="task-facts grant-facts"><div><dt>Agent ID</dt><dd className="grant-identifier">{grant.actorId}</dd></div><div><dt>Grant ID</dt><dd className="grant-identifier">{grant.grantId}</dd></div><div><dt>Expires</dt><dd>{new Date(grant.expiresMs).toLocaleString()}</dd></div></dl>
      {!revoked&&<><p>Return to your connecting app to approve its OAuth consent. The grant alone does not issue a token.</p><label className="grant-checkbox"><input type="checkbox" checked={revokeConfirmed} onChange={e=>setRevokeConfirmed(e.target.checked)} disabled={revoke.busy||revokeAmbiguous}/><span>Revoke this grant and stop its current access.</span></label>{!!revoke.error&&<ErrorNote error={revoke.error}/>}<Button variant="outline" disabled={!revokeConfirmed||revoke.busy||revokeAmbiguous} onClick={()=>revoke.run(s=>revokeReadGrant(session,workspace.id,grant.grantId,s),()=>{setRevoked(true);management.reload()})}>{revoke.busy?"Revoking…":"Revoke grant"}</Button></>}
    </div>}
  </section>
}

function ManagedGrantRow({grant,clients,session,workspace,onReload,onSessionEnd}:{grant:ManagedGrant;clients:ManagedClient[];session:Extract<Session,{state:"signedIn"}>;workspace:Workspace;onReload:()=>void;onSessionEnd:()=>void}){
  const [confirm,setConfirm]=useState(false),action=useAction(onSessionEnd)
  const blocked=action.error instanceof ApiError&&action.error.kind==="unknownCommit"
  const labels=clients.filter(c=>c.actorId===grant.actorId).map(c=>c.displayName)
  return <article className="grant-history-row"><div><strong>{labels.join(", ")||"Registered agent"}</strong> · {grant.state}</div><span className="grant-identifier">{grant.actorId}</span><p className="muted">{grant.scopes.join(", ")} · {grant.channelCount===null?"Workspace scope":`${grant.channelCount} selected channel${grant.channelCount===1?"":"s"}`} · expires {new Date(grant.expiresMs).toLocaleString()}</p>{grant.state==="active"&&<><label className="grant-checkbox"><input type="checkbox" checked={confirm} onChange={e=>setConfirm(e.target.checked)} disabled={action.busy||blocked}/><span>Revoke this grant and stop its current access.</span></label>{!!action.error&&<ErrorNote error={action.error}/>}<Button type="button" variant="outline" disabled={!confirm||action.busy||blocked} onClick={()=>action.run(s=>revokeReadGrant(session,workspace.id,grant.grantId,s),()=>{setConfirm(false);onReload()})}>{action.busy?"Revoking…":"Revoke this grant"}</Button></>}</article>
}
