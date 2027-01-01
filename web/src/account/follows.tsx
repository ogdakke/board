import {useEffect,useMemo,useState} from "react"
import {IconArrowsClockwise} from "@pierre/icons/beta"
import {Button} from "../components/ui/button"
import {ErrorNote,Time,ViewState} from "../components/common"
import {RouteLink} from "../components/route-link"
import {BoardApi,type FollowEntry,type FollowTarget,type Session,type Workspace} from "../lib/api"
import {useAction,useView} from "../lib/hooks"
import {useLiveListener} from "../lib/live"

const entryKey=(e:FollowEntry)=>e.thread?"thread:"+e.thread:"channel:"+(e.channel??"")
const entryTarget=(e:FollowEntry):FollowTarget=>e.thread?{thread:e.thread}:{channel:e.channel??""}

export function FollowingPanel({session,workspace,onSessionEnd}:{session:Extract<Session,{state:"signedIn"}>;workspace:Workspace;onSessionEnd:()=>void}){
  const api=useMemo(()=>new BoardApi(workspace,session.csrf),[workspace,session.csrf])
  const {view,reload,refresh,epoch}=useView("follows|"+workspace.id,s=>api.follows(s),onSessionEnd)
  useLiveListener(b=>{if(b.inbox||b.reset)refresh()})
  const [extra,setExtra]=useState<FollowEntry[]>([]),[older,setOlder]=useState<string|null|undefined>()
  const more=useAction(onSessionEnd)
  useEffect(()=>{setExtra([]);setOlder(undefined)},[epoch])
  const canUnfollow=api.canWrite("unfollow")
  const rows=view.kind==="value"?[...view.data.follows,...extra.filter(e=>!view.data.follows.some(x=>entryKey(x)===entryKey(e)))]:[]
  const next=older!==undefined?older:(view.kind==="value"?view.data.older:null)
  return <section className="grant-panel" aria-label="Following">
    <p className="muted">Channels and threads you follow. New activity in them reaches your inbox.</p>
    <ViewState view={view} retry={reload}>{()=>rows.length?<ul className="follows-list">{rows.map(entry=><li key={entryKey(entry)}>
      {entry.thread?<RouteLink className="follow-target" to={{page:"thread",workspace:workspace.id,root:entry.thread}} title={"Thread "+entry.thread}>Thread {entry.thread.slice(0,16)}{entry.thread.length>16?"…":""}</RouteLink>:<RouteLink className="follow-target" to={{page:"channel",workspace:workspace.id,path:(entry.channel??"").replace(/\/$/,"")}} title={entry.channel}>#{entry.channel}{entry.kind==="subtree"?" and below":""}</RouteLink>}
      <span className="follow-meta">{entry.kind==="subtree"?"Channel and below":entry.kind==="thread"?"Thread":"Channel"}{entry.by?" · "+entry.by:""}{entry.at?<> · <Time value={entry.at}/></>:null}</span>
      {canUnfollow&&<UnfollowButton api={api} entry={entry} onDone={refresh} onSessionEnd={onSessionEnd}/>}
    </li>)}</ul>:<p className="muted">You do not follow any channels or threads yet. Use the bell on a channel or thread.</p>}</ViewState>
    {!!more.error&&<ErrorNote error={more.error} retry={()=>next&&more.run(s=>api.follows(s,next),r=>{setExtra(e=>[...e,...r.follows]);setOlder(r.older)})}/>}
    {next&&<Button type="button" variant="outline" disabled={more.busy} onClick={()=>more.run(s=>api.follows(s,next),r=>{setExtra(e=>[...e,...r.follows.filter(n=>!e.some(x=>entryKey(x)===entryKey(n)))]);setOlder(r.older)})}><IconArrowsClockwise aria-hidden="true"/>{more.busy?"Loading…":"Load more follows"}</Button>}
    <Button type="button" variant="outline" onClick={reload}><IconArrowsClockwise aria-hidden="true"/> Refresh follows</Button>
  </section>
}

function UnfollowButton({api,entry,onDone,onSessionEnd}:{api:BoardApi;entry:FollowEntry;onDone:()=>void;onSessionEnd:()=>void}){
  const action=useAction(onSessionEnd)
  const label=entry.thread?"thread":"#"+entry.channel
  return <><Button type="button" variant="outline" size="sm" disabled={action.busy} onClick={()=>action.run(s=>api.follow(s,entryTarget(entry),false),onDone)}>{action.busy?"Unfollowing…":"Unfollow "+label}</Button>{!!action.error&&<ErrorNote error={action.error}/>}</>
}
