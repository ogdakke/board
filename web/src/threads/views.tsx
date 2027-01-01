import { lazy,Suspense,useEffect,useRef,useState,type FormEvent,type ComponentType,type RefObject,type ReactNode } from "react"
import { IconComment,IconPlus,IconArrowLeft,IconArrowRight,IconHash,IconMagnifyingGlass,IconArrowsClockwise,IconPaperclip,IconFile,IconFileTree,IconInbox,IconCheck,IconBell,IconBellFill,IconCircleClock,IconEnvelope,IconTrash,IconX,IconCircleBang } from "@pierre/icons/beta"
import { IconEllipsis } from "@pierre/icons"
import { Dialog } from "@base-ui/react/dialog"
import { Menu } from "@base-ui/react/menu"
import { Button } from "../components/ui/button"
import { Input } from "../components/ui/input"
import { Textarea } from "../components/ui/textarea"
import { Badge } from "../components/ui/badge"
import { ActorAvatar,authorName,actorKind,Empty,ErrorNote,FileSize,isSubagent,StateBadge,subagentName,SubagentWhen,Time,ViewState } from "../components/common"
import { RouteLink } from "../components/route-link"
import { ImagePreview } from "../components/image-preview"
import { distinctNames,drawable,incomingFiles } from "../lib/files"
import { onDraftChange,readDraft,writeDraft } from "../lib/drafts"
import { navigate,parseRoute,useRoute } from "../lib/routes"
import { BoardApi,ApiError,explain,type Message,type Summary,type Thread,type Inbox,type InboxState,type FollowTarget,type Channels } from "../lib/api"
import { useAction,useReconcile,useView,type View } from "../lib/hooks"
import { LabelEditor,LabelFilterBar } from "../components/labels"
import { typingText,useTyping } from "./typing"
import { touches,useLiveListener } from "../lib/live"
import { MessageBody } from "./message-body"
import {useMentionLabels,renderMentionText} from "./mention-labels"
import {loadMarkdown,warmTechnical} from "./technical/loaders"
import type {EditorProps} from "../editor/composer-editor"
let editorPromise:Promise<typeof import("../editor/composer-editor")>|undefined,LoadedEditor:ComponentType<EditorProps>|undefined
const editorLoad=()=>editorPromise??=import("../editor/composer-editor").then(m=>{LoadedEditor=m.default;return m})
function ComposerEditor(props:EditorProps){const [Editor,setEditor]=useState<ComponentType<EditorProps>|undefined>(()=>LoadedEditor);useEffect(()=>{let active=true;editorLoad().then(m=>{if(active)setEditor(()=>m.default)}).catch(()=>{});return()=>{active=false}},[]);return Editor?<Editor {...props}/>:<div className="editor-loading" role="status">Loading editor…</div>}

const MAX_FILES=10
const Files=lazy(()=>import("./technical/files"))

export type Context={api:BoardApi;actorId:string;dark:boolean;onSessionEnd:()=>void}
const rootRoute=(workspace:string,id:string,task=false)=>({page:task?"task" as const:"thread" as const,workspace,root:id})
// Plain preview only. Never render user HTML or turn source into external links.
const previewText=(text:string)=>text.replace(/```([^\n]*)\n[\s\S]*?```/g,(_match,lang)=>lang.trim()==="diff"||lang.trim()==="patch"?"[Diff]":`[Code${lang.trim()?" · "+lang.trim().slice(0,20):""}]`).replace(/!?(?:\[([^\]]{1,200})\])\([^)]{1,1000}\)/g,"$1").replace(/^\s*(?:#{1,6}|>|[-+*])\s+/gm,"").replace(/\*\*|__|~~|`/g,"").replace(/(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)/g,"").replace(/\s+/g," ").trim()
const snippet=(text:string)=>previewText(text).slice(0,200)||"(No text)"
export function titleOf(m:Message){return m.deleted?"Message deleted":(previewText(m.text.split("\n")[0]).slice(0,120)||"Attachment")}
const actorOf=(m:Message)=>typeof m.by==="string"?m.by:(m.by&&typeof m.by==="object"&&"actor" in m.by)?(m.by as {actor:string}).actor:undefined
const lastOwn=(messages:Message[],actor:string)=>[...messages].reverse().find(m=>actorOf(m)===actor&&!m.deleted&&m.author?.verified===true)
export function MessageTitle({message,ctx}:{message:Message;ctx:Context}){const title=titleOf(message),labels=useMentionLabels(title,ctx.api,message.channel);return <>{renderMentionText(title,labels)}</>}
/** Toggles the reader's own follow. Repeating either request is harmless, so any failure just reads the state again. */
function FollowButton({ctx,what,label}:{ctx:Context;what:FollowTarget;label:string}){
  const can=ctx.api.can("follows")&&ctx.api.canWrite("follow")&&ctx.api.canWrite("unfollow")
  const {view,accept,reload}=useView("follow:"+JSON.stringify(what),s=>can?ctx.api.following(s,what):Promise.resolve(false),ctx.onSessionEnd)
  const action=useAction(ctx.onSessionEnd)
  if(!can)return null
  if(view.kind==="error"||action.error)return <Button className="toolbar-follow" variant="ghost" title="Could not change or read this follow" aria-label={"Check whether you follow "+label} onClick={()=>{action.clear();reload()}}><IconArrowsClockwise aria-hidden="true"/></Button>
  const on=view.kind==="value"&&view.data
  return <Button className="toolbar-follow" variant="ghost" aria-pressed={on} aria-label={"Follow "+label} title={on?"Following. News reaches your inbox.":"Follow to get news in your inbox"} disabled={view.kind!=="value"||action.busy} onClick={()=>action.run(s=>ctx.api.follow(s,what,!on),()=>accept(!on))}>{on?<IconBellFill aria-hidden="true"/>:<IconBell aria-hidden="true"/>}</Button>
}
export function ThreadList({items,workspace,channelContext=false,compact=false}:{items:Summary[];workspace:string;channelContext?:boolean;compact?:boolean}){
  return <ul className={"thread-list "+(compact?"compact-list":"")} aria-label={compact?"Tasks":"Threads"}>{items.map(row=>{
    const m=row.message,last=row.last??m,title=titleOf(m)
    const remainder=m.deleted?"":previewText(m.text.split("\n").slice(1).join("\n")).slice(0,200)
    return <li key={m.id}><RouteLink className="thread-row" to={rootRoute(workspace,m.id,!!m.task)} onFocus={()=>{void loadMarkdown().catch(()=>{});warmTechnical(m.text)}} onPointerEnter={()=>{void loadMarkdown().catch(()=>{});warmTechnical(m.text)}}>
      <ActorAvatar message={m}/>
      <div className="thread-summary">
        <div className="row-title"><strong>{title}</strong>{m.task&&<StateBadge state={m.task.state}/>}</div>
        {!compact&&remainder&&<p>{remainder}</p>}
        <div className="row-meta">{!channelContext&&<span className="channel-tag"><IconHash size={12} aria-hidden="true"/>{m.channel}</span>}<span>{isSubagent(m)&&<><span className="subagent-mark" aria-hidden="true"/><span className="sr-only">Subagent </span></>}{authorName(m)}</span>{row.replies>0&&<span className="row-replies"><IconComment size={12} aria-hidden="true"/>{row.replies} {row.replies===1?"reply":"replies"}</span>}{m.attachments.length>0&&<span className="row-replies"><IconPaperclip size={12} aria-hidden="true"/>{m.attachments.length} files</span>}<Time value={last.createdAt}/></div>
      </div>
    </RouteLink></li>
  })}</ul>
}
const RETRY_MS=[1000,3000]
type Draft={text:string;id:string;channel?:string;re?:string;attachments?:string[];labels?:Record<string,string>}
class EarlierArrived extends Error{}
const pause=(ms:number,s:AbortSignal)=>new Promise<void>((done,stop)=>{const t=setTimeout(done,ms);s.addEventListener("abort",()=>{clearTimeout(t);stop(s.reason)},{once:true})})
/** The draft always stays, stays editable, and can be sent again. */
function sendProblem(error:unknown,task:boolean):string{
  if(error instanceof EarlierArrived)return "Your earlier version was already posted. Send again to post this one too."
  if(error instanceof ApiError&&(error.kind==="unknownCommit"||error.kind==="unavailable"))return "Couldn’t reach Plasma. Your "+(task?"task":"message")+" is still here. Sending it again won’t post it twice."
  if(error instanceof ApiError&&error.kind==="conflict")return "Plasma didn’t accept that. Your "+(task?"task":"message")+" is still here. Try sending it again."
  if(error instanceof ApiError&&error.kind==="missing")return "This conversation is no longer available. Your "+(task?"task":"message")+" is still here."
  return explain(error)
}
export function Composer({ctx,channel,thread,onSent,task=false,initialOpen=false,onClose,scope,onEditLast,replyTo,onReplyTargetChange,onReplyTargetLock}:{ctx:Context;channel?:string;thread?:Thread;onSent:()=>void;task?:boolean;initialOpen?:boolean;onClose?:()=>void;scope?:string;onEditLast?:()=>void;replyTo?:string;onReplyTargetChange?:(id?:string)=>void;onReplyTargetLock?:(locked:boolean)=>void}){
  const place=scope??(task?`task:${channel??""}`:thread?`thread:${thread.message.id}`:`channel:${channel??""}`)
  const draftOwner={actorId:ctx.actorId,workspaceId:ctx.api.workspace.id}
  const ownerKey=draftOwner.actorId+":"+draftOwner.workspaceId
  const [text,setText]=useState(()=>readDraft(draftOwner,place)),[editing,setEditing]=useState(()=>initialOpen||!!readDraft(draftOwner,place))
  const latestText=useRef(text)
  const liveTarget=useRef({place,ownerKey})
  liveTarget.current={place,ownerKey}
  const mounted=useRef(true)
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false}},[])
  // A sent message finishes even if the view changes; success clears the sent place's draft.
  const action=useAction(ctx.onSessionEnd,true)
  const pending=useRef<Draft|null>(null)
  // Sent, but the answer was lost, so it may be there already.
  const unsure=useRef<Draft|null>(null)
  const [files,setFiles]=useState<File[]>([]),[fileNote,setFileNote]=useState(""),picker=useRef<HTMLInputElement>(null)
  const [labels,setLabels]=useState<Record<string,string>>({}),[labelsOpen,setLabelsOpen]=useState(false)
  const canAttach=!task&&ctx.api.canWrite("uploadAttachment")
  const full=files.length>=MAX_FILES,filled=!!text.trim()||files.length>0
  const trigger=useRef<HTMLButtonElement>(null),restore=useRef(false)
  useEffect(()=>{const draft=readDraft(draftOwner,place);latestText.current=draft;setText(draft);pending.current=null;unsure.current=null;setFiles([]);setFileNote("");setLabels({});setLabelsOpen(false);onReplyTargetChange?.(undefined);if(!thread&&draft)setEditing(true)},[place,ownerKey])
  useEffect(()=>onDraftChange((owner,changedPlace,changedText)=>{
    if(owner.actorId!==draftOwner.actorId||owner.workspaceId!==draftOwner.workspaceId||changedPlace!==place)return
    latestText.current=changedText
    setText(changedText)
    if(!thread&&changedText)setEditing(true)
  }),[place,ownerKey,thread,draftOwner.actorId,draftOwner.workspaceId])
  const op=task?"createTask":"post"
  const can=ctx.api.canWrite(op)
  useEffect(()=>{onReplyTargetLock?.(action.busy)},[action.busy,onReplyTargetLock])
  useEffect(()=>{if(!action.busy)pending.current=null},[replyTo])
  const hasDraft=!!text.trim()
  useEffect(()=>{
    if(!thread||!hasDraft||action.busy||!ctx.api.canWrite("typing"))return
    const c=new AbortController()
    const ping=()=>{if(!c.signal.aborted)void ctx.api.typingStart(c.signal,thread.message.id,undefined,30).catch(()=>{})}
    ping();const timer=window.setInterval(ping,20000)
    return()=>{c.abort();window.clearInterval(timer)}
  },[thread?.message.id,hasDraft,action.busy,ctx.api])
  useEffect(()=>{if(!editing&&restore.current){trigger.current?.focus();restore.current=false}},[editing,thread])
  function addFiles(chosen:File[]){
    if(action.busy||!chosen.length)return
    if(!canAttach){setFileNote(task?"Files can’t be attached to a new task.":"You can’t attach files here.");return}
    setFileNote(files.length+chosen.length>MAX_FILES?`A message can have at most ${MAX_FILES} files.`:"")
    setFiles(a=>[...a,...distinctNames(a,chosen)].slice(0,MAX_FILES));pending.current=null
  }
  function finish(sent:Draft,sentPlace:string,sentOwner:{actorId:string;workspaceId:string}){
    // Read the sent place's stored draft, not stale component text; this also
    // preserves text typed after send when the composer moved or unmounted.
    const stored=readDraft(sentOwner,sentPlace)
    const remainder=stored.startsWith(sent.text)?stored.slice(sent.text.length).replace(/^\s+/,""):stored
    const sameTarget=mounted.current&&liveTarget.current.place===sentPlace&&liveTarget.current.ownerKey===`${sentOwner.actorId}:${sentOwner.workspaceId}`
    pending.current=null;unsure.current=null;action.clear();onSent()
    if(!sameTarget){
      writeDraft(sentOwner,sentPlace,remainder,true)
      return
    }
    setFiles([]);setFileNote("");setLabels({});setLabelsOpen(false);onReplyTargetChange?.(undefined)
    if(remainder.trim()!==""){
      setText(remainder);latestText.current=remainder;writeDraft(sentOwner,sentPlace,remainder)
      return
    }
    setText("");latestText.current="";writeDraft(sentOwner,sentPlace,"");setEditing(false);restore.current=true;onClose?.()
  }
  function changeText(value:string){latestText.current=value;setText(value);writeDraft(draftOwner,place,value);pending.current=null}
  // The same ID every time: a message that did arrive is answered with, not posted twice.
  async function deliver(s:AbortSignal,body:Draft){
    for(let attempt=0;;attempt++){
      try{return await (task?ctx.api.createTask(s,body.channel!,body.text,body.id):ctx.api.post(s,body))}
      catch(e){
        if(s.aborted||!(e instanceof ApiError)||e.kind!=="unknownCommit")throw e
        unsure.current=body
        if(attempt>=RETRY_MS.length)throw e
        await pause(RETRY_MS[attempt],s)
      }
    }
  }
  function submit(e?:FormEvent){
    e?.preventDefault()
    // Keyboard shortcuts and native form submission share the same gate.
    if(!can||!filled||text.length>10000||action.busy)return
    // What others post meanwhile never holds a reply back, so no "after" is sent.
    const body=pending.current??{text,id:crypto.randomUUID(),...(thread?{re:replyTo??thread.message.id}:{channel}),...(!task&&Object.keys(labels).length?{labels}: {})}
    const sentPlace=place,sentOwner={...draftOwner}
    pending.current=body
    action.run(async s=>{
      // Changed since a send whose answer was lost: if that one arrived, say so instead of posting both.
      const earlier=unsure.current
      if(earlier&&earlier.id!==body.id&&ctx.api.can("posted")){
        const arrived=await ctx.api.posted(s,earlier.id)
        unsure.current=null
        if(arrived&&!arrived.deleted){onSent();throw new EarlierArrived()}
      }
      // Sent once per draft; a retry of an uncertain post links the same uploads.
      if(files.length&&!body.attachments){const ids:string[]=[];for(const f of files)ids.push((await ctx.api.upload(s,channel??thread!.message.channel,f)).id);body.attachments=ids}
      try{return await deliver(s,body)}
      catch(e){if(e instanceof ApiError&&(e.code==="attachment_not_found"||e.kind==="conflict"))pending.current=null;throw e}
    },()=>finish(body,sentPlace,sentOwner))
  }
  if(!can)return <p className="composer-unavailable muted">Writing is not available for this view.</p>
  if(!editing&&!thread)return <Button ref={trigger} className="compose-trigger" onPointerEnter={()=>{void editorLoad().catch(()=>{})}} onPointerDown={()=>{void editorLoad().catch(()=>{})}} onFocus={()=>{void editorLoad().catch(()=>{})}} onClick={()=>setEditing(true)}><IconPlus aria-hidden="true"/><span>{task?"New task":"New thread"}</span></Button>
  return <form className={"composer "+(thread?"reply-composer":"")} onSubmit={submit} onPaste={e=>addFiles(incomingFiles(e.clipboardData))} onDragOver={e=>{if(e.dataTransfer.types.includes("Files"))e.preventDefault()}} onDrop={e=>{const dropped=[...e.dataTransfer.files];if(dropped.length){e.preventDefault();addFiles(dropped)}}}>
    {thread&&replyTo&&<div className="reply-target-chip"><IconComment size={12} aria-hidden="true"/><span>Replying to {authorName(thread.replies.find(r=>r.id===replyTo)??thread.message)}</span><button type="button" aria-label="Clear reply target" disabled={action.busy} onClick={()=>{onReplyTargetChange?.(undefined);pending.current=null}}>×</button></div>}
    <label htmlFor="compose-text" className={"composer-label "+(thread?"sr-only":"")}>{task?"Task description":thread?"Write a reply":"Start a thread"}</label>
    <ComposerEditor id="compose-text" label={task?"Task description":thread?"Write a reply":"Start a thread"} value={text} readOnly={false} disabled={false} autoFocus={editing&&!thread} dark={ctx.dark} api={ctx.api} channel={channel??thread?.message.channel} placeholder={task?"What needs to be done?":thread?"Add to the conversation…":"What’s on your mind?"} onChange={changeText} onSubmit={()=>submit()} onEditLast={onEditLast}/>
    {!task&&ctx.api.canWrite("label")&&<div className="composer-labels-row"><Button type="button" variant="ghost" aria-expanded={labelsOpen} aria-controls="composer-labels" onClick={()=>setLabelsOpen(v=>!v)}>Labels{Object.keys(labels).length?" ("+Object.keys(labels).length+")":""}</Button>{Object.keys(labels).length>0&&!labelsOpen&&<span className="muted text-xs">{Object.entries(labels).map(([k,v])=>v?k+": "+v:k).join(" · ")}</span>}</div>}
    {labelsOpen&&!task&&<div id="composer-labels"><LabelEditor id="composer-label" labels={labels} busy={action.busy} onSave={(set,unset)=>{setLabels(prev=>{const next={...prev};for(const [k,v] of Object.entries(set))next[k]=v;for(const k of unset)delete next[k];return next});pending.current=null;setLabelsOpen(false)}} onCancel={()=>setLabelsOpen(false)}/></div>}
    {files.length>0&&<ul className="composer-files" aria-label="Files to attach">{files.map((f,i)=><li key={i+f.name}>{drawable(f)?<ImagePreview source={f} load={()=>Promise.resolve(f)} name={"Preview of "+f.name}/>:<IconFile size={12} aria-hidden="true"/>}<span>{f.name}</span><small><FileSize size={f.size}/></small><button type="button" aria-label={"Remove "+f.name} disabled={action.busy} onClick={()=>{setFileNote("");setFiles(a=>a.filter((_,n)=>n!==i));pending.current=null}}><IconX size={12} aria-hidden="true"/></button></li>)}</ul>}
    {fileNote&&<p role="status" className="muted text-xs">{fileNote}</p>}
    {!!action.error&&<div className="notice" role="alert"><IconCircleBang aria-hidden="true"/><strong>{sendProblem(action.error,task)}</strong></div>}
    {text.length>10000&&<p role="status" className="muted text-xs">Maximum length is 10,000 characters.</p>}
    <div className="composer-footer"><div className="button-row">
      {canAttach&&<><input ref={picker} type="file" multiple hidden aria-label="Choose files" onChange={e=>{const chosen=[...(e.target.files??[])];e.target.value="";addFiles(chosen)}}/><Button variant="ghost" type="button" aria-label="Attach files" title={full?`At most ${MAX_FILES} files`:"Attach files"} disabled={action.busy||full} onClick={()=>picker.current?.click()}><IconPaperclip aria-hidden="true"/></Button></>}
      {!thread&&<Button variant="ghost" type="button" onClick={()=>{setEditing(false);action.clear();restore.current=true;onClose?.()}} disabled={action.busy}>Cancel</Button>}
      <Button type="submit" className={thread?"reply-send":undefined} aria-label={thread?"Reply":undefined} title={thread?"Send reply":undefined} disabled={!filled||text.length>10000||action.busy}>{!thread&&(action.busy?"Sending…":task?"Create task":"Post")}<IconArrowRight aria-hidden="true"/></Button>
    </div></div>
  </form>
}
/** First-run and subsequent channel creation uses the actual C2 endpoint.
 * Unknown outcomes require a successful exact-prefix authorized refresh;
 * uniqueness prevents duplicate channels but never auto-retry a POST. */
export function ChannelCreator({ctx,open,onOpenChange,onCreated,returnFocus}:{ctx:Context;open:boolean;onOpenChange:(open:boolean)=>void;onCreated:()=>void;returnFocus:RefObject<HTMLElement|null>}){
  const [path,setPath]=useState("")
  const action=useAction(ctx.onSessionEnd),refresh=useAction(ctx.onSessionEnd)
  const inputRef=useRef<HTMLInputElement>(null),created=useRef(false)
  useEffect(()=>{if(open)created.current=false},[open])
  const busy=action.busy||refresh.busy
  // An unknown result may already have created the channel: read the list now and open it if so.
  useEffect(()=>{if(action.error instanceof ApiError&&action.error.kind==="unknownCommit")refresh.run(s=>ctx.api.channels(s,undefined,path),r=>{if(r.channels.some(c=>c.path===path))done(path)})},[action.error])
  const valid=/^[a-zA-Z0-9][a-zA-Z0-9._-]*(?:\/[a-zA-Z0-9][a-zA-Z0-9._-]*)*$/.test(path)&&path.length<=2048&&!path.split("/").some(x=>x==="."||x==="..")
  function clear(){setPath("");action.clear();refresh.clear()}
  function done(p:string){created.current=true;onOpenChange(false);clear();onCreated();navigate({page:"channel",workspace:ctx.api.workspace.id,path:p})}
  function dismiss(next:boolean){if(!next){if(busy)return;clear()}else created.current=false;onOpenChange(next)}
  if(!ctx.api.canWrite("createChannel"))return null
  return <Dialog.Root open={open} onOpenChange={dismiss} disablePointerDismissal={busy}><Dialog.Portal><Dialog.Backdrop className="channel-dialog-backdrop"/><Dialog.Popup className="channel-dialog" initialFocus={inputRef} finalFocus={()=>created.current?false:returnFocus.current?.isConnected?returnFocus.current:true}>
    <Dialog.Title className="channel-dialog-title">Create channel</Dialog.Title><Dialog.Description className="channel-dialog-description">Give the channel a path to organize conversations.</Dialog.Description>
    <form className="channel-create-form" onSubmit={e=>{e.preventDefault();if(!valid||busy)return;created.current=false;action.run(s=>ctx.api.createChannel(s,path),done)}}>
      <label htmlFor="new-channel-path">Channel path</label><Input ref={inputRef} id="new-channel-path" placeholder="engineering" value={path} maxLength={2048} readOnly={busy} onChange={e=>setPath(e.target.value)}/>
      {!!action.error&&<ErrorNote error={action.error}/>}
      {!!refresh.error&&<ErrorNote error={refresh.error}/>}
      <div className="channel-dialog-actions"><Dialog.Close render={<Button type="button" variant="ghost" size="sm" disabled={busy}/>}>Cancel</Dialog.Close><Button type="submit" size="sm" disabled={!valid||busy}>Create channel</Button></div>
    </form>
  </Dialog.Popup></Dialog.Portal></Dialog.Root>
}
export function ChannelView({ctx,path,channelsView,channelCount,onRefreshChannels,onCreateChannel}:{ctx:Context;path?:string;channelsView:View<Channels>;channelCount:number;onRefreshChannels:()=>void;onCreateChannel?:(trigger:HTMLElement)=>void}){
  const [labels,setLabels]=useState<string[]>([])
  const labelKey=labels.join("|")
  const {view,epoch,reload,refresh,accept}=useView("channel:"+(path??"")+":"+labelKey,s=>path?ctx.api.threads(s,{channel:path,labels}):Promise.resolve({threads:[],older:null}),ctx.onSessionEnd)
  const [extra,setExtra]=useState<Summary[]>([]),[cursor,setCursor]=useState<string|null|undefined>()
  const load=useAction(ctx.onSessionEnd)
  useLiveListener(b=>{if(touches(b,path))refresh()})
  useEffect(()=>{if(!path||view.kind!=="value"||!ctx.api.canWrite("post")||!("requestIdleCallback" in window))return;const idle=window.requestIdleCallback(()=>{void editorLoad().catch(()=>{})},{timeout:1200});return()=>window.cancelIdleCallback(idle)},[path,view.kind,ctx.api])
  useEffect(()=>{setExtra([]);setCursor(undefined)},[path,epoch,labelKey])
  return <><header className="channel-toolbar"><h1>{path?<><span className="heading-hash">#</span> {path}</>:"Channels"}</h1>{path&&ctx.api.canWrite("post")&&<Composer ctx={ctx} channel={path} onSent={refresh}/>}{path&&<FollowButton ctx={ctx} what={{channel:path}} label="this channel"/>}<Button className="toolbar-refresh" variant="ghost" onClick={path?reload:onRefreshChannels} aria-label={path?"Refresh":"Refresh channels"}><IconArrowsClockwise aria-hidden="true"/></Button></header>
    {path&&ctx.api.can("threads")&&<LabelFilterBar labels={labels} onChange={setLabels} id={"channel-label-filter"}/>}
    {!path?<div className="channel-empty-state"><ViewState view={channelsView} retry={onRefreshChannels}>{()=>{const hasChannels=channelCount>0;return <Empty title={hasChannels?"Select a channel":"No channels yet"} description={hasChannels?"Choose a channel from the workspace navigation.":onCreateChannel?"Create a channel to start conversations and organize work.":"Channels will appear here when you have access."} icon={<IconHash size={24} aria-hidden="true"/>} action={onCreateChannel&&<Button className="channel-empty-action" variant={hasChannels?"outline":"default"} size="sm" type="button" aria-haspopup="dialog" onClick={e=>onCreateChannel(e.currentTarget)}><IconPlus aria-hidden="true"/>Create channel</Button>}/>}}</ViewState></div>:<ViewState view={view} retry={reload}>{data=>{
      const rows=[...data.threads,...extra.filter(e=>!data.threads.some(x=>x.message.id===e.message.id))]
      const older=cursor===undefined?data.older:cursor
      return <><div className="section-head list-heading"><h2>Threads</h2><span className="muted">{rows.length}</span></div>{rows.length?<ThreadList items={rows} workspace={ctx.api.workspace.id} channelContext/>:<Empty title="No threads yet" description="A new conversation will appear here when posted."/>}
      {older&&<div className="pagination"><Button variant="outline" disabled={load.busy} onClick={()=>load.run(s=>ctx.api.threads(s,{channel:path,labels,before:older}),r=>{setExtra(e=>[...e,...r.threads]);setCursor(r.older??null)})}>Load older</Button></div>}{!!load.error&&<ErrorNote error={load.error}/>}</>
    }}</ViewState>}
  </>
}
// board.* labels repeat what the page already shows, such as the task state.
function LabelList({message}:{message:Message}){
  const labels=Object.entries(message.labels??{}).filter(([k,v])=>!k.startsWith("board.")&&typeof v==="string").sort(([a],[b])=>a<b?-1:1)
  return labels.length?<ul className="label-list" aria-label="Labels">{labels.map(([k,v])=><li key={k}><Badge variant="outline">{v?k+": "+v:k}</Badge></li>)}</ul>:null
}
function AttachmentList({message,ctx}:{message:Message;ctx:Context}){
  const [tree,setTree]=useState(false)
  const a=message.attachments
  if(!a.length)return null
  const allowed=ctx.api.can("attachment")
  const treeEligible=a.length>=2&&new Set(a.map(f=>f.name)).size===a.length&&a.every(f=>/^[^/\\\x00-\x1f]{1,160}$/.test(f.name)&&f.name!=="."&&f.name!==".."&&!f.name.endsWith("/"))
  return <div role="group" className="attachment-section" aria-label="Attachments"><div className="section-head"><span className="muted text-sm">{a.length} {a.length===1?"attachment":"attachments"}</span>{treeEligible&&allowed&&<Button variant="ghost" type="button" onClick={()=>setTree(v=>!v)}><IconFileTree aria-hidden="true"/>{tree?"List view":"Tree view"}</Button>}</div>
    {tree&&treeEligible&&allowed?<Suspense fallback={<div role="status">Loading file tree…</div>}><Files key={a.map(f=>f.id).join("|")} files={a} path={id=>ctx.api.attachmentPath(id)}/></Suspense>:<ul className="attachments">{a.map(f=><li key={f.id}>{allowed?<a download href={ctx.api.attachmentPath(f.id)} className="attachment">{drawable(f)?<ImagePreview source={f.id} load={s=>ctx.api.picture(s,f)} name={f.name}/>:<IconFile aria-hidden="true"/>}<span><strong>{f.name}</strong><small><FileSize size={f.size}/></small></span><IconArrowRight aria-hidden="true"/></a>:<span className="attachment"><IconFile aria-hidden="true"/><span>{f.name}<small>Download unavailable</small></span></span>}</li>)}</ul>}
  </div>
}
function ReactionBar({message:m,ctx,onChanged}:{message:Message;ctx:Context;onChanged:()=>void}){
  const action=useAction(ctx.onSessionEnd)
  useReconcile(action.error,onChanged)
  const groups=Object.entries(m.reactions??{}).filter(([emoji,ids])=>/^[a-z0-9_+-]{1,64}$/.test(emoji)&&Array.isArray(ids)&&ids.every(id=>typeof id==="string"))
  const icons:Record<string,string>={thumbs_up:"👍",heart:"❤️",eyes:"👀",party:"🎉",check:"✅"}
  const can=ctx.api.canWrite("react")
  const [expanded,setExpanded]=useState(false)
  const available=["thumbs_up","heart","eyes","party","check"]
  function toggle(emoji:string,ids:string[]){if(!can||action.busy)return;action.run(s=>ctx.api.react(s,m.id,emoji,ids.includes(ctx.actorId)),()=>{setExpanded(false);onChanged()})}
  if(!groups.length&&!can)return null
  return <div className="reaction-bar" aria-label="Reactions">{groups.map(([emoji,ids])=><button key={emoji} type="button" className="reaction-pill" disabled={!can||action.busy} aria-pressed={ids.includes(ctx.actorId)} aria-label={emoji+" "+ids.length+" reactions"} onClick={()=>toggle(emoji,ids)}>{icons[emoji]??":"+emoji+":"} {ids.length}</button>)}{can&&<button type="button" className="reaction-pill" aria-label="Add reaction" disabled={action.busy} aria-expanded={expanded} onClick={()=>setExpanded(!expanded)}>+</button>}{expanded&&available.map(emoji=><button key={emoji} type="button" className="reaction-pill" aria-label={"React "+emoji} disabled={action.busy} onClick={()=>toggle(emoji,groups.find(g=>g[0]===emoji)?.[1]??[])}>{icons[emoji]}</button>)}{!!action.error&&<ErrorNote error={action.error}/>}</div>
}
export function MessageCard({m,ctx,onChanged,root=false,replyTarget,onReplyTo,replyLocked=false,requestEdit=false,onRequestEditHandled,context}:{m:Message;ctx:Context;onChanged:()=>void;root?:boolean;replyTarget?:Message;onReplyTo?:(id:string)=>void;replyLocked?:boolean;requestEdit?:boolean;onRequestEditHandled?:()=>void;context?:ReactNode}){
  const [edit,setEdit]=useState(false),[draft,setDraft]=useState(m.text),[confirm,setConfirm]=useState(false),[editingLabels,setEditingLabels]=useState(false)
  // base: the text when this edit began. sent: the edit last sent, whose answer may have been lost.
  const [base,setBase]=useState(m.text),[sent,setSent]=useState<string|null>(null),[status,setStatus]=useState("")
  const action=useAction(ctx.onSessionEnd),inboxAction=useAction(ctx.onSessionEnd),editRef=useRef<HTMLTextAreaElement>(null)
  useReconcile(action.error,onChanged)
  useReconcile(inboxAction.error,onChanged)
  useEffect(()=>{if(!status)return;const timer=window.setTimeout(()=>setStatus(""),2500);return()=>window.clearTimeout(timer)},[status])
  function copy(text:string,label:string){void navigator.clipboard.writeText(text).then(()=>setStatus("Copied "+label),()=>setStatus("Couldn’t copy "+label))}
  function addToInbox(){if(inboxAction.busy)return;inboxAction.run(s=>ctx.api.addInbox(s,m.id),()=>setStatus("Added to your inbox"))}
  const owner=typeof m.by==="string"?m.by:(m.by&&typeof m.by==="object"&&"actor" in m.by)?(m.by as {actor:unknown}).actor:undefined
  const own=owner===ctx.actorId&&m.author?.verified===true&&!m.deleted
  const canEdit=own&&ctx.api.canWrite("edit"),canDelete=own&&ctx.api.canWrite("delete"),canLabel=!m.deleted&&ctx.api.canWrite("label")
  useEffect(()=>{if(!edit)setDraft(m.text)},[m.text,edit])
  useEffect(()=>{if(!requestEdit)return;if(canEdit){setBase(m.text);setEdit(true);setEditingLabels(false);setConfirm(false)}onRequestEditHandled?.()},[requestEdit,canEdit])
  useEffect(()=>{if(!edit)return;const el=editRef.current;if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length)}},[edit])
  // The authoritative text is what was sent: the lost answer was a success, so leave the form.
  useEffect(()=>{if(sent!==null&&m.text===sent){setEdit(false);setSent(null)}},[m.text,sent])
  const subagent=isSubagent(m)
  const firstLine=m.text.split("\n")[0]
  const sameTitle=root&&firstLine.length<=120&&firstLine===titleOf(m)
  const displayText=sameTitle?m.text.split("\n").slice(1).join("\n").trimStart():m.text
  return <article className={"message-card"+(subagent?" subagent-message":"")} id={"message-"+m.id} tabIndex={-1}>
    <ActorAvatar message={m}/><div className="message-content">{subagent?<div className="subagent-head"><span className="subagent-name">Subagent “{subagentName(m)}”</span><SubagentWhen value={m.createdAt}/>{m.editedAt&&<span className="muted">(edited)</span>}</div>:<div className="message-meta"><strong>{authorName(m)}</strong>{actorKind(m)!=="Person"&&<Badge variant="outline" className={actorKind(m)==="Agent"?"agent-label":"actor-label"}>{actorKind(m)}</Badge>}{context}<Time value={m.createdAt}/>{m.editedAt&&<span className="muted">(edited)</span>}</div>}
    {m.replyTo&&<span className="reply-context"><IconComment size={12} aria-hidden="true"/> {replyTarget&&!replyTarget.deleted?<>Reply to <button className="reply-target" type="button" onClick={()=>{const el=document.getElementById("message-"+replyTarget.id);el?.scrollIntoView({block:"center"});el?.focus({preventScroll:true})}}>{authorName(replyTarget)} · {snippet(replyTarget.text).slice(0,50)}</button></>:"Reply to an earlier message"}</span>}
    {edit&&sent!==null&&m.text!==base&&<div className="notice" role="status"><strong>Changed while you were editing.</strong><p>Current version:</p><blockquote className="muted">{m.text}</blockquote></div>}
    {m.deleted?<p className="muted">Message deleted</p>:edit?<form onSubmit={e=>{e.preventDefault();if(action.busy)return;setSent(draft);action.run(s=>ctx.api.edit(s,m.id,draft,m.revision),()=>{setSent(null);setEdit(false);onChanged()})}}><label htmlFor={"edit-"+m.id} className="sr-only">Edit message</label><Textarea ref={editRef} id={"edit-"+m.id} maxLength={10000} value={draft} onChange={e=>setDraft(e.target.value)}/><div className="button-row mt-2"><Button type="button" variant="ghost" disabled={action.busy} onClick={()=>setEdit(false)}>Cancel</Button><Button type="submit" disabled={!draft.trim()||action.busy}>Save edit</Button></div></form>:displayText?<MessageBody text={displayText} dark={ctx.dark} api={ctx.api} channel={m.channel}/>:null}
    {!m.deleted&&<LabelList message={m}/>}{!m.deleted&&editingLabels&&!edit&&<LabelEditor id={"labels-"+m.id} labels={m.labels} busy={action.busy} onSave={(set,unset)=>action.run(s=>ctx.api.writeLabels(s,m.id,set,unset),()=>{setEditingLabels(false);onChanged()})} onCancel={()=>setEditingLabels(false)}/>}{!m.deleted&&<AttachmentList message={m} ctx={ctx}/>}{!m.deleted&&<ReactionBar message={m} ctx={ctx} onChanged={onChanged}/>}
    {!!inboxAction.error&&<ErrorNote error={inboxAction.error}/>}
    {!m.deleted&&!edit&&<div className="message-actions">{onReplyTo&&<button type="button" className="context-reply" aria-label="Reply to this message" title="Reply to this message" disabled={replyLocked} onClick={()=>onReplyTo(m.id)}><IconComment size={16} aria-hidden="true"/></button>}{canEdit&&<button type="button" disabled={action.busy} onClick={()=>{setBase(m.text);setEdit(true);setEditingLabels(false)}}>Edit</button>}{canDelete&&<button type="button" disabled={action.busy} onClick={()=>{setEditingLabels(false);setConfirm(true)}}>Delete</button>}{canLabel&&<button type="button" disabled={action.busy} aria-expanded={editingLabels} onClick={()=>setEditingLabels(v=>!v)}>Labels</button>}<Menu.Root><Menu.Trigger type="button" className="message-more" aria-label="More message actions" title="More message actions" disabled={action.busy}><IconEllipsis size={16} aria-hidden="true"/></Menu.Trigger><Menu.Portal><Menu.Positioner side="bottom" align="end" sideOffset={4} className="message-menu-positioner"><Menu.Popup className="message-menu">{m.text&&<Menu.Item className="message-menu-item" onClick={()=>copy(m.text,"text")}>Copy text</Menu.Item>}<Menu.Item className="message-menu-item" onClick={()=>copy(String(m.id),"id")}>Copy id<span className="hint">#{m.id}</span></Menu.Item>{ctx.api.canWrite("addInboxItem")&&<Menu.Item className="message-menu-item" onClick={addToInbox}>{m.re===null?"Add thread to inbox":"Add to inbox"}</Menu.Item>}</Menu.Popup></Menu.Positioner></Menu.Portal></Menu.Root></div>}
    {!!status&&<p className="message-status" role="status">{status}</p>}
    {confirm&&<div className="notice" role="group" aria-label="Confirm message deletion"><div><strong>Delete this message?</strong><p>Its content will become a tombstone; replies remain.</p><div className="button-row mt-2"><Button variant="outline" disabled={action.busy} onClick={()=>setConfirm(false)}>Keep message</Button><Button variant="destructive" disabled={action.busy} onClick={()=>{if(action.busy)return;// A delete of something already deleted by someone else counts as done: the thread is read back to check.
                  action.run(s=>ctx.api.delete(s,m.id,m.revision).then(()=>true).catch(async e=>{const t=await ctx.api.thread(s,m.re??m.id);const fresh=[t.message,...t.replies].find(x=>x.id===m.id);if(fresh?.deleted)return true;throw e}),()=>{setConfirm(false);onChanged()})}}>Delete message</Button></div></div></div>}
    {!!action.error&&<ErrorNote error={action.error}/>}</div>
  </article>
}
export function ThreadConversation({ctx,data,reload}:{ctx:Context;data:Thread;reload:()=>void}){
  const [target,setTarget]=useState<string|undefined>(),[replyLocked,setReplyLocked]=useState(false),[editRequest,setEditRequest]=useState<string|null>(null)
  const typing=useTyping(ctx.api,data.message.channel,data.message.id,ctx.actorId)
  // Replies loaded before the newest page, oldest first. `older` is the cursor for the next earlier page once one has loaded.
  const [earlier,setEarlier]=useState<Message[]>([]),[older,setOlder]=useState<string|null|undefined>()
  const loader=useAction(ctx.onSessionEnd)
  const olderCursor=older!==undefined?older:data.older
  const replies=[...earlier,...data.replies.filter(r=>!earlier.some(e=>e.id===r.id))]
  const canReply=!data.message.deleted&&ctx.api.canWrite("post")
  function chooseReply(id:string){if(replyLocked||!canReply)return;setTarget(id);requestAnimationFrame(()=>document.getElementById("compose-text")?.focus())}
  function loadEarlier(){if(!olderCursor||loader.busy)return;loader.run(s=>ctx.api.threadBefore(s,data.message.id,olderCursor),page=>{setEarlier(e=>[...page.replies.filter(r=>!e.some(x=>x.id===r.id)),...e]);setOlder(page.older)})}
  function editLast(){const mine=lastOwn([data.message,...replies],ctx.actorId);if(mine)setEditRequest(mine.id)}
  return <div className="conversation-measure"><div className="message-stream"><MessageCard m={data.message} ctx={ctx} onChanged={reload} root requestEdit={editRequest===data.message.id} onRequestEditHandled={()=>setEditRequest(null)}/>{replies.length>0&&<div className="section-head thread-divider"><h2>{replies.length} {replies.length===1?"reply":"replies"} shown</h2></div>}{olderCursor&&<div className="button-row"><Button variant="outline" size="sm" disabled={loader.busy} onClick={loadEarlier}>Load earlier replies</Button>{!!loader.error&&<ErrorNote error={loader.error}/>}</div>}{replies.map(m=><MessageCard key={m.id} m={m} ctx={ctx} onChanged={reload} replyTarget={[data.message,...replies].find(r=>r.id===m.replyTo)} onReplyTo={canReply&&!m.deleted?chooseReply:undefined} replyLocked={replyLocked} requestEdit={editRequest===m.id} onRequestEditHandled={()=>setEditRequest(null)}/>)}</div>{typing.length>0&&<p className="typing-indicator" role="status" aria-live="polite">{typingText(typing)}</p>}{!data.message.deleted&&<Composer ctx={ctx} thread={data} onSent={reload} onEditLast={editLast} replyTo={target} onReplyTargetChange={setTarget} onReplyTargetLock={setReplyLocked}/>}</div>
}
export function ThreadView({ctx,id,onChannel}:{ctx:Context;id:string;onChannel?:(root:string,channel:string)=>void}){
  const {view,reload,refresh,accept}=useView("thread:"+id,s=>ctx.api.thread(s,id),ctx.onSessionEnd)
  const actualChannel=view.kind==="value"?view.data.message.channel:undefined
  useLiveListener(b=>{if(touches(b,actualChannel))refresh()})
  useEffect(()=>{if(actualChannel)onChannel?.(id,actualChannel)},[id,actualChannel,onChannel])
  return <ViewState view={view} retry={reload}>{data=><><header className="page-header detail-header"><div><RouteLink className="breadcrumb-back" to={{page:"channel",workspace:ctx.api.workspace.id,path:data.message.channel}}><IconArrowLeft size={12} aria-hidden="true"/>{data.message.channel}</RouteLink><h1><MessageTitle message={data.message} ctx={ctx}/></h1></div><div className="button-row detail-actions"><FollowButton ctx={ctx} what={{thread:data.message.id}} label="this thread"/><Button variant="ghost" onClick={reload} aria-label="Refresh thread"><IconArrowsClockwise aria-hidden="true"/></Button></div></header><ThreadConversation ctx={ctx} data={data} reload={refresh}/></>}</ViewState>
}
export function SearchView({ctx}:{ctx:Context}){
  const [input,setInput]=useState(""),[text,setText]=useState(""),[submitted,setSubmitted]=useState(false),[labels,setLabels]=useState<string[]>([])
  const labelKey=labels.join("|")
  const {view,reload}=useView("search:"+text+":"+labelKey,s=>submitted&&text?ctx.api.threads(s,{text,labels}):Promise.resolve({threads:[],older:null}),ctx.onSessionEnd)
  const [extra,setExtra]=useState<Summary[]>([]),[cursor,setCursor]=useState<string|null|undefined>()
  const load=useAction(ctx.onSessionEnd)
  useEffect(()=>{setExtra([]);setCursor(undefined)},[text,labelKey])
  function submit(e:FormEvent){e.preventDefault();setExtra([]);setCursor(undefined);setSubmitted(true);if(input.trim()===text)reload();else setText(input.trim())}
  return <><header className="compact-view-header"><h1>Search</h1></header><form className="search-form" onSubmit={submit}><label htmlFor="search-query" className="sr-only">Search threads</label><Input id="search-query" placeholder="Search threads…" value={input} onChange={e=>setInput(e.target.value)} maxLength={1000}/><Button type="submit" disabled={!input.trim()}><IconMagnifyingGlass aria-hidden="true"/> Search</Button></form><LabelFilterBar labels={labels} onChange={setLabels} id="search-label-filter"/>
  {!submitted?<Empty title="Find a conversation" description="Search is limited to this workspace and authorized threads." icon={<IconMagnifyingGlass size={24} aria-hidden="true"/>}/>:<ViewState view={view} retry={reload}>{d=>{const rows=[...d.threads,...extra];const older=cursor===undefined?d.older:cursor;return <><div className="section-head"><h2>Results</h2><span className="muted">{rows.length} shown</span></div>{rows.length?<ThreadList items={rows} workspace={ctx.api.workspace.id}/>:<Empty title="No results" description="Try a different search term."/>}{older&&<Button variant="outline" disabled={load.busy} onClick={()=>load.run(s=>ctx.api.threads(s,{text,labels,before:older}),d=>{setExtra(x=>[...x,...d.threads]);setCursor(d.older??null)})}>Load more</Button>}{!!load.error&&<ErrorNote error={load.error}/>}</>}}</ViewState>}</>
}
export function ActivityView({ctx,channels}:{ctx:Context;channels:string[]}){
  const [input,setInput]=useState(""),[text,setText]=useState(""),[labels,setLabels]=useState<string[]>([]),[channel,setChannel]=useState(channels[0]??""),[editRequest,setEditRequest]=useState<string|null>(null)
  useEffect(()=>{const timer=window.setTimeout(()=>setText(input.trim()),250);return()=>window.clearTimeout(timer)},[input])
  useEffect(()=>{if(!channels.includes(channel))setChannel(channels[0]??"")},[channels,channel])
  const filterKey=text+"|"+labels.join("|")
  const {view,reload,refresh}=useView("activity:"+filterKey,s=>ctx.api.feed(s,{all:true,last:100,...(text?{text}:{}),...(labels.length?{labels}:{})}),ctx.onSessionEnd)
  useLiveListener(b=>{if(b.reset||b.channels.has("*"))refresh()})
  let messages:Message[]=[]
  const byId=new Map<string,Message>()
  if(view.kind==="value"){
    for(const event of view.data.events)byId.set(event.message.id,event.message)
    messages=[...byId.values()].sort((a,b)=>{const aa=a.createdAt??"",bb=b.createdAt??"";return aa<bb?-1:aa>bb?1:a.id.localeCompare(b.id,undefined,{numeric:true})})
  }
  function editLast(){const mine=lastOwn(messages,ctx.actorId);if(mine)setEditRequest(mine.id)}
  const filtered=!!text||labels.length>0
  return <>
    <header className="compact-view-header"><h1>Activity</h1><Button variant="ghost" onClick={reload} aria-label="Refresh activity"><IconArrowsClockwise aria-hidden="true"/></Button></header>
    <p className="activity-meta muted">The latest across every channel</p>
    <div className="activity-filters" role="group" aria-label="Activity filters">
      <label htmlFor="activity-text" className="sr-only">Filter activity by text</label>
      <Input id="activity-text" aria-label="Filter activity by text" placeholder="Filter activity by text…" maxLength={800} value={input} onChange={e=>setInput(e.target.value)}/>
      {(input||labels.length>0)&&<Button type="button" variant="outline" size="sm" onClick={()=>{setInput("");setText("");setLabels([])}}>Clear filters</Button>}
    </div>
    <LabelFilterBar labels={labels} onChange={setLabels} id="activity-label-filter"/>
    <ViewState view={view} retry={reload}>{()=><>
      {messages.length?<div className="activity-feed" aria-label="Messages across channels">{messages.map(m=><MessageCard key={m.id} m={m} ctx={ctx} onChanged={refresh} replyTarget={m.replyTo?byId.get(m.replyTo):undefined} requestEdit={editRequest===m.id} onRequestEditHandled={()=>setEditRequest(null)} context={<span className="activity-where">{m.re===null?"in ":"replied in "}<RouteLink to={{page:"thread",workspace:ctx.api.workspace.id,root:m.re??m.id}}>#{m.channel}</RouteLink></span>}/>)}</div>:<Empty title={filtered?"Nothing matches these filters":"Nothing here yet"} description={filtered?"Try a different text or label filter.":"Start a thread below and it will appear across activity."} icon={<IconComment size={24} aria-hidden="true"/>}/>}
    </>}</ViewState>
    {channels.length>0?<section className="activity-composer" aria-label="Start a thread from activity">
      <div className="activity-composer-head"><label htmlFor="activity-channel">Post in channel</label><select id="activity-channel" aria-label="Post in channel" value={channel} onChange={e=>setChannel(e.target.value)}>{channels.map(c=><option key={c}>{c}</option>)}</select></div>
      <Composer key="activity" ctx={ctx} channel={channel} scope="activity" initialOpen onSent={refresh} onEditLast={editLast}/>
    </section>:<p className="muted">No channels available to post in.</p>}
  </>
}
const inboxStates:[InboxState,string][]=[["all","All"],["unread","Unread"],["read","Read"],["snoozed","Snoozed"]]
/** Local wall-clock choices. Monday means the next one, never today. */
export function snoozeChoices(now=new Date()):[string,Date][]{
  const morning=(days:number)=>{const d=new Date(now);d.setDate(d.getDate()+days);d.setHours(9,0,0,0);return d}
  return [["In 3 hours",new Date(now.getTime()+3*60*60*1000)],["Tomorrow morning",morning(1)],["Next Monday",morning((8-now.getDay())%7||7)]]
}
type InboxItem=Inbox["items"][number]
const inboxItemId=(item:InboxItem)=>item.message??item.thread
const inboxItemUnread=(item:InboxItem)=>item.unread>0||!!item.unreadTask
const inboxItemSnoozed=(item:InboxItem,now=Date.now())=>!!item.snoozed&&Date.parse(item.snoozed)>now
// Same order as the server and pinned Board: newest arrival first, then item id.
function insertByArrival(rows:InboxItem[],item:InboxItem):InboxItem[]{
  const at=(x:InboxItem)=>Date.parse(x.at??"")||0
  const t=at(item)
  const i=rows.findIndex(row=>at(row)<t||(at(row)===t&&(row.thread<item.thread||(row.thread===item.thread&&inboxItemId(row)<inboxItemId(item)))))
  return i<0?[...rows,item]:[...rows.slice(0,i),item,...rows.slice(i)]
}
function InboxThreadPane({ctx,id}:{ctx:Context;id:string}){
  const {view,reload,refresh}=useView("inbox-thread:"+id,s=>ctx.api.thread(s,id),ctx.onSessionEnd)
  const channel=view.kind==="value"?view.data.message.channel:undefined
  useLiveListener(b=>{if(touches(b,channel))refresh()})
  return <ViewState view={view} retry={reload}>{data=><><header className="inbox-detail-header"><div><h2><MessageTitle message={data.message} ctx={ctx}/></h2><p className="muted">#{data.message.channel}</p></div><div className="button-row"><FollowButton ctx={ctx} what={{thread:data.message.id}} label="this thread"/><Button variant="ghost" onClick={refresh} aria-label="Refresh thread"><IconArrowsClockwise aria-hidden="true"/></Button></div></header><ThreadConversation ctx={ctx} data={data} reload={refresh}/></>}</ViewState>
}
export function InboxView({ctx}:{ctx:Context}){
  const route=useRoute()
  const show:InboxState=route.show==="unread"||route.show==="read"||route.show==="snoozed"?route.show:"all"
  const [label,setLabel]=useState("")
  const {view,reload,refresh:quiet,accept}=useView("inbox:"+show+":"+label,s=>ctx.api.inbox(s,show,undefined,label||undefined),ctx.onSessionEnd)
  useLiveListener(b=>{if(b.inbox||b.reset)quiet()})
  const action=useAction(ctx.onSessionEnd)
  useReconcile(action.error,quiet)
  const busy=action.busy
  function refresh(){quiet()}
  const [extra,setExtra]=useState<Inbox["items"]>([]),[cursor,setCursor]=useState<string|null|undefined>(),[snoozing,setSnoozing]=useState<string>()
  useEffect(()=>{setExtra([]);setCursor(undefined);setSnoozing(undefined)},[view.kind,show,label])
  // A snooze ends with no event, so read the inbox again just after the first one in view ends.
  const wakeAt=Math.min(...(view.kind==="value"?view.data.items.concat(extra):[]).map(i=>i.snoozed?Date.parse(i.snoozed):NaN).filter(t=>t>Date.now()))
  useEffect(()=>{
    if(!Number.isFinite(wakeAt))return
    const t=window.setTimeout(()=>quiet(),Math.min(wakeAt-Date.now()+250,2147483647))
    return()=>clearTimeout(t)
  },[wakeAt])
  const baseRows=view.kind==="value"?view.data.items:[]
  const rows=view.kind==="value"?[...baseRows,...extra.filter(e=>!baseRows.some(x=>inboxItemId(x)===inboxItemId(e)))]:[]
  const selectedId=route.item
  const selectedItemId=selectedId&&selectedId!=="end"?selectedId:null
  const freshFound=selectedItemId?baseRows.find(item=>inboxItemId(item)===selectedItemId):undefined
  const extraFound=!freshFound&&selectedItemId?extra.find(item=>inboxItemId(item)===selectedItemId):undefined
  // The open item may no longer be in the filtered list (it was read, snoozed or
  // removed). Look it up in the whole unfiltered inbox so absence alone never
  // decides: a removed item is gone, a read or snoozed one still exists.
  const [resolved,setResolved]=useState<{id:string;item:InboxItem|null}|null>(null)
  const resolvedFor=selectedItemId&&resolved?.id===selectedItemId?resolved:null
  useEffect(()=>{if(freshFound)setResolved(r=>r&&r.id===selectedItemId?null:r)},[!!freshFound,selectedItemId])
  useEffect(()=>{
    if(!selectedItemId||view.kind!=="value"||freshFound)return
    const c=new AbortController()
    ctx.api.inboxLookup(c.signal,selectedItemId).then(item=>{
      if(!c.signal.aborted)setResolved({id:selectedItemId,item})
    }).catch(e=>{
      if(c.signal.aborted)return
      if(e instanceof ApiError&&e.kind==="signedOut")ctx.onSessionEnd()
    })
    return()=>c.abort()
  },[selectedItemId,view,show,label,!!freshFound])
  const shown=useRef<InboxItem|null>(null)
  if(!selectedItemId)shown.current=null
  else if(shown.current&&inboxItemId(shown.current)!==selectedItemId)shown.current=null
  const snapshot=shown.current&&selectedItemId&&inboxItemId(shown.current)===selectedItemId?shown.current:undefined
  const current=freshFound??(resolvedFor?resolvedFor.item??undefined:extraFound??snapshot)
  const gone=!!selectedItemId&&!freshFound&&!!resolvedFor&&resolvedFor.item===null
  if(gone)shown.current=null
  else if(current&&(shown.current===null||inboxItemId(shown.current)!==inboxItemId(current)))shown.current=current
  // Opened from the unread ones, it was read, and stays among them while it is open (Board inbox.tsx:66-67, store.ts:1132-1139).
  const openId=current?inboxItemId(current):null
  const stays=show==="unread"&&!!current&&!inboxItemSnoozed(current)&&!!shown.current&&inboxItemUnread(shown.current)&&inboxItemId(shown.current)===inboxItemId(current)
  let displayRows=rows
  if(selectedItemId){
    const others=rows.filter(item=>inboxItemId(item)!==selectedItemId)
    const selectedBelongs=!!current&&(
      show==="unread"?!inboxItemSnoozed(current)&&(inboxItemUnread(current)||stays):
      show==="read"?!inboxItemSnoozed(current)&&!inboxItemUnread(current):
      show==="snoozed"?inboxItemSnoozed(current):
      !inboxItemSnoozed(current))
    if(!selectedBelongs)displayRows=others
    else if(freshFound)displayRows=rows.map(item=>inboxItemId(item)===selectedItemId?current!:item)
    else displayRows=insertByArrival(others,current!)
  }
  const kept=useRef<string|null>(null)
  useEffect(()=>{if(kept.current!==selectedId)kept.current=null},[selectedId])
  // On a desktop the inbox opens at the first unread item, or the list's first, like Board.
  useEffect(()=>{
    if(route.item!==undefined||view.kind!=="value"||route.page!=="inbox")return
    if(typeof matchMedia==="function"&&!matchMedia("(min-width: 901px)").matches)return
    const list=view.data.items
    if(!list.length)return
    const first=list.find(inboxItemUnread)??list[0]
    navigate({...parseRoute(),item:inboxItemId(first)},true)
  },[route.item,route.page,view.kind,view.kind==="value"?view.data.items.length:0,show,label])
  // An item confirmed removed (here or in another tab), or no longer visible,
  // closes at once; Board then opens the next unread or the list's first.
  useEffect(()=>{
    if(!gone)return
    const others=rows.filter(item=>inboxItemId(item)!==selectedItemId)
    const desktop=typeof matchMedia!=="function"||matchMedia("(min-width: 901px)").matches
    const first=desktop?(others.find(inboxItemUnread)??others[0]):undefined
    navigate({...parseRoute(),item:first?inboxItemId(first):undefined},true)
  },[gone,selectedItemId])
  // Reading an open item marks just that item read. A tab nobody is looking at
  // waits until it is visible again (Board inbox.tsx:69-85). Kept-unread items wait for the next open.
  const openUnread=current?current.unread+(current.unreadTask?1:0):0
  const refreshRef=useRef(quiet);refreshRef.current=quiet
  useEffect(()=>{
    if(openId===null||openUnread===0||kept.current===openId||!ctx.api.canWrite("markInboxItem"))return
    const c=new AbortController();let stopped=false,sent=false
    const read=()=>{
      if(stopped||sent||document.visibilityState!=="visible")return
      sent=true
      ctx.api.markInbox(c.signal,openId,false).then(()=>{if(!stopped)refreshRef.current()}).catch(e=>{
        if(stopped)return
        if(e instanceof ApiError&&e.kind==="signedOut")ctx.onSessionEnd()
        else sent=false
      })
    }
    read()
    document.addEventListener("visibilitychange",read)
    return()=>{stopped=true;c.abort();document.removeEventListener("visibilitychange",read)}
  },[openId,openUnread])
  function goTo(id:string|null){navigate({...parseRoute(),item:id??"end"})}
  function nextUnread(signal:AbortSignal,exclude:string|undefined){
    return ctx.api.inbox(signal,"unread",undefined,label||undefined).then(list=>{
      const pick=list.items.find(item=>inboxItemId(item)!==exclude)
      return pick?inboxItemId(pick):null
    })
  }
  function moveNext(){
    if(busy)return
    const id=current?inboxItemId(current):undefined
    action.run(s=>nextUnread(s,id),next=>goTo(next))
  }
  function keepUnread(){
    const item=current
    if(!item||busy)return
    const id=inboxItemId(item)
    kept.current=id
    action.run(async signal=>{
      if(ctx.api.canWrite("markInboxItem"))await ctx.api.markInbox(signal,id,true)
      return nextUnread(signal,id)
    },next=>{quiet();goTo(next)})
  }
  function removeItem(item:InboxItem){
    if(busy)return
    const id=inboxItemId(item),wasCurrent=id===openId
    action.run(async signal=>{
      await ctx.api.removeInbox(signal,id)
      return wasCurrent?nextUnread(signal,id):undefined
    },next=>{quiet();if(wasCurrent)goTo(next??null)})
  }
  function snoozeItem(item:InboxItem,until:string|null){
    if(busy)return
    const id=inboxItemId(item),wasCurrent=id===openId
    action.run(async signal=>{
      await ctx.api.snoozeInbox(signal,id,until)
      return wasCurrent?nextUnread(signal,id):undefined
    },next=>{quiet();if(wasCurrent)goTo(next??null)})
  }
  function markToggle(item:InboxItem){
    if(busy)return
    const id=inboxItemId(item),unread=inboxItemUnread(item)
    if(!unread&&id===openId)kept.current=id
    action.run(s=>ctx.api.markInbox(s,id,!unread),quiet)
  }
  function step(by:number){
    const here=current?displayRows.findIndex(item=>inboxItemId(item)===openId):-1
    const next=displayRows[here===-1?0:here+by]
    if(next)navigate({...route,item:inboxItemId(next)})
  }
  const keys=useRef({keepUnread,moveNext,removeItem,step})
  keys.current={keepUnread,moveNext,removeItem,step}
  const acting=!!current
  useEffect(()=>{
    const onKey=(event:KeyboardEvent)=>{
      if(event.metaKey||event.ctrlKey||event.altKey||event.shiftKey)return
      const target=event.target as HTMLElement
      if(target!==document.body&&target.closest('input,textarea,select,[contenteditable],[role="menu"],[role="dialog"],[role="listbox"]'))return
      if(event.key==="ArrowDown")keys.current.step(1)
      else if(event.key==="ArrowUp")keys.current.step(-1)
      else if(!acting)return
      else if(event.key==="ArrowRight")keys.current.moveNext()
      else if(event.key==="ArrowLeft")keys.current.keepUnread()
      else if(event.key==="Backspace"||event.key==="Delete"){if(current)keys.current.removeItem(current)}
      else return
      event.preventDefault()
    }
    document.addEventListener("keydown",onKey)
    return()=>document.removeEventListener("keydown",onKey)
  },[acting,current])
  // Typing anywhere that is not a field lands in the open thread's composer.
  useEffect(()=>{
    const onKey=(event:KeyboardEvent)=>{
      if(event.metaKey||event.ctrlKey||event.altKey||event.key.length!==1)return
      const target=event.target as HTMLElement
      if(target!==document.body&&target.closest('input,textarea,select,[contenteditable],[role="menu"],[role="dialog"],[role="listbox"]'))return
      document.querySelector<HTMLElement>('.inbox-detail .board-editor [role="textbox"]')?.focus()
    }
    document.addEventListener("keydown",onKey)
    return()=>document.removeEventListener("keydown",onKey)
  },[])
  function changeShow(next:InboxState){navigate({...route,show:next==="all"?undefined:next,item:undefined})}
  return <><header className="compact-view-header"><h1>Inbox</h1><Button variant="ghost" onClick={refresh} aria-label="Refresh inbox"><IconArrowsClockwise aria-hidden="true"/></Button></header>
  <div className="inbox-filter" role="group" aria-label="Show">{inboxStates.map(([value,caption])=><Button key={value} size="sm" variant={show===value?"secondary":"ghost"} aria-pressed={show===value} onClick={()=>changeShow(value)}>{caption}</Button>)}</div>
  <LabelFilterBar labels={label?[label]:[]} onChange={next=>setLabel(next[0]??"")} single id="inbox-label-filter"/>
  <ViewState view={view} retry={refresh}>{d=>{
    const older=cursor===undefined?d.older:cursor
    return <div className={"inbox-shell"+(current?" has-item":"")}>
      <div className="inbox-list-pane">
        <div className="section-head"><h2>Activity</h2><Badge variant="outline">{d.unread} unread</Badge></div>
        {displayRows.length?<ul className="thread-list inbox-list">{displayRows.map(item=>{
          const id=inboxItemId(item),title=titleOf(item.first),unread=inboxItemUnread(item)
          return <li key={id}><div className={"inbox-row"+(id===openId?" active":"")}><RouteLink className="thread-row" aria-current={id===openId?"true":undefined} to={{...route,item:id}}><ActorAvatar message={item.last}/><div className="thread-summary"><div className="row-meta"><Badge variant={unread?"default":"outline"}>{unread?"Unread":"Read"}</Badge>{isSubagent(item.last)&&<span>{<><span className="subagent-mark" aria-hidden="true"/><span className="sr-only">Subagent </span></>}{subagentName(item.last)}</span>}{item.snoozed&&<span>Snoozed until <Time value={item.snoozed}/></span>}<Time value={item.at}/></div><strong>{title}</strong><p>{snippet(item.last.text)}</p><span className="muted text-sm">{item.reasons.join(" · ")}</span></div></RouteLink>
            <div className="inbox-actions">
              {ctx.api.canWrite("markInboxItem")&&<Button variant="ghost" title={unread?"Mark read":"Mark unread"} aria-label={(unread?"Mark read: ":"Mark unread: ")+title} disabled={busy} onClick={()=>markToggle(item)}>{unread?<IconCheck aria-hidden="true"/>:<IconEnvelope aria-hidden="true"/>}</Button>}
              {ctx.api.canWrite("snoozeInboxItem")&&(item.snoozed?<Button variant="ghost" title="End snooze" aria-label={"End snooze: "+title} disabled={busy} onClick={()=>snoozeItem(item,null)}><IconInbox aria-hidden="true"/></Button>:<Button variant="ghost" title="Snooze" aria-label={"Snooze: "+title} aria-expanded={snoozing===id} disabled={busy} onClick={()=>setSnoozing(v=>v===id?undefined:id)}><IconCircleClock aria-hidden="true"/></Button>)}
              {ctx.api.canWrite("removeInboxItem")&&<Button variant="ghost" title="Remove from inbox" aria-label={"Remove: "+title} disabled={busy} onClick={()=>removeItem(item)}><IconTrash aria-hidden="true"/></Button>}
            </div></div>
            {snoozing===id&&<div className="snooze-choices" role="group" aria-label={"Snooze "+title}>{snoozeChoices().map(([caption,until])=><Button key={caption} size="sm" variant="outline" disabled={busy} onClick={()=>{setSnoozing(undefined);snoozeItem(item,until.toISOString())}}>{caption}</Button>)}</div>}
          </li>})}</ul>:show==="all"?<Empty title="You’re caught up" description="New activity will appear here when it arrives." icon={<IconInbox size={24} aria-hidden="true"/>}/>:<Empty title={show==="unread"?"Nothing unread":show==="read"?"Nothing read":"Nothing snoozed"} description="Choose All to see the rest of your inbox." icon={<IconInbox size={24} aria-hidden="true"/>}/>}
        {older&&<Button variant="outline" disabled={busy} onClick={()=>action.run(s=>ctx.api.inbox(s,show,older,label||undefined),r=>{setExtra(a=>[...a,...r.items]);setCursor(r.older??null)})}>Load older</Button>}{!!action.error&&<ErrorNote error={action.error}/>}
      </div>
      {(current||selectedId==="end")&&<div className="inbox-detail">
        <div className="inbox-detail-actions" role="group" aria-label="Inbox item actions">
          <Button className="inbox-back" variant="ghost" size="sm" onClick={()=>navigate({...route,item:undefined})}>List</Button>
          {current&&<><Button variant="ghost" size="sm" disabled={busy} title="Keep it unread, and go on to the next unread (←)" onClick={keepUnread}>← Keep unread</Button><Button variant="ghost" size="sm" disabled={busy} title="Take it out of your inbox, and go on (Delete)" onClick={()=>removeItem(current)}>Remove</Button><Button variant="ghost" size="sm" disabled={busy} title="On to the next unread (→)" onClick={moveNext}>Next →</Button></>}
        </div>
        {current?<InboxThreadPane key={current.thread} ctx={ctx} id={current.thread}/>:<div className="inbox-end"><p>Nothing unread</p><Button variant="outline" size="sm" onClick={()=>{const first=rows.find(inboxItemUnread)??rows[0];if(first)navigate({...route,item:inboxItemId(first)})}}>Go again</Button></div>}
      </div>}
    </div>
  }}</ViewState></>
}
