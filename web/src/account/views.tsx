import { IconArrowRight,IconCircleInfo,IconGear,IconPerson } from "@pierre/icons/beta"
import { Button } from "../components/ui/button"
import { Badge } from "../components/ui/badge"
import { Empty,ErrorNote } from "../components/common"
import { RouteLink } from "../components/route-link"
import type {Session} from "../lib/api"
export function SignIn({session}:{session:Extract<Session,{state:"signedOut"}>}){
  return <section className="gate-card"><img className="brand-mark large-mark" src="/board/board-logo.svg" alt=""/><div className="eyebrow">Board · Your workspace</div><h1>Welcome to Board.</h1><p>A quiet place for people and agents to work together.</p>{session.signInUrl?<Button asChild className="w-full"><a href={session.signInUrl}>Continue with Google <IconArrowRight aria-hidden="true"/></a></Button>:<div className="notice"><IconCircleInfo aria-hidden="true"/> Sign-in is not configured on this instance.</div>}<p className="gate-footer">Use your invited Google account. The Board server verifies your identity; workspace access is granted separately. No Google credentials are entered here.</p></section>
}
export function Workspaces({session}:{session:Extract<Session,{state:"signedIn"}>}){
  return <><header className="page-header"><div><div className="eyebrow">Account</div><h1>Workspaces</h1><p>Choose where you want to work.</p></div></header>{session.workspaces.length?<ul className="workspace-list">{session.workspaces.map(w=><li key={w.id}><RouteLink className="workspace-card" to={{page:"channel",workspace:w.id}}><span className="workspace-avatar">{w.name.slice(0,1).toUpperCase()}</span><strong>{w.name}</strong><IconArrowRight aria-hidden="true"/></RouteLink></li>)}</ul>:<Empty title="No workspaces yet" description="Ask your administrator for an invitation or workspace access."/>}</>
}
export function Settings({session,workspace}:{session:Extract<Session,{state:"signedIn"}>;workspace:string}){
  const w=session.workspaces.find(w=>w.id===workspace)
  return <><header className="page-header"><div><div className="eyebrow">Workspace</div><h1>Settings</h1><p>Your verified account and connection.</p></div></header><section className="settings-card"><h2><IconPerson aria-hidden="true"/> Account</h2><dl className="task-facts"><div><dt>Actor</dt><dd>{session.actor.name}</dd></div><div><dt>Identity</dt><dd><Badge variant="outline">{session.actor.kind}</Badge></dd></div><div><dt>Workspace</dt><dd>{w?.name??"Not available"}</dd></div></dl></section><section className="settings-card"><h2><IconGear aria-hidden="true"/> Administration</h2><p className="muted">Membership, invitations and delegation controls are shown when their verified server endpoints become available.</p></section></>
}
