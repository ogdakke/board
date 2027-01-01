import {useMemo,useState,type FormEvent,type ReactNode} from "react"
import {IconArrowsClockwise,IconPlus,IconTrash} from "@pierre/icons/beta"
import {Button} from "../components/ui/button"
import {Input} from "../components/ui/input"
import {Badge} from "../components/ui/badge"
import {ErrorNote} from "../components/common"
import {ApiError,createBoardGrant,explainBoardGrant,getBoardGrants,revokeBoardGrant,updateBoardGrant,type BoardCanValue,type BoardGrant,type BoardGrantCreate,type BoardGrantExplanation,type BoardGrantUpdate,type BoardPrincipal,type BoardPrincipalInput,type Session,type Workspace} from "../lib/api"
import {useAction,useView} from "../lib/hooks"

const VERBS=["read","post","react","label","sync","manage"] as const
type Rule={pattern:string;verbs:string[]}
type GrantInput={principals:BoardPrincipalInput[];can:Record<string,BoardCanValue>}
const principalKey=(p:BoardPrincipalInput)=>p.kind==="user"?"user:"+p.userId:p.kind==="app"?"app:"+p.app:p.kind
const samePrincipal=(a:BoardPrincipalInput,b:BoardPrincipalInput)=>principalKey(a)===principalKey(b)
function principalOf(p:BoardPrincipal):BoardPrincipalInput{return p.kind==="user"?{kind:"user",userId:p.userId}:p.kind==="app"?{kind:"app",app:p.clientId}:{kind:p.kind}}
function principalName(p:BoardPrincipal){if(p.kind==="user")return p.email||p.userId;if(p.kind==="app")return p.name||p.clientId;if(p.kind==="all-users")return "every user";if(p.kind==="all-apps")return "every app";return "everyone"}
function canRules(can:Record<string,BoardCanValue>):Rule[]{return Object.entries(can).sort(([a],[b])=>a<b?-1:1).map(([pattern,value])=>({pattern,verbs:value==="all"?[...VERBS]:[...value].sort((a,b)=>VERBS.indexOf(a as typeof VERBS[number])-VERBS.indexOf(b as typeof VERBS[number]))}))}
function rulesCan(rules:Rule[]):Record<string,BoardCanValue>{const out:Record<string,BoardCanValue>={};for(const r of rules)out[r.pattern]=r.verbs.length===VERBS.length?"all":[...r.verbs].sort((a,b)=>VERBS.indexOf(a as typeof VERBS[number])-VERBS.indexOf(b as typeof VERBS[number]));return out}
function ruleText(r:Rule){return r.pattern+": "+(r.verbs.length?r.verbs.join(", "):"no access")}

export function BoardGrantPanel({session,workspace,onSessionEnd}:{session:Extract<Session,{state:"signedIn"}>;workspace:Workspace;onSessionEnd:()=>void}){
  const grants=useView("workspace-grants|"+workspace.id,s=>getBoardGrants(session,workspace,s),onSessionEnd)
  const [creating,setCreating]=useState(false),[editing,setEditing]=useState<string|null>(null)
  const create=useAction(onSessionEnd)
  function after(){setCreating(false);setEditing(null);grants.reload()}
  const createBody=(input:GrantInput)=>create.run(s=>createBoardGrant(session,workspace,{principals:input.principals,can:input.can},s),after)
  if(grants.view.kind==="error")return <p className="muted">{grants.view.error instanceof ApiError&&grants.view.error.kind==="denied"?"Only workspace owners and admins can manage workspace grants.":"Workspace grant settings are unavailable."} {grants.view.kind==="error"&&!(grants.view.error instanceof ApiError&&grants.view.error.kind==="denied")&&<ErrorNote error={grants.view.error} retry={grants.reload}/>}</p>
  if(grants.view.kind!=="value")return <p>Loading workspace grants…</p>
  const rows=grants.view.data
  return <div className="grant-panel board-grant-panel">
    <h3 id="workspace-grants-heading">Workspace grants</h3>
    <p className="muted">Who may read, post, react or label in each channel pattern. OAuth consent and workspace roles still apply independently.</p>
    {!rows.length?<p className="muted">No workspace grants yet.</p>:<ul className="board-grant-list">{rows.map(grant=><BoardGrantRow key={grant.id} grant={grant} session={session} workspace={workspace} editing={editing===grant.id} onEdit={()=>{setEditing(editing===grant.id?null:grant.id);setCreating(false)}} onDone={after} onSessionEnd={onSessionEnd}/>)}</ul>}
    {creating?<GrantForm submitLabel="Create grant" busy={create.busy} onSubmit={createBody} onCancel={()=>{setCreating(false);create.clear()}}>{!!create.error&&<ErrorNote error={create.error}/>}</GrantForm>:<div className="button-row"><Button type="button" variant="outline" onClick={()=>{setCreating(true);create.clear();setEditing(null)}}><IconPlus aria-hidden="true"/> New grant</Button><Button type="button" variant="ghost" onClick={grants.reload} aria-label="Refresh workspace grants"><IconArrowsClockwise aria-hidden="true"/> Refresh</Button></div>}
    <ExplainPanel session={session} workspace={workspace} onSessionEnd={onSessionEnd}/>
  </div>
}

function BoardGrantRow({grant,session,workspace,editing,onEdit,onDone,onSessionEnd}:{grant:BoardGrant;session:Extract<Session,{state:"signedIn"}>;workspace:Workspace;editing:boolean;onEdit:()=>void;onDone:()=>void;onSessionEnd:()=>void}){
  const [confirm,setConfirm]=useState(false)
  const action=useAction(onSessionEnd),update=useAction(onSessionEnd)
  const rules=useMemo(()=>canRules(grant.can),[grant.can])
  const updateBody=(input:GrantInput)=>{
    const old= grant.principals.map(principalOf)
    const add=input.principals.filter(p=>!old.some(x=>samePrincipal(x,p)))
    const remove=old.filter(p=>!input.principals.some(x=>samePrincipal(p,x)))
    const patch:BoardGrantUpdate={can:input.can,...(add.length?{add}:{}),...(remove.length?{remove}:{})}
    update.run(s=>updateBoardGrant(session,workspace,grant.id,patch,s),onDone)
  }
  return <li className="board-grant-row">
    <div className="board-grant-head"><div className="grant-principal-list">{grant.principals.map((p,i)=><Badge key={i} variant="outline">{principalName(p)}</Badge>)}</div>{grant.capped&&<span className="muted text-xs">capped by role</span>}</div>
    <ul className="grant-rule-list">{rules.map(r=><li key={r.pattern}>{ruleText(r)}</li>)}</ul>
    <p className="muted text-xs">{grant.by?"Changed by "+grant.by:"Original grant"}{grant.at?" · "+new Date(grant.at).toLocaleString():""}</p>
    {editing&&<GrantForm initial={{principals:grant.principals.map(principalOf),rules}} submitLabel="Save grant" busy={update.busy} onSubmit={updateBody} onCancel={()=>{update.clear();onEdit()}}>{!!update.error&&<ErrorNote error={update.error}/>}</GrantForm>}
    {!editing&&<div className="grant-actions"><Button type="button" variant="outline" size="sm" disabled={action.busy||update.busy} onClick={onEdit}>Edit grant</Button></div>}
    {!editing&&<div className="grant-revoke"><label className="grant-checkbox"><input type="checkbox" checked={confirm} onChange={e=>setConfirm(e.target.checked)} disabled={action.busy}/><span>Revoke this workspace grant and remove its channel rules.</span></label>{!!action.error&&<ErrorNote error={action.error}/>}<Button type="button" variant="outline" size="sm" disabled={!confirm||action.busy} onClick={()=>action.run(s=>revokeBoardGrant(session,workspace,grant.id,false,s),()=>{setConfirm(false);onDone()})}>{action.busy?"Revoking…":"Revoke grant"}</Button></div>}
  </li>
}

function GrantForm({initial,submitLabel,busy,onSubmit,onCancel,children}:{initial?:{principals:BoardPrincipalInput[];rules:Rule[]};submitLabel:string;busy:boolean;onSubmit:(input:GrantInput)=>void;onCancel:()=>void;children?:ReactNode}){
  const [principals,setPrincipals]=useState<BoardPrincipalInput[]>(initial?.principals??[])
  const [rules,setRules]=useState<Rule[]>(initial?.rules??[])
  const [kind,setKind]=useState<"user"|"app"|"all-users"|"all-apps"|"everyone">("user")
  const [who,setWho]=useState(""),[pattern,setPattern]=useState(""),[verbs,setVerbs]=useState<string[]>(["read"])
  function addPrincipal(){
    const p:BoardPrincipalInput=kind==="user"?{kind:"user",userId:who.trim()}:kind==="app"?{kind:"app",app:who.trim()}:{kind}
    if((kind==="user"||kind==="app")&&!who.trim())return
    if(principals.some(x=>samePrincipal(x,p)))return
    setPrincipals([...principals,p]);setWho("")
  }
  function addRule(){
    const p=pattern.trim();if(!p||rules.some(r=>r.pattern===p))return
    setRules([...rules,{pattern:p,verbs:[...verbs].sort((a,b)=>VERBS.indexOf(a as typeof VERBS[number])-VERBS.indexOf(b as typeof VERBS[number]))}]);setPattern("")
  }
  function toggleVerb(v:string){setVerbs(x=>x.includes(v)?x.filter(y=>y!==v):[...x,v])}
  function submit(e:FormEvent){e.preventDefault();if(!principals.length||!rules.length||busy)return;onSubmit({principals,can:rulesCan(rules)})}
  return <form className="grant-form board-grant-form" onSubmit={submit}>
    <fieldset className="grant-channels"><legend>Principals</legend>
      {principals.length?<ul className="grant-principal-list">{principals.map(p=><li key={principalKey(p)}><Badge variant="outline">{p.kind==="user"?p.userId:p.kind==="app"?p.app:p.kind}<button type="button" className="label-chip-remove" aria-label={"Remove principal "+principalKey(p)} disabled={busy} onClick={()=>setPrincipals(principals.filter(x=>!samePrincipal(x,p)))}>×</button></Badge></li>)}</ul>:<p className="muted text-xs">Add at least one admitted user, app or group.</p>}
      <div className="grant-inline-row">
        <label>Principal kind<select aria-label="Principal kind" value={kind} disabled={busy} onChange={e=>{setKind(e.target.value as typeof kind);setWho("")}}><option value="user">User</option><option value="app">App</option><option value="all-users">All users</option><option value="all-apps">All apps</option><option value="everyone">Everyone</option></select></label>
        {(kind==="user"||kind==="app")&&<label>{kind==="user"?"User ID":"App client ID"}<Input aria-label={kind==="user"?"User ID":"App client ID"} value={who} maxLength={kind==="user"?256:2048} autoComplete="off" disabled={busy} onChange={e=>setWho(e.target.value)}/></label>}
        <Button type="button" variant="outline" size="sm" disabled={busy||((kind==="user"||kind==="app")&&!who.trim())} onClick={addPrincipal}>Add principal</Button>
      </div>
    </fieldset>
    <fieldset className="grant-channels"><legend>Channel rules</legend>
      {rules.length?<ul className="grant-rule-list">{rules.map(r=><li key={r.pattern}><Badge variant="outline">{ruleText(r)}<button type="button" className="label-chip-remove" aria-label={"Remove rule "+r.pattern} disabled={busy} onClick={()=>setRules(rules.filter(x=>x.pattern!==r.pattern))}>×</button></Badge></li>)}</ul>:<p className="muted text-xs">Add at least one channel pattern and its actions.</p>}
      <div className="grant-inline-row">
        <label>Channel pattern<Input aria-label="Channel pattern" value={pattern} maxLength={2049} autoComplete="off" placeholder="* or general/ or general" disabled={busy} onChange={e=>setPattern(e.target.value)}/></label>
        <Button type="button" variant="outline" size="sm" disabled={busy||!pattern.trim()||rules.some(r=>r.pattern===pattern.trim())} onClick={addRule}>Add rule</Button>
      </div>
      <fieldset className="grant-verbs"><legend>Actions for next rule</legend>{VERBS.map(v=><label key={v} className="grant-checkbox"><input type="checkbox" checked={verbs.includes(v)} disabled={busy} onChange={()=>toggleVerb(v)}/><span>{v}</span></label>)}</fieldset>
    </fieldset>
    {children}
    <div className="button-row"><Button type="submit" disabled={busy||!principals.length||!rules.length}>{busy?"Saving…":submitLabel}</Button><Button type="button" variant="ghost" disabled={busy} onClick={onCancel}>Cancel</Button></div>
  </form>
}

function ExplainPanel({session,workspace,onSessionEnd}:{session:Extract<Session,{state:"signedIn"}>;workspace:Workspace;onSessionEnd:()=>void}){
  const [channel,setChannel]=useState(""),[kind,setKind]=useState<"me"|"user"|"app">("me"),[who,setWho]=useState("")
  const [result,setResult]=useState<BoardGrantExplanation|null>(null)
  const action=useAction(onSessionEnd)
  function submit(e:FormEvent){e.preventDefault();if(!channel.trim()||action.busy)return;setResult(null);const params=kind==="user"?{channel:channel.trim(),user:who.trim()}:kind==="app"?{channel:channel.trim(),app:who.trim()}:{channel:channel.trim()};action.run(s=>explainBoardGrant(session,workspace,params,s),setResult)}
  return <section className="grant-explain" aria-labelledby="grant-explain-heading">
    <h4 id="grant-explain-heading">Explain access</h4>
    <form className="grant-form" onSubmit={submit}>
      <div className="grant-inline-row">
        <label>Channel<Input aria-label="Channel to explain" value={channel} maxLength={2048} placeholder="general" disabled={action.busy} onChange={e=>setChannel(e.target.value)}/></label>
        <label>Principal<select aria-label="Explain principal kind" value={kind} disabled={action.busy} onChange={e=>{setKind(e.target.value as typeof kind);setWho("")}}><option value="me">Me</option><option value="user">User</option><option value="app">App</option></select></label>
        {kind!=="me"&&<label>{kind==="user"?"User ID":"App client ID"}<Input aria-label={kind==="user"?"Explain user ID":"Explain app client ID"} value={who} maxLength={kind==="user"?256:2048} disabled={action.busy} onChange={e=>setWho(e.target.value)}/></label>}
        <Button type="submit" variant="outline" size="sm" disabled={action.busy||!channel.trim()||(kind!=="me"&&!who.trim())}>{action.busy?"Explaining…":"Explain"}</Button>
      </div>
    </form>
    {!!action.error&&<ErrorNote error={action.error}/>}
    {result&&<div className="grant-result" role="status"><p><strong>{result.pattern??"No matching rule"}</strong>{result.level?" · "+result.level:""} · {result.can.length?result.can.join(", "):"no access"}{result.capped?" · capped by role":""}</p>{result.over.length>0&&<p className="muted text-xs">Overrides: {result.over.join(", ")}</p>}<p className="muted text-xs">{result.grants.length} matching {result.grants.length===1?"grant":"grants"}</p></div>}
  </section>
}
