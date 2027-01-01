import { useEffect, useRef, useState } from "react"
import { ApiError, requiresReview } from "./api"
export type View<T> = {kind:"loading"}|{kind:"value";data:T}|{kind:"error";error:unknown}
type Stored<T> = {generation:string;epoch:number;view:View<T>}
/**
 * `reload` is a full load: the view shows loading and `epoch` advances.
 * `refresh` is quiet: the current value stays on screen and is replaced when
 * the newer response arrives. `accept` sets a value from a user action and
 * cancels any refresh still in flight, so an older response cannot replace it.
 * `epoch` changes only on full loads, so pagination state keyed on it survives
 * quiet refreshes.
 */
export function useView<T>(key:string,load:(signal:AbortSignal)=>Promise<T>,onSessionEnd?:()=>void){
  const [revision,setRevision]=useState(0)
  const [quiet,setQuiet]=useState(0)
  const generation=key+"|"+revision
  const [stored,setStored]=useState<Stored<T>>({generation,epoch:0,view:{kind:"loading"}})
  const controller=useRef<AbortController|null>(null)
  const loaded=useRef<string|null>(null)
  const waiterList=useRef<Array<()=>void>>([])
  const settle=()=>{const pending=waiterList.current;waiterList.current=[];for(const done of pending)done()}
  const loader=useRef(load);loader.current=load
  const end=useRef(onSessionEnd);end.current=onSessionEnd
  // Resolve refresh callers after the refreshed value has committed, so a
  // pending row can swap only when the view actually holds the landed message.
  useEffect(()=>{if(stored.view.kind!=="loading")settle()},[stored])
  useEffect(()=>()=>{settle()},[])
  useEffect(()=>{
    const full=loaded.current!==generation
    loaded.current=generation
    const c=new AbortController()
    controller.current?.abort()
    controller.current=c
    if(full)setStored(s=>({generation,epoch:s.epoch+1,view:{kind:"loading"}}))
    Promise.resolve().then(()=>loader.current(c.signal)).then(data=>{
      if(!c.signal.aborted)setStored(s=>({generation,epoch:s.epoch,view:{kind:"value",data}}))
    }).catch(error=>{
      if(c.signal.aborted)return
      if(error instanceof ApiError&&error.kind==="signedOut")end.current?.()
      // A quiet refresh that fails keeps the data already on screen.
      setStored(s=>!full&&s.generation===generation&&s.view.kind==="value"?s:{generation,epoch:s.epoch,view:{kind:"error",error}})
      settle()
    })
    return()=>c.abort()
  },[generation,quiet])
  const current=stored.generation===generation?stored:{generation,epoch:stored.epoch,view:{kind:"loading"} as View<T>}
  return {
    view:current.view,
    epoch:current.epoch,
    reload:()=>setRevision(v=>v+1),
    refresh:()=>{const done=new Promise<void>(resolve=>{waiterList.current.push(resolve)});setQuiet(v=>v+1);return done},
    accept:(data:T)=>{controller.current?.abort();setStored(s=>({generation,epoch:s.epoch,view:{kind:"value",data}}));settle()},
  }
}
/** After an action whose result is unknown or superseded, read the current state now.
 * Nothing is sent again: the person keeps what they typed and decides what to do next. */
export function useReconcile(error:unknown,reread:()=>void){
  const latest=useRef(reread);latest.current=reread
  useEffect(()=>{if(requiresReview(error))latest.current()},[error])
}
export function useAction(onSessionEnd?:()=>void, keepOnUnmount=false){
  const active=useRef<AbortController|null>(null)
  const [busy,setBusy]=useState(false),[error,setError]=useState<unknown>(null)
  useEffect(()=>()=>{if(!keepOnUnmount)active.current?.abort()},[keepOnUnmount])
  async function run<T>(fn:(signal:AbortSignal)=>Promise<T>,success:(data:T)=>void){
    if(active.current)return
    const c=new AbortController();active.current=c;setBusy(true);setError(null)
    try{const data=await fn(c.signal);if(!c.signal.aborted)success(data)}
    catch(e){if(!c.signal.aborted){if(e instanceof ApiError&&e.kind==="signedOut")onSessionEnd?.();setError(e)}}
    finally{if(!c.signal.aborted)setBusy(false);if(active.current===c)active.current=null}
  }
  return {busy,error,run,clear:()=>setError(null)}
}
