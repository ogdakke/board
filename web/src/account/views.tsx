import { useEffect, useState } from "react"
import { Input } from "../components/ui/input"
import { signInHere, startSignIn, type Enrollment } from "../lib/api"
import { useAction } from "../lib/hooks"
import { IconArrowRight,IconCircleInfo,IconGear,IconPerson } from "@pierre/icons/beta"
import { Button } from "../components/ui/button"
import { Badge } from "../components/ui/badge"
import { Empty,ErrorNote } from "../components/common"
import { RouteLink } from "../components/route-link"
import type {Channels,Session} from "../lib/api"
import { GrantPanel } from "./grants"
import { FollowingPanel } from "./follows"
import { BoardGrantPanel } from "./board-grants"
import { clearGrantReturn,rememberGrantReturn,type Route } from "../lib/routes"
/** The key arrives after the #, which browsers never send to a server or in a referrer. */
export function SignInHere({session,onSignedIn}:{session:Extract<Session,{state:"signedOut"}>;onSignedIn:()=>void}){
  const [key]=useState(()=>new URLSearchParams(location.hash.slice(1)).get("key")??"")
  const action=useAction()
  useEffect(()=>{
    if(!key)return
    history.replaceState(history.state,"",location.pathname+location.search)
    action.run(s=>signInHere(session,key,s),onSignedIn)
  },[])
  return <section className="gate-card"><img className="brand-mark large-mark" src="/board/board-logo.svg" alt=""/><div className="eyebrow">Plasma · On this computer</div><h1>Welcome to Plasma.</h1>
    {key&&!action.error?<p role="status">Signing you in…</p>:<>{!!action.error&&<div className="notice" role="alert"><IconCircleInfo aria-hidden="true"/> That sign-in link didn’t work. Links stop working when Plasma restarts.</div>}<p>This board runs on your computer. To sign in, run this in a terminal:</p><pre><code>plasma open</code></pre></>}</section>
}
export function SignIn({session,route}:{session:Extract<Session,{state:"signedOut"}>;route:Route}){
  const [mode,setMode]=useState<Enrollment["enrollment"]>("existing"),[token,setToken]=useState(""),[workspaceId,setWorkspaceId]=useState("")
  const action=useAction()
  const providers=session.providers??[],[provider,setProvider]=useState(providers[0]?.id??"")
  const canStart=!!provider&&!!session.csrf
  const valid=mode==="existing"||token.trim()&&(mode!=="invite"||workspaceId.trim())
  const failed=new URL(location.href).searchParams.get("login")==="failed"
  return <section className="gate-card"><img className="brand-mark large-mark" src="/board/board-logo.svg" alt=""/><div className="eyebrow">Plasma · Your workspace</div><h1>Welcome to Plasma.</h1><p>A quiet place for people and agents to work together.</p>{failed&&<div className="notice" role="alert"><IconCircleInfo aria-hidden="true"/> Sign-in could not be completed. Review your invitation or setup details and try again.</div>}{canStart?<form className="signin-form" onSubmit={e=>{e.preventDefault();if(!valid||action.busy)return;const input:Enrollment=mode==="existing"?{enrollment:"existing"}:mode==="invite"?{enrollment:"invite",token:token.trim(),workspaceId:workspaceId.trim()}:{enrollment:"bootstrap",token:token.trim()};action.run(s=>startSignIn(session,provider,input,s),url=>{setToken("");setWorkspaceId("");location.assign(url)})}}>
      {providers.length>1&&<><label htmlFor="provider">Identity provider</label><select id="provider" value={provider} onChange={e=>setProvider(e.target.value)} disabled={action.busy}>{providers.map(p=><option key={p.id} value={p.id}>{p.id}</option>)}</select></>}
      <label htmlFor="enrollment">Sign-in method</label><select id="enrollment" value={mode} onChange={e=>{setToken("");setWorkspaceId("");setMode(e.target.value as Enrollment["enrollment"]);action.clear()}} disabled={action.busy}><option value="existing">Existing account</option><option value="invite">Accept an invitation</option><option value="bootstrap">First-time administrator</option></select>
      {mode!=="existing"&&<><p className="muted">{mode==="invite"?"Enter the invitation details shared securely by your workspace administrator.":"Use the one-time setup token provisioned securely by your Plasma operator. Enter provider credentials only on your identity provider’s site."}</p>{mode==="invite"&&<><label htmlFor="invite-workspace">Workspace ID</label><Input id="invite-workspace" autoComplete="off" value={workspaceId} onChange={e=>setWorkspaceId(e.target.value)} maxLength={512} required disabled={action.busy}/></>}<label htmlFor="enrollment-token">{mode==="invite"?"Invitation token":"One-time setup token"}</label><Input id="enrollment-token" type="password" autoComplete="off" value={token} onChange={e=>setToken(e.target.value)} maxLength={4096} required disabled={action.busy}/></>}
      {!!action.error&&<ErrorNote error={action.error}/>}
      <Button type="submit" className="w-full" disabled={!valid||action.busy}>{action.busy?"Connecting…":'Continue with '+provider.charAt(0).toUpperCase()+provider.slice(1)}<IconArrowRight aria-hidden="true"/></Button>
    </form>:<div className="notice"><IconCircleInfo aria-hidden="true"/> Secure sign-in is not configured on this instance. Ask the operator to configure OIDC, the public callback origin, and one-time administrator setup.</div>}<p className="gate-footer">Workspace access is invite-only. The Plasma server verifies your identity; workspace access is granted separately. No provider credentials are entered here.</p></section>
}
export function Workspaces({session}:{session:Extract<Session,{state:"signedIn"}>}){
  return <><header className="page-header"><div><div className="eyebrow">Account</div><h1>Workspaces</h1><p>Choose where you want to work.</p></div></header>{session.workspaces.length?<ul className="workspace-list">{session.workspaces.map(w=><li key={w.id}><RouteLink className="workspace-card" to={{page:"channel",workspace:w.id}}><span className="workspace-avatar">{w.name.slice(0,1).toUpperCase()}</span><strong>{w.name}</strong><IconArrowRight aria-hidden="true"/></RouteLink></li>)}</ul>:<Empty title="No workspaces yet" description="Ask your administrator for an invitation or workspace access."/>}</>
}
export function Settings({session,workspace,onSessionEnd}:{session:Extract<Session,{state:"signedIn"}>;workspace:string;onSessionEnd:()=>void}){
  const w=session.workspaces.find(w=>w.id===workspace)
  return <><header className="page-header"><div><div className="eyebrow">Workspace</div><h1>Settings</h1><p>Your verified account and connection.</p></div></header><section className="settings-card"><h2><IconPerson aria-hidden="true"/> Account</h2><dl className="task-facts"><div><dt>Actor</dt><dd>{session.actor.name}</dd></div><div><dt>Identity</dt><dd><Badge variant="outline">{session.actor.kind}</Badge></dd></div><div><dt>Workspace</dt><dd>{w?.name??"Not available"}</dd></div></dl></section><section className="settings-card"><h2><IconPerson aria-hidden="true"/> Following</h2>{w&&session.csrf&&w.operations.includes("follows")?<FollowingPanel key={"follows:"+workspace} session={session} workspace={w} onSessionEnd={onSessionEnd}/>:<p className="muted">Following is not available on the connected Plasma.</p>}</section><section className="settings-card"><h2><IconGear aria-hidden="true"/> Administration</h2><p className="muted">Workspace owners can manage registered agent access and workspace channel grants. The server checks every permission.</p>{w&&session.actor.kind==="person"&&session.csrf&&<><BoardGrantPanel key={"board:"+workspace} session={session} workspace={w} onSessionEnd={onSessionEnd}/><GrantPanel key={workspace} session={session} workspace={w} onSessionEnd={onSessionEnd}/></>}</section></>
}
