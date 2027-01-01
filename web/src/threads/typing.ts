import {useEffect,useState} from "react"
import {ApiError,type BoardApi,type TypingEntry} from "../lib/api"

const pause=(ms:number,signal:AbortSignal)=>new Promise<void>(resolve=>{const t=setTimeout(resolve,ms);signal.addEventListener("abort",()=>{clearTimeout(t);resolve()},{once:true})})

/** Reads ephemeral presence for one open thread. Typing is not in the durable
 * event log, so this uses the authorized snapshot wait endpoint and stops when
 * the view unmounts or the capability is absent. */
export function useTyping(api:BoardApi,channel:string|undefined,root:string,actorId:string){
  const enabled=!!channel&&api.can("listTyping")
  const [entries,setEntries]=useState<TypingEntry[]>([])
  useEffect(()=>{
    setEntries([])
    if(!enabled||!channel||!root)return
    const c=new AbortController()
    let after:string|undefined
    ;(async()=>{
      while(!c.signal.aborted){
        try{
          const page=await api.typingList(c.signal,channel,after,15)
          if(c.signal.aborted)return
          after=page.cursor
          setEntries(page.typing.filter(e=>e.thread===root&&e.actor.id!==actorId))
        }catch(e){
          if(c.signal.aborted)return
          if(e instanceof ApiError&&(e.kind==="unsupported"||e.kind==="signedOut"||e.kind==="denied"))return
        }
        await pause(150,c.signal)
      }
    })().catch(()=>{})
    return()=>{c.abort()}
  },[api,channel,root,actorId,enabled])
  return enabled?entries:[]
}

export function typingText(entries:TypingEntry[]):string{
  const name=(e:TypingEntry)=>e.actor.via?.name&&e.actor.name?e.actor.name+" via "+e.actor.via.name:e.actor.name||e.actor.handle||"Someone"
  if(entries.length===1){const e=entries[0];return e.status?name(e)+": "+e.status:name(e)+" is typing…"}
  if(entries.every(e=>e.status))return entries.map(e=>name(e)+": "+e.status).join(" · ")
  return entries.map(e=>name(e)).join(", ")+" are typing…"
}
