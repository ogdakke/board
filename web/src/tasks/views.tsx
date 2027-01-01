import { useEffect,useState,useRef } from "react"
import { IconArrowsClockwise,IconArrowLeft,IconListCheck,IconCircleClock,IconArrowRight,IconPlus } from "@pierre/icons/beta"
import { Button } from "../components/ui/button"
import { Input } from "../components/ui/input"
import { Empty,ErrorNote,StateBadge,Time,ViewState } from "../components/common"
import { RouteLink } from "../components/route-link"
import { navigate } from "../lib/routes"
import { ApiError,type ClaimProof,type Summary,type TaskState } from "../lib/api"
import { useAction,useReconcile,useView } from "../lib/hooks"
import { touches,useLiveListener } from "../lib/live"
import { Composer,PendingPosts,ThreadConversation,ThreadList,MessageTitle,type Context } from "../threads/views"
import { LabelFilterBar } from "../components/labels"
const filters=["open","ready","waiting","claimed","blocked","completed","failed","canceled","all"] as const
export function TasksView({ctx,state="open",channels}:{ctx:Context;state?:string;channels:string[]}){
  const filter=filters.includes(state as typeof filters[number])?state:"open"
  const [labels,setLabels]=useState<string[]>([]),[channelFilter,setChannelFilter]=useState("")
  const [owner,setOwner]=useState(""),[assigned,setAssigned]=useState("")
  const [ownerDraft,setOwnerDraft]=useState(""),[assignedDraft,setAssignedDraft]=useState("")
  const labelKey=labels.join("|"),filterKey=[filter,labelKey,channelFilter,owner,assigned].join("|")
  const query={state:filter,labels,channel:channelFilter||undefined,owner:owner||undefined,for:assigned||undefined}
  const {view,epoch,reload,refresh,accept}=useView("tasks:"+filterKey,s=>ctx.api.tasks(s,query),ctx.onSessionEnd)
  const [extra,setExtra]=useState<Summary[]>([]),[cursor,setCursor]=useState<string|undefined>()
  const [channel,setChannel]=useState(""),[creating,setCreating]=useState(false)
  const load=useAction(ctx.onSessionEnd)
  useLiveListener(b=>{if(b.tasks||b.reset)refresh()})
  useEffect(()=>{setExtra([]);setCursor(undefined)},[filterKey,epoch])
  function applyText(){setOwner(ownerDraft.trim());setAssigned(assignedDraft.trim())}
  return <><header className="tasks-toolbar"><h1>Tasks</h1><label className="task-state-select"><span className="sr-only">Task state</span><select aria-label="Task state" value={filter} onChange={e=>navigate({page:"tasks",workspace:ctx.api.workspace.id,state:e.target.value})}>{filters.map(f=><option key={f} value={f}>{f[0].toUpperCase()+f.slice(1)}</option>)}</select></label>{ctx.api.canWrite("createTask")&&channels.length>0&&<Button className="compose-trigger" onClick={()=>setCreating(true)} disabled={creating} aria-expanded={creating}><IconPlus aria-hidden="true"/><span>New task</span></Button>}<Button className="toolbar-refresh" variant="ghost" onClick={reload} aria-label="Refresh tasks"><IconArrowsClockwise aria-hidden="true"/></Button></header>
  <div className="task-filter-row" role="group" aria-label="Task filters">
    <label>Channel filter<select aria-label="Filter tasks by channel" value={channelFilter} onChange={e=>setChannelFilter(e.target.value)}><option value="">All channels</option>{channels.map(c=><option key={c} value={c}>{c}</option>)}</select></label>
    <label>Owner filter<Input aria-label="Filter tasks by owner" value={ownerDraft} maxLength={256} placeholder="owner ID" onChange={e=>setOwnerDraft(e.target.value)} onKeyDown={e=>{if(e.key==="Enter"){e.preventDefault();applyText()}}}/></label>
    <label>Assignee filter<Input aria-label="Filter tasks by assignee" value={assignedDraft} maxLength={256} placeholder="for ID" onChange={e=>setAssignedDraft(e.target.value)} onKeyDown={e=>{if(e.key==="Enter"){e.preventDefault();applyText()}}}/></label>
    <Button type="button" variant="outline" size="sm" onClick={applyText} disabled={ownerDraft.trim()===owner&&assignedDraft.trim()===assigned}>Apply filters</Button>
  </div>
  <LabelFilterBar labels={labels} onChange={setLabels} id="tasks-label-filter"/>
  {creating&&<div className="task-new"><label htmlFor="task-channel">Channel</label><select id="task-channel" disabled={!!channel} value={channel} onChange={e=>setChannel(e.target.value)}><option value="">Select a channel</option>{channels.map(c=><option key={c}>{c}</option>)}</select>{!channel&&<Button variant="ghost" onClick={()=>setCreating(false)}>Cancel</Button>}{channel&&<Composer key={channel} ctx={ctx} task initialOpen channel={channel} onSent={refresh} onClose={()=>{setCreating(false);setChannel("")}}/>}</div>}
  <PendingPosts ctx={ctx} mode="tasks" onSent={refresh} present={new Set(view.kind==="value"?[...view.data.tasks,...extra].map(row=>row.message.id):[])}/>
  <ViewState view={view} retry={reload}>{d=>{const rows=[...d.tasks,...extra.filter(e=>!d.tasks.some(x=>x.message.id===e.message.id))];const next=cursor??(d.tasks.length>=30?d.cursor:undefined);return <><div className="section-head list-heading"><h2>Work queue</h2><span className="muted">{rows.length}</span></div>{rows.length?<ThreadList items={rows} workspace={ctx.api.workspace.id} compact/>:<Empty title={filter==="open"&&!labels.length&&!channelFilter&&!owner&&!assigned?"No open tasks":"No tasks match these filters"} description="Tasks will appear when created or when their state changes." icon={<IconListCheck size={24} aria-hidden="true"/>}/>}
  {next&&d.tasks.length>0&&<Button variant="outline" disabled={load.busy} onClick={()=>load.run(s=>ctx.api.tasks(s,{...query,after:next}),r=>{setExtra(e=>[...e.filter(x=>!r.tasks.some(y=>y.message.id===x.message.id)),...r.tasks]);setCursor(r.tasks.length>=30?r.cursor:"")})}>Load more</Button>}{!!load.error&&<ErrorNote error={load.error}/>}</>}}</ViewState></>
}
function parseTaskNeeds(value:string){return [...new Set(value.split(/[\s,]+/).map(v=>v.trim()).filter(Boolean))]}
export function TaskView({ctx,id}:{ctx:Context;id:string}){
  const {view,reload,refresh:quiet,accept}=useView("task:"+id,s=>ctx.api.thread(s,id),ctx.onSessionEnd)
  const taskChannel=view.kind==="value"?view.data.message.channel:undefined
  useLiveListener(b=>{if(touches(b,taskChannel))quiet()})
  // Claims are secret and scoped to the live mounted detail. A refresh/navigation
  // intentionally loses proof rather than attempting to retrieve it from a read.
  const [proof,setProof]=useState<ClaimProof|null>(null),[result,setResult]=useState(""),[now,setNow]=useState(Date.now)
  const [failReason,setFailReason]=useState(""),[cancelReason,setCancelReason]=useState(""),[blockReason,setBlockReason]=useState(""),[assignee,setAssignee]=useState(""),[needsText,setNeedsText]=useState("")
  const action=useAction(ctx.onSessionEnd)
  useReconcile(action.error,quiet)
  function refresh(){quiet()}
  useEffect(()=>{const t=setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(t)},[])
  const task=view.kind==="value"?view.data.message.task:undefined
  const taskFor=task?.for??"",needsKey=task?.needs.join(" ")??""
  useEffect(()=>{setAssignee(taskFor)},[taskFor])
  useEffect(()=>{setNeedsText(needsKey)},[needsKey])
  useEffect(()=>{
    if(!proof||view.kind==="loading")return
    if(!task||task.state!=="claimed"||task.epoch!==proof.epoch||task.claim?.actor!==ctx.actorId||Date.parse(proof.until)<=now||Date.parse(task.claim?.until??"")<=now)setProof(null)
  },[task?.state,task?.epoch,task?.claim?.actor,task?.claim?.until,proof,now,ctx.actorId,view.kind])
  useEffect(()=>{if(action.error instanceof ApiError&&["conflict","denied","signedOut","unknownCommit"].includes(action.error.kind))setProof(null)},[action.error])
  return <ViewState view={view} retry={refresh}>{data=>{
    const t=data.message.task
    if(!t)return <Empty title="Task unavailable" description="This thread is no longer an available task."/>
    const owned=!!proof&&t.state==="claimed"&&t.epoch===proof.epoch&&t.claim?.actor===ctx.actorId&&Date.parse(proof.until)>now&&Date.parse(t.claim.until)>now
    const expired=t.state==="claimed"&&!!t.claim&&Date.parse(t.claim.until)<=now
    const parsedNeeds=parseTaskNeeds(needsText)
    const needsUnchanged=parsedNeeds.length===t.needs.length&&parsedNeeds.every((v,i)=>v===t.needs[i])
    const canAssign=ctx.api.canWrite("assignTask")&&["waiting","ready","claimed","blocked"].includes(t.state)
    const canNeeds=ctx.api.canWrite("setTaskNeeds")&&["waiting","ready","blocked"].includes(t.state)
    const canBlock=ctx.api.canWrite("blockTask")&&(t.state==="ready"||t.state==="waiting")
    const canCancel=ctx.api.canWrite("cancelTask")&&t.state!=="completed"&&t.state!=="canceled"
    const canReopen=ctx.api.canWrite("reopenTask")&&t.state==="failed"
    const canUnblock=ctx.api.canWrite("unblockTask")&&t.state==="blocked"
    const managing=canAssign||canNeeds||canBlock||canCancel||canReopen||canUnblock
    function manage(run:(signal:AbortSignal)=>Promise<unknown>,done?:()=>void){if(action.busy)return;action.run(run,()=>{done?.();reload()})}
    function perform(op:"renewTask"|"completeTask"|"releaseTask"){
      if(!owned||!proof||action.busy)return
      const current=proof
      if(op==="renewTask")action.run(s=>ctx.api.renew(s,id,current,ctx.actorId),p=>{setProof(p);reload()})
      else action.run(s=>ctx.api.taskAction(s,id,op,current,op==="completeTask"?result.trim():undefined),()=>{setProof(null);reload()})
    }
    return <><header className="page-header"><div><RouteLink className="breadcrumb-back" to={{page:"tasks",workspace:ctx.api.workspace.id,state:"open"}}><IconArrowLeft size={12} aria-hidden="true"/> Tasks</RouteLink><h1><MessageTitle message={data.message} ctx={ctx}/></h1><p>#{data.message.channel}</p></div><Button variant="ghost" aria-label="Refresh task" onClick={refresh}><IconArrowsClockwise aria-hidden="true"/></Button></header>
    <div className="task-detail-layout"><section className="task-panel" aria-label="Task status"><div className="task-panel-top"><h2>Status</h2><StateBadge state={t.state}/></div>
      <dl className="task-facts"><div><dt>Assignee</dt><dd>{t.for||"Unassigned"}</dd></div><div><dt>Dependencies</dt><dd>{t.needs.length?t.needs.join(", "):"None"}</dd></div>{t.claim&&<><div><dt>Claim holder</dt><dd>{t.claim.actor===ctx.actorId?"You":t.claim.actor}</dd></div><div><dt>Lease until</dt><dd><Time value={t.claim.until} exact/></dd></div></>}</dl>
      {t.reason&&<p className="task-reason">{t.reason}</p>}{t.result&&<p className="task-reason">{t.result}</p>}
      {expired&&<div className="notice"><IconCircleClock aria-hidden="true"/> Lease may have expired. Refresh for the authoritative state.</div>}
      {t.state==="claimed"&&t.claim?.actor===ctx.actorId&&!owned&&!expired&&<p className="muted">Claimed by this actor; proof unavailable in this tab.</p>}
      {t.state==="ready"&&ctx.api.canWrite("claimTask")&&<Button className="claim-button" disabled={action.busy} onClick={()=>{if(action.busy)return;action.run(s=>ctx.api.claim(s,id),p=>{setProof(p);reload()})}}>Claim task<IconArrowRight aria-hidden="true"/></Button>}
      {owned&&<><label htmlFor="task-result" className="muted text-sm">Completion note (optional)</label><Input id="task-result" maxLength={1000} value={result} onChange={e=>setResult(e.target.value)}/><div className="task-actions">{ctx.api.canWrite("completeTask")&&<Button disabled={action.busy} onClick={()=>perform("completeTask")}>Complete task</Button>}{ctx.api.canWrite("renewTask")&&<Button variant="outline" disabled={action.busy} onClick={()=>perform("renewTask")}>Renew lease</Button>}{ctx.api.canWrite("releaseTask")&&<Button variant="outline" disabled={action.busy} onClick={()=>perform("releaseTask")}>Release claim</Button>}</div>
        {ctx.api.canWrite("failTask")&&<><label htmlFor="task-fail-reason" className="muted text-sm">Failure reason</label><Input id="task-fail-reason" maxLength={1000} value={failReason} onChange={e=>setFailReason(e.target.value)}/><div className="task-actions"><Button variant="outline" disabled={action.busy||!failReason.trim()} onClick={()=>{if(!owned||!proof||action.busy||!failReason.trim())return;const current=proof;action.run(s=>ctx.api.failTask(s,id,current,failReason.trim()),()=>{setProof(null);setFailReason("");reload()})}}>Fail task</Button></div></>}
      </>}
      {managing&&<div className="task-manage" role="group" aria-label="Task management">
        {canAssign&&<form className="task-manage-form" onSubmit={e=>{e.preventDefault();const next=assignee.trim();if(!next||action.busy)return;manage(s=>ctx.api.assignTask(s,id,next))}}><label htmlFor="task-assignee">Assignee actor ID</label><Input id="task-assignee" maxLength={256} value={assignee} onChange={e=>setAssignee(e.target.value)} placeholder="Actor ID"/><div className="task-actions"><Button type="submit" variant="outline" disabled={action.busy||!assignee.trim()||assignee.trim()===t.for}>Assign task</Button>{t.for&&<Button type="button" variant="outline" disabled={action.busy} onClick={()=>manage(s=>ctx.api.assignTask(s,id,null))}>Unassign</Button>}</div></form>}
        {canNeeds&&<form className="task-manage-form" onSubmit={e=>{e.preventDefault();if(action.busy||needsUnchanged)return;manage(s=>ctx.api.setTaskNeeds(s,id,parseTaskNeeds(needsText)))}}><label htmlFor="task-needs">Dependencies</label><Input id="task-needs" maxLength={2048} value={needsText} onChange={e=>setNeedsText(e.target.value)} placeholder="Task IDs separated by spaces"/><div className="task-actions"><Button type="submit" variant="outline" disabled={action.busy||needsUnchanged}>Save dependencies</Button></div></form>}
        {canBlock&&<form className="task-manage-form" onSubmit={e=>{e.preventDefault();const reason=blockReason.trim();if(!reason||action.busy)return;manage(s=>ctx.api.blockTask(s,id,reason),()=>setBlockReason(""))}}><label htmlFor="task-block-reason">Block reason</label><Input id="task-block-reason" maxLength={1000} value={blockReason} onChange={e=>setBlockReason(e.target.value)}/><div className="task-actions"><Button type="submit" variant="outline" disabled={action.busy||!blockReason.trim()}>Block task</Button></div></form>}
        {(canReopen||canUnblock)&&<div className="task-actions">{canUnblock&&<Button variant="outline" disabled={action.busy} onClick={()=>manage(s=>ctx.api.unblockTask(s,id))}>Unblock task</Button>}{canReopen&&<Button variant="outline" disabled={action.busy} onClick={()=>manage(s=>ctx.api.reopenTask(s,id))}>Reopen task</Button>}</div>}
        {canCancel&&<form className="task-manage-form" onSubmit={e=>{e.preventDefault();const reason=cancelReason.trim();if(!reason||action.busy)return;manage(s=>ctx.api.cancelTask(s,id,reason),()=>{setCancelReason("");setProof(null)})}}><label htmlFor="task-cancel-reason">Cancel reason</label><Input id="task-cancel-reason" maxLength={1000} value={cancelReason} onChange={e=>setCancelReason(e.target.value)}/><div className="task-actions"><Button type="submit" variant="outline" disabled={action.busy||!cancelReason.trim()}>Cancel task</Button></div></form>}
      </div>}
      {!!action.error&&<ErrorNote error={action.error}/>}
    </section><div className="task-conversation"><ThreadConversation ctx={ctx} data={data} reload={quiet}/></div></div></>
  }}</ViewState>
}
