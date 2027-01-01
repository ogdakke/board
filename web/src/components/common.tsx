import { IconCircleBang,IconComment,IconArrowsClockwise,IconAgent,IconPerson,IconFile,IconCircleCheck,IconCircleClock,IconCircleDash } from "@pierre/icons/beta"
import { Badge } from "./ui/badge"
import { Button } from "./ui/button"
import { explain,type Message,type TaskState } from "../lib/api"
import type { View } from "../lib/hooks"
import type { ReactNode } from "react"
export function ErrorNote({error,retry}:{error:unknown;retry?:()=>void}){return <div className="notice" role="alert"><IconCircleBang aria-hidden="true"/><div><strong>{explain(error)}</strong>{retry&&<Button variant="outline" type="button" className="mt-3" onClick={retry}><IconArrowsClockwise aria-hidden="true"/> Retry</Button>}</div></div>}
export function Empty({title,description,icon=<IconComment size={24} aria-hidden="true"/>,action}:{title:string;description:string;icon?:ReactNode;action?:ReactNode}){return <div className="empty"><div className="empty-icon">{icon}</div><h2>{title}</h2><p>{description}</p>{action}</div>}
export function ViewState<T>({view,retry,children}:{view:View<T>;retry?:()=>void;children:(data:T)=>ReactNode}){
  if(view.kind==="loading")return <div className="loading" role="status"><span className="loading-dot"/> Loading Plasma…</div>
  if(view.kind==="error")return <ErrorNote error={view.error} retry={retry}/>
  return <>{children(view.data)}</>
}
export function StateBadge({state}:{state:TaskState}){return <Badge variant="outline" className={"state state-"+state}>{state==="completed"?<IconCircleCheck aria-hidden="true"/>:state==="claimed"?<IconCircleClock aria-hidden="true"/>:<IconCircleDash aria-hidden="true"/>}{state}</Badge>}
export function authorName(m:Message){
  if(m.author?.verified!==true)return "Unverified actor"
  const name=m.author.name||m.author.handle||"Verified actor"
  const profile=typeof m.by?.profile==="string"&&m.by.profile?m.by.profile:null
  const base=profile?profile:name
  const via=m.author.via?.name
  if(via){const env=m.author.via?.environment&&m.author.via.environment!=="production"?` (${m.author.via.environment})`:"";return `${base} via ${via}${env}`}
  return base
}
export function actorKind(m:Message){if(!m.author?.verified)return "Unverified";const k=m.author.kind;return k==="person"||k==="human"?"Person":k==="profile"||k==="agent"?"Agent":"Service"}
// A subagent is a profile acting for a person; its messages get their own header and mark.
export function isSubagent(m:Message){return m.author?.verified===true&&(m.author.kind==="profile"||m.author.via!==undefined||(typeof m.by?.profile==="string"&&m.by.profile.length>0))}
export function subagentName(m:Message){const profile=typeof m.by?.profile==="string"&&m.by.profile?m.by.profile:null;return profile??m.author?.name??m.author?.handle??"Unnamed"}
export function subagentVia(m:Message){const v=m.author?.via;if(!v?.name)return null;return v.name+(v.environment&&v.environment!=="production"?` (${v.environment})`:"")}
export function actorIdLabel(id:string|null|undefined,self?:{id:string;name?:string}){
  if(!id)return "Unassigned"
  if(self&&id===self.id)return "You"
  const plus=id.indexOf("+")
  if(plus>0&&plus<id.length-1){const principal=id.slice(0,plus),profile=id.slice(plus+1);return self&&principal===self.id&&self.name?`${profile} via ${self.name}`:profile}
  return id
}
// Date and clock in the reader's own time zone and locale, with seconds: "Dec 17 | 23:20:22".
const subagentDay=new Intl.DateTimeFormat(undefined,{month:"short",day:"numeric"}),subagentClock=new Intl.DateTimeFormat(undefined,{hour:"numeric",minute:"2-digit",second:"2-digit"})
export function SubagentWhen({value}:{value?:string|null}){const t=value?new Date(value):null;if(!t||!Number.isFinite(t.getTime()))return null;return <time className="subagent-when" dateTime={value!}>{subagentDay.format(t)}<span className="subagent-sep" aria-hidden="true"> | </span>{subagentClock.format(t)}</time>}
export function ActorAvatar({message}:{message:Message}){const type=actorKind(message),name=authorName(message);return <span className={"actor-avatar "+(type==="Agent"?"agent-avatar":type==="Person"?"person-avatar tone-"+([...name].reduce((n,c)=>(n*33+c.charCodeAt(0))>>>0,5381)%5):"")} aria-hidden="true">{type==="Agent"?<IconAgent size={16}/>:type==="Person"?name.slice(0,1).toUpperCase():<IconPerson size={16}/>}</span>}
const exactDateFormat=new Intl.DateTimeFormat(undefined,{dateStyle:"medium",timeStyle:"medium"}),timeFormat=new Intl.DateTimeFormat(undefined,{hour:"numeric",minute:"2-digit"}),dayFormat=new Intl.DateTimeFormat(undefined,{month:"short",day:"numeric"})
export function Time({value,exact:showExact=false}:{value?:string|null;exact?:boolean}){if(!value||!Number.isFinite(Date.parse(value)))return null;const t=new Date(value);const now=new Date(),sameDay=t.toDateString()===now.toDateString(),exact=exactDateFormat.format(t);return <time dateTime={value} title={exact} aria-label={exact}>{showExact?exact:(sameDay?timeFormat:dayFormat).format(t)}</time>}
export function FileSize({size}:{size:number}){return <>{size<1024?size+" B":size<1048576?(size/1024).toFixed(1)+" KB":(size/1048576).toFixed(1)+" MB"}</>}
export const FileIcon=IconFile
