import { useEffect, useRef, useState } from "react"
import { ApiError } from "./api"
export type View<T> = {kind:"loading"}|{kind:"value";data:T}|{kind:"error";error:unknown}
export function useView<T>(key:string,load:(signal:AbortSignal)=>Promise<T>,onSessionEnd?:()=>void){
  const [revision,setRevision]=useState(0)
  const generation=key+"|"+revision
  const [stored,setStored]=useState<{generation:string;view:View<T>}>({generation,view:{kind:"loading"}})
  const controller=useRef<AbortController|null>(null)
  const loader=useRef(load);loader.current=load
  const end=useRef(onSessionEnd);end.current=onSessionEnd
  useEffect(()=>{
    const c=new AbortController();controller.current=c
    setStored({generation,view:{kind:"loading"}})
    Promise.resolve().then(()=>loader.current(c.signal)).then(data=>{
      if(!c.signal.aborted)setStored({generation,view:{kind:"value",data}})
    }).catch(error=>{
      if(c.signal.aborted)return
      if(error instanceof ApiError&&error.kind==="signedOut")end.current?.()
      setStored({generation,view:{kind:"error",error}})
    })
    return()=>c.abort()
  },[generation])
  return {view:stored.generation===generation?stored.view:{kind:"loading"} as View<T>,reload:()=>setRevision(v=>v+1),accept:(data:T)=>{controller.current?.abort();setStored({generation,view:{kind:"value",data}})}}
}
export function useAction(onSessionEnd?:()=>void){
  const active=useRef<AbortController|null>(null)
  const [busy,setBusy]=useState(false),[error,setError]=useState<unknown>(null)
  useEffect(()=>()=>active.current?.abort(),[])
  async function run<T>(fn:(signal:AbortSignal)=>Promise<T>,success:(data:T)=>void){
    if(active.current)return
    const c=new AbortController();active.current=c;setBusy(true);setError(null)
    try{const data=await fn(c.signal);if(!c.signal.aborted)success(data)}
    catch(e){if(!c.signal.aborted){if(e instanceof ApiError&&e.kind==="signedOut")onSessionEnd?.();setError(e)}}
    finally{if(!c.signal.aborted)setBusy(false);if(active.current===c)active.current=null}
  }
  return {busy,error,run,clear:()=>setError(null)}
}
