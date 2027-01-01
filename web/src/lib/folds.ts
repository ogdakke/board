import { useSyncExternalStore } from "react"
// Groups and channel thread lists folded in this browser, kept per workspace.
const key=(workspace:string)=>`board.folded:${workspace}`
const listeners=new Set<()=>void>()
const lists=new Map<string,readonly string[]>()
function folded(workspace:string):readonly string[]{
  let list=lists.get(workspace)
  if(!list){
    list=[]
    try{const kept:unknown=JSON.parse(localStorage.getItem(key(workspace))??"null");if(Array.isArray(kept))list=kept.filter((one):one is string=>typeof one==="string")}catch{}
    lists.set(workspace,list)
  }
  return list
}
export function fold(workspace:string,paths:readonly string[],on:boolean){
  const rest=folded(workspace).filter(one=>!paths.includes(one))
  const next=on?[...rest,...paths]:rest
  lists.set(workspace,next)
  try{localStorage.setItem(key(workspace),JSON.stringify(next))}catch{}
  for(const listener of listeners)listener()
}
const subscribe=(listener:()=>void)=>{listeners.add(listener);return()=>{listeners.delete(listener)}}
export function useFolded(workspace:string):readonly string[]{return useSyncExternalStore(subscribe,()=>folded(workspace),()=>folded(workspace))}
