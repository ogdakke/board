import { useEffect, useRef } from "react"

/** What changed since the last delivered batch. `channels` holds "*" when an
 * event carried no channel. `reset` means refresh everything open. */
export type LiveBatch = {reset:boolean;channels:Set<string>;channelList:boolean;inbox:boolean;tasks:boolean}
type Listener = (batch:LiveBatch)=>void
type Session = {
  url:string
  owner:object
  end?:()=>void
  source?:EventSource
  failures:number
  timer?:number
  /** The stream has opened at least once. */
  opened:boolean
  /** The next reconnect cannot resume, so everything must be refreshed. */
  needFull:boolean
  /** A connection or probe failed since the last successful open. */
  failed:boolean
  /** A reset arrived; refresh once the browser has reopened the stream. */
  resetNext:boolean
  /** Last-Event-ID the browser holds for this connection chain; empty when none. */
  cursor:string
}

const BURST_MS = 200
const HIDDEN_REFRESH_MS = 5*60*1000
const MAX_BACKOFF_MS = 30000

const listeners = new Set<Listener>()
let session: Session | null = null
let pending: LiveBatch | null = null
let burst: number | undefined
let hiddenAt: number | null = null

const empty = ():LiveBatch => ({reset:false,channels:new Set(),channelList:false,inbox:false,tasks:false})

function queue(change:(batch:LiveBatch)=>void){
  if(!pending)pending=empty()
  change(pending)
  if(burst===undefined)burst=window.setTimeout(flush,BURST_MS)
}
function flush(){
  burst=undefined
  const batch=pending
  pending=null
  if(!batch)return
  for(const listener of [...listeners]){
    try{listener(batch)}catch{}
  }
}
function absorb(raw:string){
  let event:unknown
  try{event=JSON.parse(raw)}catch{return}
  if(!event||typeof event!=="object")return
  const e=event as Record<string,unknown>
  const kind=typeof e.kind==="string"?e.kind:""
  queue(b=>{
    // A channelId is an opaque policy target, not its path. One workspace
    // stream serves the single open channel/thread view, so any message or
    // task event in this workspace refreshes it; the refetch reauthorizes.
    if(kind.startsWith("message.")||kind.startsWith("task."))b.channels.add("*")
    // A deleted message can leave the inbox, so the inbox must be read again.
    if(kind==="message.deleted")b.inbox=true
    if(kind.startsWith("task."))b.tasks=true
    if(kind==="inbox.changed")b.inbox=true
    if(kind.startsWith("channel."))b.channelList=true
  })
}
function stopSource(s:Session){
  s.source?.close()
  s.source=undefined
}
function clearSession(){
  const s=session
  if(!s)return
  session=null
  stopSource(s)
  if(s.timer!==undefined)clearTimeout(s.timer)
  document.removeEventListener("visibilitychange",onVisibility)
  if(burst!==undefined){clearTimeout(burst);burst=undefined}
  pending=null
}
function onVisibility(){
  if(document.visibilityState==="hidden"){hiddenAt=Date.now();return}
  const since=hiddenAt
  hiddenAt=null
  if(since!==null&&Date.now()-since>=HIDDEN_REFRESH_MS)queue(b=>{b.reset=true})
}
/** Starts a fresh connection. A new EventSource cannot send Last-Event-ID, so
 * every reconnect after the first one must refresh everything. */
function attach(s:Session){
  if(session!==s)return
  s.timer=undefined
  if(s.opened)s.needFull=true
  s.cursor=""
  const source=new EventSource(s.url)
  s.source=source
  // MessageEvent.lastEventId is the browser's buffer at dispatch time.
  const track=(event:Event)=>{const id=(event as MessageEvent<string>).lastEventId;if(id)s.cursor=id}
  source.addEventListener("open",()=>{
    if(session!==s||s.source!==source)return
    s.failures=0
    const reconnect=s.opened,recovered=s.failed
    s.opened=true
    s.failed=false
    // The browser reconnects by itself with Last-Event-ID after a lifetime end or a
    // dropped connection, so no refresh is needed. Refresh when the cursor is gone,
    // or when an earlier handshake attempt failed before this first open.
    if(recovered||(reconnect&&(s.needFull||s.resetNext||s.cursor==="")))queue(b=>{b.reset=true})
    s.needFull=false
    s.resetNext=false
  })
  source.addEventListener("envelope",event=>{track(event);if(session===s&&s.source===source)absorb((event as MessageEvent<string>).data)})
  source.addEventListener("reset",event=>{
    track(event)
    if(session!==s||s.source!==source)return
    // Do not close: the server ends this stream and the browser reconnects from the
    // fresh cursor. The refresh waits for that open, so it reads state after the reopen.
    s.resetNext=true
  })
  source.addEventListener("closed",event=>{
    track(event)
    if(session!==s||s.source!==source)return
    const reason=readReason((event as MessageEvent<string>).data)
    stopSource(s)
    if(reason==="session_ended"){
      clearSession()
      s.end?.()
      return
    }
    if(reason==="access_lost"){
      // Access is gone for good. Refresh so the views show that, and stop.
      queue(b=>{b.reset=true})
      clearSession()
      return
    }
    // unavailable, or anything the server adds later: back off, then reconnect.
    schedule(s)
  })
  source.addEventListener("error",()=>{
    if(session!==s||s.source!==source)return
    s.failed=true
    if(source.readyState!==EventSource.CLOSED)return
    // The browser only auto-retries while CONNECTING. A closed source means the
    // server refused the request, so check why before retrying.
    stopSource(s)
    void probe(s)
  })
}
function readReason(data:string):string{
  try{const v=JSON.parse(data) as {reason?:unknown};return typeof v.reason==="string"?v.reason:""}catch{return ""}
}
function schedule(s:Session){
  s.failed=true
  s.failures+=1
  const delay=Math.min(MAX_BACKOFF_MS,1000*2**Math.min(s.failures,5))+Math.random()*500
  s.timer=window.setTimeout(()=>attach(s),delay)
}
async function probe(s:Session){
  const c=new AbortController()
  let status=0
  try{
    const r=await fetch(s.url,{credentials:"same-origin",cache:"no-store",headers:{Accept:"text/event-stream"},signal:c.signal})
    status=r.status
  }catch{status=0}
  c.abort()
  if(session!==s)return
  if(status===404){clearSession();return}
  if(status===401){const end=s.end;clearSession();end?.();return}
  if(status===403){queue(b=>{b.reset=true});clearSession();return}
  schedule(s)
}

/** Opens one event stream for a workspace. A later call for another workspace
 * or owner replaces it. Closing is by owner, so an unmounting old view cannot
 * close the stream a new one just opened. */
function open(url:string,owner:object,end?:()=>void){
  if(session?.owner===owner&&session.url===url)return
  clearSession()
  const s:Session={url,owner,end,failures:0,opened:false,needFull:false,failed:false,resetNext:false,cursor:""}
  session=s
  document.addEventListener("visibilitychange",onVisibility)
  attach(s)
}
function close(owner:object){if(session?.owner===owner)clearSession()}

/** Keeps the workspace stream open while the caller is mounted. */
export function useLiveStream(apiBase:string|undefined,onSessionEnd?:()=>void){
  const end=useRef(onSessionEnd);end.current=onSessionEnd
  useEffect(()=>{
    if(!apiBase)return
    const owner={}
    open(apiBase+"/events/stream",owner,()=>end.current?.())
    return()=>close(owner)
  },[apiBase])
}

/** Calls `fn` with each delivered batch while the caller is mounted. */
export function useLiveListener(fn:Listener){
  const ref=useRef(fn);ref.current=fn
  useEffect(()=>{
    const listener:Listener=batch=>ref.current(batch)
    listeners.add(listener)
    return()=>{listeners.delete(listener)}
  },[])
}

/** True when a batch may affect the thread list of this channel. */
export function touches(batch:LiveBatch,channel:string|undefined):boolean{
  if(batch.reset)return true
  if(!channel)return false
  return batch.channels.has("*")||batch.channels.has(channel)
}
