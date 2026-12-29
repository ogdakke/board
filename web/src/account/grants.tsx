import {useState} from "react"
import {Button} from "../components/ui/button"
import {Input} from "../components/ui/input"
import {ErrorNote} from "../components/common"
import {ApiError,createReadGrant,grantActorId,revokeReadGrant,type Channels,type ReadGrant,type Session,type Workspace} from "../lib/api"
import {useAction} from "../lib/hooks"

export function ReadGrantPanel({session,workspace,grantActor,channels,channelsLoading,onSessionEnd}:{session:Extract<Session,{state:"signedIn"}>;workspace:Workspace;grantActor?:string;channels:Channels["channels"];channelsLoading:boolean;onSessionEnd:()=>void}){
  const [actor,setActor]=useState(grantActor??""),[selected,setSelected]=useState<string[]>([]),[confirmed,setConfirmed]=useState(false),[grant,setGrant]=useState<ReadGrant|null>(null),[revoked,setRevoked]=useState(false),[revokeConfirmed,setRevokeConfirmed]=useState(false)
  const create=useAction(onSessionEnd),revoke=useAction(onSessionEnd)
  const visible=channels.filter((c,i)=>grantActorId(c.id)&&channels.findIndex(x=>x.id===c.id)===i)
  const selectedVisible=selected.filter(id=>visible.some(c=>c.id===id))
  const ambiguous=create.error instanceof ApiError&&create.error.kind==="unknownCommit"
  const revokeAmbiguous=revoke.error instanceof ApiError&&revoke.error.kind==="unknownCommit"
  const canCreate=grantActorId(actor)&&selectedVisible.length>0&&selectedVisible.length===selected.length&&confirmed&&!create.busy&&!ambiguous&&!grant
  function changeActor(value:string){setActor(value);setConfirmed(false);create.clear()}
  function selectChannel(id:string,checked:boolean){setSelected(v=>checked?[...new Set([...v,id])]:v.filter(x=>x!==id));setConfirmed(false);create.clear()}
  return <section className="grant-panel" aria-labelledby="grant-heading">
    <h3 id="grant-heading">Read-only agent access</h3>
    {!grant?<form className="grant-form" onSubmit={e=>{e.preventDefault();if(!canCreate)return;create.run(s=>createReadGrant(session,workspace.id,actor,[...selectedVisible],s),setGrant)}}>
      <p className="muted">Use the registered agent ID supplied by your trusted operator. A link can prefill the ID, but cannot verify the agent’s identity or create permission.</p>
      <label htmlFor="grant-agent">Registered agent ID</label>
      <Input id="grant-agent" className="grant-identifier" value={actor} onChange={e=>changeActor(e.target.value)} autoComplete="off" spellCheck={false} maxLength={128} required disabled={create.busy||ambiguous}/>
      <dl className="task-facts grant-facts"><div><dt>Workspace</dt><dd>{workspace.name}</dd></div><div><dt>Permission</dt><dd><code>board:read</code> (no writes)</dd></div><div><dt>Duration</dt><dd>30 days</dd></div></dl>
      <fieldset className="grant-channels" disabled={create.busy||ambiguous||channelsLoading}><legend>Channels to allow</legend>
        {channelsLoading?<p role="status">Loading channels…</p>:visible.length?visible.map(c=><label className="grant-checkbox" key={c.id}><input type="checkbox" checked={selected.includes(c.id!)} onChange={e=>selectChannel(c.id!,e.target.checked)}/><span>#{c.path}</span></label>):<p className="muted">No verified channels available. Open a workspace with channels and try again.</p>}
      </fieldset>
      <p className="muted">Only selected, currently visible channels are included. No automatic access to future channels.</p>
      <label className="grant-checkbox grant-confirm"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)} disabled={create.busy||ambiguous}/><span>I recognize this exact registered agent ID and approve read-only access to the selected channels for 30 days.</span></label>
      {!!create.error&&<ErrorNote error={create.error}/>}
      {ambiguous&&<p className="notice" role="alert">The grant outcome could not be verified. Do not retry until you or your operator have checked its status.</p>}
      <Button type="submit" disabled={!canCreate}>{create.busy?"Creating grant…":"Create read-only grant"}</Button>
    </form>:<div className="grant-result" role="status">
      <p className="grant-success">{revoked?"Grant revoked.":"Read-only grant created."}</p>
      <dl className="task-facts grant-facts"><div><dt>Agent ID</dt><dd className="grant-identifier">{grant.actorId}</dd></div><div><dt>Grant ID</dt><dd className="grant-identifier">{grant.grantId}</dd></div><div><dt>Expires</dt><dd>{new Date(grant.expiresMs).toLocaleString()}</dd></div></dl>
      {!revoked&&<><p>Return to your connecting app to approve its OAuth consent. The grant alone does not issue a token.</p><label className="grant-checkbox"><input type="checkbox" checked={revokeConfirmed} onChange={e=>setRevokeConfirmed(e.target.checked)} disabled={revoke.busy||revokeAmbiguous}/><span>Revoke this grant and stop its current access.</span></label>{!!revoke.error&&<ErrorNote error={revoke.error}/>}<Button variant="outline" disabled={!revokeConfirmed||revoke.busy||revokeAmbiguous} onClick={()=>revoke.run(s=>revokeReadGrant(session,workspace.id,grant.grantId,s),()=>setRevoked(true))}>{revoke.busy?"Revoking…":"Revoke grant"}</Button></>}
    </div>}
  </section>
}
