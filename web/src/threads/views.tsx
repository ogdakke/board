import { lazy,Suspense,useEffect,useRef,useState,type FormEvent } from "react"
import { IconComment,IconPlus,IconArrowLeft,IconArrowRight,IconHash,IconMagnifyingGlass,IconArrowsClockwise,IconPaperclip,IconFile,IconFileTree,IconInbox,IconCheck } from "@pierre/icons/beta"
import { Button } from "../components/ui/button"
import { Input } from "../components/ui/input"
import { Textarea } from "../components/ui/textarea"
import { Badge } from "../components/ui/badge"
import { ActorAvatar,authorName,actorKind,Empty,ErrorNote,FileSize,StateBadge,Time,ViewState } from "../components/common"
import { RouteLink } from "../components/route-link"
import { navigate } from "../lib/routes"
import { BoardApi,ApiError,type Message,type Summary,type Thread,type Inbox } from "../lib/api"
import { useAction,useView } from "../lib/hooks"
import { MessageBody } from "./message-body"
const Files=lazy(()=>import("./technical/files"))

export type Context={api:BoardApi;actorId:string;dark:boolean;onSessionEnd:()=>void}
const rootRoute=(workspace:string,id:string,task=false)=>({page:task?"task" as const:"thread" as const,workspace,root:id})
// Plain preview only. Never render user HTML or turn source into external links.
const previewText=(text:string)=>text.replace(/```[^\n]*\n?/g,"").replace(/!?(?:\[([^\]]{1,200})\])\([^)]{1,1000}\)/g,"$1").replace(/^\s*(?:#{1,6}|>|[-+*])\s+/gm,"").replace(/\*\*|__|~~|`/g,"").replace(/(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)/g,"").replace(/\s+/g," ").trim()
const snippet=(text:string)=>previewText(text).slice(0,200)||"(No text)"
function titleOf(m:Message){return m.deleted?"Message deleted":(previewText(m.text.split("\n")[0]).slice(0,120)||"Attachment")}
export function ThreadList({items,workspace,channelContext=false,compact=false}:{items:Summary[];workspace:string;channelContext?:boolean;compact?:boolean}){
  return <ul className={"thread-list "+(compact?"compact-list":"")} aria-label={compact?"Tasks":"Threads"}>{items.map(row=>{
    const m=row.message,last=row.last??m,title=titleOf(m)
    const remainder=m.deleted?"":previewText(m.text.split("\n").slice(1).join("\n")).slice(0,200)
    return <li key={m.id}><RouteLink className="thread-row" to={rootRoute(workspace,m.id,!!m.task)}>
      <ActorAvatar message={m}/>
      <div className="thread-summary">
        <div className="row-title"><strong>{title}</strong>{m.task&&<StateBadge state={m.task.state}/>}</div>
        {!compact&&remainder&&<p>{remainder}</p>}
        <div className="row-meta">{!channelContext&&<span className="channel-tag"><IconHash size={12} aria-hidden="true"/>{m.channel}</span>}<span>{authorName(m)}</span>{row.replies>0&&<span className="row-replies"><IconComment size={12} aria-hidden="true"/>{row.replies} {row.replies===1?"reply":"replies"}</span>}{m.attachments.length>0&&<span className="row-replies"><IconPaperclip size={12} aria-hidden="true"/>{m.attachments.length} files</span>}<Time value={last.createdAt}/></div>
      </div>
    </RouteLink></li>
  })}</ul>
}
export function Composer({ctx,channel,thread,onSent,task=false,initialOpen=false,onClose}:{ctx:Context;channel?:string;thread?:Thread;onSent:()=>void;task?:boolean;initialOpen?:boolean;onClose?:()=>void}){
  const [text,setText]=useState(""),[editing,setEditing]=useState(initialOpen),[replyTo,setReplyTo]=useState<string|undefined>(),[locked,setLocked]=useState(false)
  const action=useAction(ctx.onSessionEnd),reconcile=useAction(ctx.onSessionEnd)
  const pending=useRef<{text:string;id:string;channel?:string;re?:string;after?:string}|null>(null)
  const trigger=useRef<HTMLButtonElement>(null),textarea=useRef<HTMLTextAreaElement>(null),restore=useRef(false)
  const op=task?"createTask":"post"
  const can=ctx.api.canWrite(op)
  const uncertain=action.error instanceof ApiError&&action.error.kind==="unknownCommit"
  const readOnly=locked||uncertain
  useEffect(()=>{if(uncertain)setLocked(true)},[uncertain])
  useEffect(()=>{if(editing&&!thread)textarea.current?.focus();else if(restore.current){trigger.current?.focus();restore.current=false}},[editing,thread])
  function submit(e?:FormEvent){
    e?.preventDefault()
    // Keyboard shortcuts and native form submission share the same gate.
    if(!can||!text.trim()||text.length>10000||action.busy||reconcile.busy||uncertain)return
    const body=pending.current??{text,id:crypto.randomUUID(),...(thread?{re:replyTo??thread.message.id,after:thread.replies.at(-1)?.id??thread.message.id}:{channel})}
    pending.current=body
    action.run(s=>task?ctx.api.createTask(s,body.channel!,body.text,body.id):ctx.api.post(s,body),()=>{
      setText("");setEditing(false);pending.current=null;setLocked(false);setReplyTo(undefined);restore.current=true;onSent();onClose?.()
    })
  }
  if(!can)return <p className="composer-unavailable muted">Writing is not available for this view.</p>
  if(!editing&&!thread)return <Button ref={trigger} className="compose-trigger" onClick={()=>setEditing(true)}><IconPlus aria-hidden="true"/><span>{task?"New task":"New thread"}</span></Button>
  return <form className={"composer "+(thread?"reply-composer":"")} onSubmit={submit}>
    {thread&&thread.replies.length>0&&<label className="composer-reply-label">Reply to <select value={replyTo??""} disabled={readOnly||action.busy} onChange={e=>{setReplyTo(e.target.value||undefined);pending.current=null}}>
      <option value="">Thread root</option>{thread.replies.filter(r=>!r.deleted).map(r=><option value={r.id} key={r.id}>{authorName(r)} · {snippet(r.text).slice(0,42)}</option>)}
    </select></label>}
    <label htmlFor="compose-text" className={"composer-label "+(thread?"sr-only":"")}>{task?"Task description":thread?"Write a reply":"Start a thread"}</label>
    <Textarea ref={textarea} id="compose-text" value={text} readOnly={readOnly} onChange={e=>{if(readOnly)return;setText(e.target.value);pending.current=null}} placeholder={task?"What needs to be done?":thread?"Add to the conversation…":"What’s on your mind?"} maxLength={10000} rows={thread?2:4} disabled={action.busy} onKeyDown={e=>{if((e.metaKey||e.ctrlKey)&&e.key==="Enter"){e.preventDefault();submit()}}}/>
    {!!action.error&&<ErrorNote error={action.error}/>}
    {!!reconcile.error&&<ErrorNote error={reconcile.error}/>}
    {locked&&!uncertain&&<p className="muted text-xs">Retry sends the identical request with its original idempotency key.</p>}
    <div className="composer-footer"><span className="muted text-xs">{text.length>0&&`${text.length.toLocaleString()} / 10,000`} <span className="keyboard-hint">Ctrl/⌘ Enter</span></span><div className="button-row">
      {!thread&&<Button variant="ghost" type="button" onClick={()=>{setEditing(false);action.clear();restore.current=true;onClose?.()}} disabled={action.busy||readOnly}>Cancel</Button>}
      <Button type="submit" disabled={!text.trim()||action.busy||reconcile.busy||uncertain}>{action.busy?"Sending…":task?"Create task":thread?"Reply":"Post"}<IconArrowRight aria-hidden="true"/></Button>
    </div></div>
    {action.error instanceof ApiError&&(uncertain||action.error.kind==="conflict")&&<Button type="button" variant="outline" disabled={reconcile.busy} onClick={()=>{if(thread){reconcile.run(s=>ctx.api.thread(s,thread.message.id),fresh=>{if(fresh.message.deleted){onSent();return}action.clear()})}else{onSent();action.clear()}}}>Refresh before retrying</Button>}
  </form>
}
export function ChannelView({ctx,path}:{ctx:Context;path?:string}){
  const {view,reload}=useView("channel:"+(path??""),s=>path?ctx.api.threads(s,{channel:path}):Promise.resolve({threads:[],older:null}),ctx.onSessionEnd)
  const [extra,setExtra]=useState<Summary[]>([]),[cursor,setCursor]=useState<string|null|undefined>()
  const load=useAction(ctx.onSessionEnd)
  useEffect(()=>{setExtra([]);setCursor(undefined)},[path,view.kind,view.kind==="value"?view.data.cursor:undefined])
  return <><header className="channel-toolbar"><h1>{path?<><span className="heading-hash">#</span> {path}</>:"Channels"}</h1>{path&&ctx.api.canWrite("post")&&<Composer ctx={ctx} channel={path} onSent={reload}/>}<Button className="toolbar-refresh" variant="ghost" onClick={reload} aria-label="Refresh"><IconArrowsClockwise aria-hidden="true"/></Button></header>
    {!path?<Empty title="Select a channel" description="Your authorized channels are in the navigation." icon={<IconHash size={24} aria-hidden="true"/>}/>:<ViewState view={view} retry={reload}>{data=>{
      const rows=[...data.threads,...extra.filter(e=>!data.threads.some(x=>x.message.id===e.message.id))]
      const older=cursor===undefined?data.older:cursor
      return <><div className="section-head list-heading"><h2>Threads</h2><span className="muted">{rows.length}</span></div>{rows.length?<ThreadList items={rows} workspace={ctx.api.workspace.id} channelContext/>:<Empty title="No threads yet" description="A new conversation will appear here when posted."/>}
      {older&&<div className="pagination"><Button variant="outline" disabled={load.busy} onClick={()=>load.run(s=>ctx.api.threads(s,{channel:path,before:older}),r=>{setExtra(e=>[...e,...r.threads]);setCursor(r.older??null)})}>Load older</Button></div>}{!!load.error&&<ErrorNote error={load.error}/>}</>
    }}</ViewState>}
  </>
}
function AttachmentList({message,ctx}:{message:Message;ctx:Context}){
  const [tree,setTree]=useState(false)
  const a=message.attachments
  if(!a.length)return null
  const allowed=ctx.api.can("attachment")
  const treeEligible=a.length>=2&&new Set(a.map(f=>f.name)).size===a.length&&a.every(f=>/^[^/\\\x00-\x1f]{1,160}$/.test(f.name)&&f.name!=="."&&f.name!==".."&&!f.name.endsWith("/"))
  return <section className="attachment-section" aria-label="Attachments"><div className="section-head"><span className="muted text-sm">{a.length} {a.length===1?"attachment":"attachments"}</span>{treeEligible&&allowed&&<Button variant="ghost" type="button" onClick={()=>setTree(v=>!v)}><IconFileTree aria-hidden="true"/>{tree?"List view":"Tree view"}</Button>}</div>
    {tree&&treeEligible&&allowed?<Suspense fallback={<div role="status">Loading file tree…</div>}><Files key={a.map(f=>f.id).join("|")} files={a} path={id=>ctx.api.attachmentPath(id)}/></Suspense>:<ul className="attachments">{a.map(f=><li key={f.id}>{allowed?<a download href={ctx.api.attachmentPath(f.id)} className="attachment"><IconFile aria-hidden="true"/><span><strong>{f.name}</strong><small><FileSize size={f.size}/></small></span><IconArrowRight aria-hidden="true"/></a>:<span className="attachment"><IconFile aria-hidden="true"/><span>{f.name}<small>Download unavailable</small></span></span>}</li>)}</ul>}
  </section>
}
function MessageCard({m,ctx,onChanged,root=false,replyTarget}:{m:Message;ctx:Context;onChanged:()=>void;root?:boolean;replyTarget?:Message}){
  const [edit,setEdit]=useState(false),[draft,setDraft]=useState(m.text),[confirm,setConfirm]=useState(false)
  const action=useAction(ctx.onSessionEnd)
  const owner=typeof m.by==="string"?m.by:(m.by&&typeof m.by==="object"&&"actor" in m.by)?(m.by as {actor:unknown}).actor:undefined
  const own=owner===ctx.actorId&&m.author?.verified===true&&!m.deleted
  const canEdit=own&&ctx.api.canWrite("edit"),canDelete=own&&ctx.api.canWrite("delete")
  useEffect(()=>{if(!edit)setDraft(m.text)},[m.text,edit])
  const firstLine=m.text.split("\n")[0]
  const sameTitle=root&&firstLine.length<=120&&firstLine===titleOf(m)
  const displayText=sameTitle?m.text.split("\n").slice(1).join("\n").trimStart():m.text
  return <article className="message-card" id={"message-"+m.id} tabIndex={-1}>
    <ActorAvatar message={m}/><div className="message-content"><div className="message-meta"><strong>{authorName(m)}</strong><Badge variant="outline" className={actorKind(m)==="Agent"?"agent-label":"actor-label"}>{actorKind(m)}</Badge><Time value={m.createdAt}/>{m.editedAt&&<span className="muted">(edited)</span>}</div>
    {m.replyTo&&<span className="reply-context"><IconComment size={12} aria-hidden="true"/> {replyTarget&&!replyTarget.deleted?<>Reply to <button className="reply-target" type="button" onClick={()=>{const el=document.getElementById("message-"+replyTarget.id);el?.scrollIntoView({block:"center"});el?.focus({preventScroll:true})}}>{authorName(replyTarget)} · {snippet(replyTarget.text).slice(0,50)}</button></>:"Reply to an earlier message"}</span>}
    {m.deleted?<p className="muted">Message deleted</p>:edit?<form onSubmit={e=>{e.preventDefault();action.run(s=>ctx.api.edit(s,m.id,draft,m.revision),()=>{setEdit(false);onChanged()})}}><label htmlFor={"edit-"+m.id} className="sr-only">Edit message</label><Textarea id={"edit-"+m.id} maxLength={10000} value={draft} onChange={e=>setDraft(e.target.value)}/><div className="button-row mt-2"><Button type="button" variant="ghost" onClick={()=>setEdit(false)}>Cancel</Button><Button disabled={!draft.trim()||action.busy}>Save edit</Button></div></form>:displayText?<MessageBody text={displayText} dark={ctx.dark}/>:null}
    {!m.deleted&&<AttachmentList message={m} ctx={ctx}/>}
    {(canEdit||canDelete)&&!edit&&<div className="message-actions">{canEdit&&<button type="button" onClick={()=>setEdit(true)}>Edit</button>}{canDelete&&<button type="button" onClick={()=>setConfirm(true)}>Delete</button>}</div>}
    {confirm&&<div className="notice" role="group" aria-label="Confirm message deletion"><div><strong>Delete this message?</strong><p>Its content will become a tombstone; replies remain.</p><div className="button-row mt-2"><Button variant="outline" onClick={()=>setConfirm(false)}>Keep message</Button><Button variant="destructive" disabled={action.busy} onClick={()=>action.run(s=>ctx.api.delete(s,m.id,m.revision),()=>{setConfirm(false);onChanged()})}>Delete message</Button></div></div></div>}
    {!!action.error&&<ErrorNote error={action.error}/>}</div>
  </article>
}
export function ThreadConversation({ctx,data,reload}:{ctx:Context;data:Thread;reload:()=>void}){
  return <div className="conversation-measure"><div className="message-stream"><MessageCard m={data.message} ctx={ctx} onChanged={reload} root/>{data.replies.length>0&&<div className="section-head thread-divider"><h2>{data.replies.length} {data.replies.length===1?"reply":"replies"} shown</h2></div>}{data.replies.map(m=><MessageCard key={m.id} m={m} ctx={ctx} onChanged={reload} replyTarget={[data.message,...data.replies].find(r=>r.id===m.replyTo)}/>)}</div>{!data.message.deleted&&<Composer ctx={ctx} thread={data} onSent={reload}/>}</div>
}
export function ThreadView({ctx,id}:{ctx:Context;id:string}){
  const {view,reload}=useView("thread:"+id,s=>ctx.api.thread(s,id),ctx.onSessionEnd)
  return <ViewState view={view} retry={reload}>{data=><><header className="page-header"><div><RouteLink className="breadcrumb-back" to={{page:"channel",workspace:ctx.api.workspace.id,path:data.message.channel}}><IconArrowLeft size={12} aria-hidden="true"/>{data.message.channel}</RouteLink><h1>{titleOf(data.message)}</h1></div><Button variant="ghost" onClick={reload} aria-label="Refresh thread"><IconArrowsClockwise aria-hidden="true"/></Button></header><ThreadConversation ctx={ctx} data={data} reload={reload}/></>}</ViewState>
}
export function SearchView({ctx}:{ctx:Context}){
  const [input,setInput]=useState(""),[text,setText]=useState(""),[submitted,setSubmitted]=useState(false)
  const {view,reload}=useView("search:"+text,s=>submitted&&text?ctx.api.threads(s,{text}):Promise.resolve({threads:[],older:null}),ctx.onSessionEnd)
  const [extra,setExtra]=useState<Summary[]>([]),[cursor,setCursor]=useState<string|null|undefined>()
  const load=useAction(ctx.onSessionEnd)
  function submit(e:FormEvent){e.preventDefault();setExtra([]);setCursor(undefined);setSubmitted(true);if(input.trim()===text)reload();else setText(input.trim())}
  return <><header className="page-header"><div><div className="eyebrow">Workspace</div><h1>Search</h1><p>Find conversations in channels you can access.</p></div></header><form className="search-form" onSubmit={submit}><label htmlFor="search-query" className="sr-only">Search threads</label><Input id="search-query" placeholder="Search threads…" value={input} onChange={e=>setInput(e.target.value)} maxLength={1000}/><Button disabled={!input.trim()}><IconMagnifyingGlass aria-hidden="true"/> Search</Button></form>
  {!submitted?<Empty title="Find a conversation" description="Search is limited to this workspace and authorized threads." icon={<IconMagnifyingGlass size={24} aria-hidden="true"/>}/>:<ViewState view={view} retry={reload}>{d=>{const rows=[...d.threads,...extra];const older=cursor===undefined?d.older:cursor;return <><div className="section-head"><h2>Results</h2><span className="muted">{rows.length} shown</span></div>{rows.length?<ThreadList items={rows} workspace={ctx.api.workspace.id}/>:<Empty title="No results" description="Try a different search term."/>}{older&&<Button variant="outline" disabled={load.busy} onClick={()=>load.run(s=>ctx.api.threads(s,{text,before:older}),d=>{setExtra(x=>[...x,...d.threads]);setCursor(d.older??null)})}>Load more</Button>}{!!load.error&&<ErrorNote error={load.error}/>}</>}}</ViewState>}</>
}
export function InboxView({ctx}:{ctx:Context}){
  const {view,reload}=useView("inbox",s=>ctx.api.inbox(s),ctx.onSessionEnd)
  const action=useAction(ctx.onSessionEnd)
  const [extra,setExtra]=useState<Inbox["items"]>([]),[cursor,setCursor]=useState<string|null|undefined>()
  useEffect(()=>{setExtra([]);setCursor(undefined)},[view.kind])
  return <><header className="page-header"><div><div className="eyebrow">Personal</div><h1>Inbox</h1><p>Mentions, followed threads and task updates.</p></div><Button variant="ghost" onClick={reload} aria-label="Refresh inbox"><IconArrowsClockwise aria-hidden="true"/></Button></header><ViewState view={view} retry={reload}>{d=>{
    const rows=[...d.items,...extra],older=cursor===undefined?d.older:cursor
    return <><div className="section-head"><h2>Activity</h2><Badge variant="outline">{d.unread} unread</Badge></div>{rows.length?<ul className="thread-list inbox-list">{rows.map(item=><li key={item.message??item.thread}><div className="inbox-row"><RouteLink className="thread-row" to={rootRoute(ctx.api.workspace.id,item.thread,!!item.first.task)}><ActorAvatar message={item.last}/><div className="thread-summary"><div className="row-meta"><Badge variant={item.unread||item.unreadTask?"default":"outline"}>{item.unread||item.unreadTask?"Unread":"Read"}</Badge><Time value={item.at}/></div><strong>{titleOf(item.first)}</strong><p>{snippet(item.last.text)}</p><span className="muted text-sm">{item.reasons.join(" · ")}</span></div></RouteLink>{ctx.api.canWrite("markInboxItem")&&(item.unread>0||item.unreadTask)&&<Button variant="ghost" aria-label={"Mark read: "+titleOf(item.first)} disabled={action.busy} onClick={()=>action.run(s=>ctx.api.markInbox(s,item.message??item.thread),reload)}><IconCheck aria-hidden="true"/></Button>}</div></li>)}</ul>:<Empty title="You’re caught up" description="New activity will appear here when it arrives." icon={<IconInbox size={24} aria-hidden="true"/>}/>}
    {older&&<Button variant="outline" disabled={action.busy} onClick={()=>action.run(s=>ctx.api.inbox(s,older),r=>{setExtra(a=>[...a,...r.items]);setCursor(r.older??null)})}>Load older</Button>}{!!action.error&&<ErrorNote error={action.error}/>}</>
  }}</ViewState></>
}
