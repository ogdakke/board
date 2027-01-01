import {useEffect,useState} from "react"
import {ApiError,type BoardApi,type TypingEntry} from "../lib/api"

const SUCCESS_DELAY_MS=150
const MIN_BACKOFF_MS=1000
const MAX_BACKOFF_MS=30000

type Subscription={
  api:BoardApi
  channel:string
  root:string
  actorId:string
  set:(entries:TypingEntry[])=>void
  after?:string
}
type PollSession={
  subs:Map<number,Subscription>
  active:number|null
  controller:AbortController|null
  timer:number|undefined
  failures:number
  nextAt:number
  onVisibility:()=>void
}

let nextId=0
let session:PollSession|null=null

function clearTimer(s:PollSession){
  if(s.timer!==undefined){window.clearTimeout(s.timer);s.timer=undefined}
}
function abortRequest(s:PollSession){
  if(!s.controller)return
  const c=s.controller
  s.controller=null
  c.abort()
}
function backoffDelay(failures:number,retryAfterMs?:number){
  if(retryAfterMs!==undefined)return Math.min(24*60*60*1000,Math.max(MIN_BACKOFF_MS,retryAfterMs))
  const base=Math.min(MAX_BACKOFF_MS,MIN_BACKOFF_MS*2**Math.min(failures-1,5))
  return Math.min(MAX_BACKOFF_MS,base+Math.random()*Math.min(1000,base*0.25))
}
function kick(s:PollSession,delay?:number){
  if(s.active===null||s.timer!==undefined)return
  if(document.visibilityState==="hidden")return
  const wait=delay??Math.max(0,s.nextAt-Date.now())
  s.timer=window.setTimeout(()=>{s.timer=undefined;void poll(s)},wait)
}
async function poll(s:PollSession){
  if(s.active===null||s.controller)return
  if(document.visibilityState==="hidden")return
  const token=s.active
  const sub=s.subs.get(token)
  if(!sub)return
  const c=new AbortController()
  s.controller=c
  try{
    const page=await sub.api.typingList(c.signal,sub.channel,sub.after,15)
    if(c.signal.aborted||s.controller!==c||s.active!==token)return
    s.controller=null
    s.failures=0
    sub.after=page.cursor
    sub.set(page.typing.filter(e=>e.thread===sub.root&&e.actor.id!==sub.actorId))
    s.nextAt=Date.now()+SUCCESS_DELAY_MS
    kick(s,SUCCESS_DELAY_MS)
  }catch(e){
    if(s.controller===c)s.controller=null
    if(c.signal.aborted||s.active!==token)return
    if(e instanceof ApiError&&(e.kind==="unsupported"||e.kind==="signedOut"||e.kind==="denied"))return
    s.failures+=1
    const delay=backoffDelay(s.failures,e instanceof ApiError?e.retryAfterMs:undefined)
    s.nextAt=Date.now()+delay
    kick(s,delay)
  }
}
function stopSession(){
  const s=session
  if(!s)return
  session=null
  clearTimer(s)
  abortRequest(s)
  document.removeEventListener("visibilitychange",s.onVisibility)
}
function activate(s:PollSession,id:number){
  clearTimer(s)
  abortRequest(s)
  s.active=id
  s.failures=0
  s.nextAt=Date.now()
  const sub=s.subs.get(id)
  if(sub)sub.after=undefined
  kick(s,0)
}
function visibility(s:PollSession){
  if(document.visibilityState==="hidden"){
    clearTimer(s)
    abortRequest(s)
    return
  }
  if(s.active===null)return
  s.nextAt=Date.now()
  kick(s,0)
}
function subscribe(sub:Subscription){
  if(!session){
    const s:PollSession={subs:new Map(),active:null,controller:null,timer:undefined,failures:0,nextAt:0,onVisibility:()=>{}}
    s.onVisibility=()=>visibility(s)
    document.addEventListener("visibilitychange",s.onVisibility)
    session=s
  }
  const s=session
  const id=++nextId
  s.subs.set(id,sub)
  activate(s,id)
  return ()=>{
    const current=session
    if(!current||current!==s)return
    s.subs.delete(id)
    if(s.active!==id)return
    const remaining=[...s.subs.keys()]
    if(!remaining.length){stopSession();return}
    activate(s,remaining[remaining.length-1])
  }
}

/** Reads ephemeral presence for one open thread. One poll loop per browser tab:
 * a single hidden-aware snapshot request, 150 ms between successful responses,
 * and jittered 1-30 s exponential backoff (honouring Retry-After) on failures. */
export function useTyping(api:BoardApi,channel:string|undefined,root:string,actorId:string){
  const enabled=!!channel&&api.can("listTyping")
  const [entries,setEntries]=useState<TypingEntry[]>([])
  useEffect(()=>{
    setEntries([])
    if(!enabled||!channel||!root)return
    return subscribe({api,channel,root,actorId,set:setEntries})
  },[api,channel,root,actorId,enabled])
  return enabled?entries:[]
}

export function typingText(entries:TypingEntry[]):string{
  const name=(e:TypingEntry)=>e.actor.via?.name&&e.actor.name?e.actor.name+" via "+e.actor.via.name:e.actor.name||e.actor.handle||"Someone"
  if(entries.length===1){const e=entries[0];return e.status?name(e)+": "+e.status:name(e)+" is typing…"}
  if(entries.every(e=>e.status))return entries.map(e=>name(e)+": "+e.status).join(" · ")
  return entries.map(e=>name(e)).join(", ")+" are typing…"
}
