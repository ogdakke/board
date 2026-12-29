import {useEffect,useState,type ReactNode} from "react"
import type {BoardApi,MentionActor} from "../lib/api"
// Exact ID lookups perform only authorized channel-scoped reads. Unknown or
// revoked actors remain literal text; no fabricated name or guessed handle.
const pattern=/@\[([a-zA-Z0-9._:-]{1,256})\]/g
export function useMentionLabels(text:string,api?:BoardApi,channel?:string){
  const [stored,setStored]=useState<{key:string;labels:Map<string,MentionActor>}>({key:"",labels:new Map()})
  const key=api?.workspace.id+"|"+channel+"|"+text
  useEffect(()=>{if(!api?.can("actors")||!channel)return;const plain=text.replace(/```[\s\S]*?```|`[^`\n]*`/g,""),ids=[...new Set([...plain.matchAll(pattern)].map(m=>m[1]))].slice(0,8);if(!ids.length)return;const c=new AbortController();Promise.all(ids.map(async id=>{try{return (await api.actors(c.signal,channel,"",id)).find(a=>a.id===id)}catch{return undefined}})).then(rows=>{if(!c.signal.aborted)setStored({key,labels:new Map(rows.filter((a):a is MentionActor=>!!a).map(a=>[a.id,a]))})});return()=>c.abort()},[key,api,channel,text])
  return stored.key===key?stored.labels:undefined
}
export function renderMentionText(text:string,labels?:Map<string,MentionActor>):ReactNode {if(!labels?.size)return text;const parts:ReactNode[]=[];let end=0;for(const m of text.matchAll(pattern)){const index=m.index??0;parts.push(text.slice(end,index));const a=labels.get(m[1]);parts.push(a?<span className="message-mention" key={index} title={"@"+a.handle}>@{a.name}</span>:m[0]);end=index+m[0].length}parts.push(text.slice(end));return parts}
