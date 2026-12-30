import { useEffect, useRef } from "react"

/** What changed since the last delivered batch. `channels` holds "*" when an
 * event carried no channel. `reset` means refresh everything open. */
export type LiveBatch = {reset:boolean;channels:Set<string>;channelList:boolean;inbox:boolean;tasks:boolean}
type Listener = (batch:LiveBatch)=>void
type Session = {url:string;owner:object;end?:()=>void;source?:EventSource;failures:number;timer?:number}

const BURST_MS = 200
const HIDDEN_REFRESH_MS = 5*60*1000
const RESET_REOPEN_MS = 500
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
  const channel=typeof e.channelId==="string"&&e.channelId!==""?e.channelId:"*"
  queue(b=>{
    if(kind.startsWith("message.")||kind.startsWith("task."))b.channels.add(channel)
    if(kind.startsWith("task."))b.tasks=true
    if(kind==="inbox.changed")b.inbox=true
    if(kind.startsWith("channel."))b.channelList=true
  })
}
function clearSession(){
  const s=session
  if(!s)return
  session=null
  s.source?.close()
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
function attach(s:Session){
  if(session!==s)return
  s.timer=undefined
  const source=new EventSource(s.url)
  s.source=source
  source.addEventListener("open",()=>{if(session===s)s.failures=0})
  source.addEventListener("envelope",event=>{if(session===s)absorb((event as MessageEvent<string>).data)})
  source.addEventListener("reset",()=>{
    if(session!==s)return
    queue(b=>{b.reset=true})
    // The server ends the stream after a reset. Reopen without the expired cursor.
    source.close()
    s.source=undefined
    s.timer=window.setTimeout(()=>attach(s),RESET_REOPEN_MS)
  })
  source.addEventListener("error",()=>{
    if(session!==s||source.readyState!==EventSource.CLOSED)return
    // The browser only auto-retries while CONNECTING. A closed source means the
    // server refused the request, so check why before retrying.
    source.close()
    s.source=undefined
    void probe(s)
  })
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
  s.failures+=1
  const delay=Math.min(MAX_BACKOFF_MS,1000*2**Math.min(s.failures,5))+Math.random()*500
  s.timer=window.setTimeout(()=>attach(s),delay)
}

/** Opens one event stream for a workspace. A later call for another workspace
 * or owner replaces it. Closing is by owner, so an unmounting old view cannot
 * close the stream a new one just opened. */
function open(url:string,owner:object,end?:()=>void){
  if(session?.owner===owner&&session.url===url)return
  clearSession()
  const s:Session={url,owner,end,failures:0}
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
