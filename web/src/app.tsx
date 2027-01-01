import { useEffect,useMemo,useState,useRef,useCallback } from "react"
import { IconInbox,IconHash,IconMagnifyingGlass,IconListCheck,IconGear,IconSidebarLeft,IconArrowLeft,IconArrowRight,IconArrowsClockwise,IconCircleInfo,IconCheck,IconPerson,IconPlus,IconCircleClock } from "@pierre/icons/beta"
import { IconEllipsis } from "@pierre/icons"
import { BoardApi,ApiError,getSession,signOut,signsInHere,type Session,type Workspace,type Channels,type Summary } from "./lib/api"
import { clearGrantReturn,consumeGrantReturn,href,navigate,useRoute,type Route } from "./lib/routes"
import { clearDrafts,syncDraftActor } from "./lib/drafts"
import { fold,useFolded } from "./lib/folds"
import { held,nest,type Group } from "./lib/nest"
import { useAction,useView } from "./lib/hooks"
import { useLiveListener,useLiveStream } from "./lib/live"
import { useTheme,type Theme } from "./lib/theme"
import { Button,buttonVariants } from "./components/ui/button"
import { Popover } from "@base-ui/react/popover"
import { Menu } from "@base-ui/react/menu"
import { Tooltip } from "@base-ui/react/tooltip"
import { Separator } from "./components/ui/separator"
import { RouteLink } from "./components/route-link"
import { Jump,useJump,JUMP_KEYS } from "./components/jump"
import { Empty,ErrorNote } from "./components/common"
import { SignIn,SignInHere,Workspaces,Settings } from "./account/views"
import { ChannelView,ChannelCreator,ThreadView,SearchView,InboxView,ActivityView,titleOf,type Context } from "./threads/views"
import { TasksView,TaskView } from "./tasks/views"
type SignedIn=Extract<Session,{state:"signedIn"}>
type ThemeControl={theme:Theme;setTheme:(v:Theme)=>void;dark:boolean}
const primaryPage=(route:Route)=>route.page==="thread"?"channel":route.page==="task"?"tasks":route.page
const primary=[
  {page:"inbox" as const,label:"Inbox",icon:IconInbox,op:"inboxItems"},
  {page:"activity" as const,label:"Activity",icon:IconCircleClock,op:"channels"},
  {page:"channel" as const,label:"Channels",icon:IconHash,op:"channels"},
  {page:"tasks" as const,label:"Tasks",icon:IconListCheck,op:"tasks"},
  {page:"search" as const,label:"Search",icon:IconMagnifyingGlass,op:"searchThreads"},
]
function Mode({theme,setTheme}:ThemeControl){return <label className="theme-control"><span>Appearance</span><select aria-label="Appearance" value={theme} onChange={e=>setTheme(e.target.value as Theme)}><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></label>}
function Brand(){return <RouteLink to={{page:"workspaces"}} className="brand" aria-label="Plasma workspaces"><img className="brand-mark" src="/board/board-logo.svg" alt=""/><span className="brand-text">plasma</span></RouteLink>}
function WorkspaceSelect({session,current}:{session:SignedIn;current?:Workspace}){
  return <label className="workspace-select"><span className="sr-only">Choose workspace</span><select aria-label="Choose workspace" value={current?.id??""} onChange={e=>navigate(e.target.value?{page:"channel",workspace:e.target.value}:{page:"workspaces"})}>
    <option value="">All workspaces</option>{session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}
  </select></label>
}
/** Shadcn sidebar-07 structure adapted to semantic navigation, actual
 * capability-driven entries, no template fake projects or user details. */
function Sidebar({session,workspace,route,channels,loadingChannels,channelError,loadMore,onReload,onCreateChannel,onJump,theme,collapsed,onSignOut,threads,unreadByChannel,unreadTotal}:{session:SignedIn;workspace?:Workspace;route:Route;channels:string[];loadingChannels:boolean;channelError:unknown;loadMore?:()=>void;onReload:()=>void;onCreateChannel?:(trigger:HTMLElement)=>void;onJump:(trigger:HTMLElement)=>void;theme:ThemeControl;collapsed:boolean;onSignOut:()=>void;threads:Summary[];unreadByChannel:ReadonlyMap<string,number>;unreadTotal:number}){
  const allowed=primary.filter(x=>workspace?.operations.includes(x.op))
  const [accountOpen,setAccountOpen]=useState(false)
  const folded=useFolded(workspace?.id??"")
  const byChannel=useMemo(()=>{
    const map=new Map<string,Summary[]>()
    for(const item of threads){
      const channel=item.message.channel
      const list=map.get(channel)
      if(list)list.push(item)
      else map.set(channel,[item])
    }
    for(const list of map.values())list.sort((a,b)=>Date.parse(b.last?.createdAt??b.message.createdAt??"")-Date.parse(a.last?.createdAt??a.message.createdAt??""))
    return map
  },[threads])
  const copy=(text:string)=>{void navigator.clipboard.writeText(text).catch(()=>{})}
  const group=(one:Group):React.ReactNode=>{
    const under=held(one)
    const shut=under.length>0&&folded.includes(one.path)
    const news=shut?under.reduce((sum,path)=>sum+(unreadByChannel.get(path)??0),0):0
    const activeChannel=route.page==="channel"||route.page==="thread"?route.path:undefined
    return <section key={one.path||"top"} className="nav-group">
      {under.length>0?<h2 className="nav-group-heading"><button type="button" className={"nav-group-name"+(news>0?" unread":"")} aria-expanded={!shut} data-here={(shut&&activeChannel&&under.includes(activeChannel))||undefined} title={one.path||undefined} onClick={()=>fold(workspace?.id??"",[one.path],!shut)}><span>{one.label||"Channels"}</span><span aria-hidden="true">{shut?"▸":"▾"}</span></button>{shut&&(news>0?<span className="nav-badge" title={`${news} unread in your inbox`}>{news}</span>:<span className="nav-count">{under.length}</span>)}</h2>:null}
      {!shut&&one.channels.map(path=>{
        const list=(byChannel.get(path)??[]).slice(0,5)
        const shutThreads=folded.includes("#"+path)
        const news=unreadByChannel.get(path)??0
        return <div key={path} className={"channel-node"}>
          <div className={"nav-item channel-item"+(route.path===path?" active":"")+(news>0?" unread":"")}>
            <RouteLink className="nav-item-main" title={path} to={{page:"channel",workspace:workspace!.id,path}} aria-current={route.path===path?"page":undefined}><IconHash aria-hidden="true"/><span>{path.slice(path.lastIndexOf("/")+1)}</span></RouteLink>
            {list.length>0&&<button type="button" className="channel-fold" aria-expanded={!shutThreads} aria-label={"Threads in "+path} title={shutThreads?"Show its threads":"Hide its threads"} onClick={()=>fold(workspace?.id??"",["#"+path],!shutThreads)}><span aria-hidden="true">{shutThreads?"▸":"▾"}</span></button>}
            {news>0&&<span className="nav-badge" title={`${news} unread in your inbox`}>{news}</span>}
            <Menu.Root><Menu.Trigger type="button" className="channel-more" aria-label={"Channel actions for "+path} title="Channel actions"><IconEllipsis size={14} aria-hidden="true"/></Menu.Trigger><Menu.Portal><Menu.Positioner side="bottom" align="end" sideOffset={4} className="message-menu-positioner"><Menu.Popup className="message-menu"><Menu.Item className="message-menu-item" onClick={()=>copy(path)}>Copy name</Menu.Item><Menu.Item className="message-menu-item" onClick={()=>copy("vb read "+path)}>Copy vb read command</Menu.Item></Menu.Popup></Menu.Positioner></Menu.Portal></Menu.Root>
          </div>
          {list.length>0&&!shutThreads&&<ul className="channel-threads">{list.map(item=>{const title=titleOf(item.message);return <li key={item.message.id}><RouteLink className="channel-thread-link" title={title} to={{page:"thread",workspace:workspace!.id,root:item.message.id}}>{title}</RouteLink></li>})}</ul>}
        </div>
      })}
      {!shut&&one.groups.map(group)}
    </section>
  }
  const tree=useMemo(()=>{
    const made=nest(channels)
    return made[0]?.path===""?made:[{path:"",label:"",channels:[],groups:[]},...made]
  },[channels])
  return <aside className={"sidebar "+(collapsed?"collapsed":"")} aria-label="Workspace sidebar"><div className="sidebar-top"><div className="sidebar-brand-row"><Brand/><button type="button" className="small-icon-button jump-trigger" aria-label="Go to a channel" title={"Go to a channel ("+JUMP_KEYS+")"} onClick={e=>onJump(e.currentTarget)}><IconMagnifyingGlass size={16} aria-hidden="true"/></button></div><WorkspaceSelect session={session} current={workspace}/></div>
    {workspace&&<nav aria-label="Workspace navigation" className="sidebar-nav"><div className="nav-section-label">Workspace</div>{allowed.map(x=><RouteLink key={x.page} to={{page:x.page,workspace:workspace.id}} aria-current={primaryPage(route)===x.page&&!(x.page==="channel"&&route.path)?"page":undefined} className={"nav-item "+(primaryPage(route)===x.page&&!(x.page==="channel"&&route.path)?"active":"")} title={x.label}><x.icon size={16} aria-hidden="true"/><span>{x.label}</span>{x.page==="inbox"&&unreadTotal>0&&<span className="nav-badge" aria-hidden="true" title={`${unreadTotal} unread`}>{unreadTotal}</span>}</RouteLink>)}
    <Separator className="nav-separator"/>{workspace.operations.includes("channels")&&<><div className="nav-section-label nav-heading"><span>Channels</span>{onCreateChannel&&<Tooltip.Root><Tooltip.Trigger type="button" className="small-icon-button channel-add" aria-label="Add channel" aria-haspopup="dialog" onClick={e=>onCreateChannel(e.currentTarget)}><IconPlus aria-hidden="true"/></Tooltip.Trigger><Tooltip.Portal><Tooltip.Positioner side="bottom" align="end" sideOffset={4} className="channel-tooltip-positioner"><Tooltip.Popup className="channel-tooltip">Add channel</Tooltip.Popup></Tooltip.Positioner></Tooltip.Portal></Tooltip.Root>}</div>{loadingChannels&&<p className="nav-message" role="status">Loading channels…</p>}{!!channelError&&<div className="nav-message">Channels unavailable. <button className="channel-retry" type="button" onClick={onReload}>Retry</button></div>}{!loadingChannels&&!channelError&&!channels.length&&<p className="nav-message">No channels yet</p>}
    <div className="channel-tree">{tree.map(one=>one.path===""?<div key="top" className="nav-top-group"><div className="nav-top-channels">{one.channels.map((path)=>{const list=(byChannel.get(path)??[]).slice(0,5);const shutThreads=folded.includes("#"+path);const news=unreadByChannel.get(path)??0;return <div key={path} className="channel-node"><div className={"nav-item channel-item"+(route.path===path?" active":"")+(news>0?" unread":"")}><RouteLink className="nav-item-main" title={path} to={{page:"channel",workspace:workspace.id,path}} aria-current={route.path===path?"page":undefined}><IconHash aria-hidden="true"/><span>{path.slice(path.lastIndexOf("/")+1)}</span></RouteLink>{list.length>0&&<button type="button" className="channel-fold" aria-expanded={!shutThreads} aria-label={"Threads in "+path} title={shutThreads?"Show its threads":"Hide its threads"} onClick={()=>fold(workspace.id,["#"+path],!shutThreads)}><span aria-hidden="true">{shutThreads?"▸":"▾"}</span></button>}{news>0&&<span className="nav-badge" title={`${news} unread in your inbox`}>{news}</span>}<Menu.Root><Menu.Trigger type="button" className="channel-more" aria-label={"Channel actions for "+path} title="Channel actions"><IconEllipsis size={14} aria-hidden="true"/></Menu.Trigger><Menu.Portal><Menu.Positioner side="bottom" align="end" sideOffset={4} className="message-menu-positioner"><Menu.Popup className="message-menu"><Menu.Item className="message-menu-item" onClick={()=>copy(path)}>Copy name</Menu.Item><Menu.Item className="message-menu-item" onClick={()=>copy("vb read "+path)}>Copy vb read command</Menu.Item></Menu.Popup></Menu.Positioner></Menu.Portal></Menu.Root></div>{list.length>0&&!shutThreads&&<ul className="channel-threads">{list.map(item=>{const title=titleOf(item.message);return <li key={item.message.id}><RouteLink className="channel-thread-link" title={title} to={{page:"thread",workspace:workspace.id,root:item.message.id}}>{title}</RouteLink></li>})}</ul>}</div>})}</div>{one.groups.map(one=>group(one))}</div>:group(one))}</div>{loadMore&&<Button variant="ghost" onClick={loadMore}>Load more channels</Button>}</>}
    </nav>}
    <div className="sidebar-footer"><Separator/><Popover.Root open={accountOpen} onOpenChange={setAccountOpen}><Popover.Trigger className="account-row account-trigger"><span className="account-avatar" aria-hidden="true">{session.actor.name.slice(0,1).toUpperCase()}</span><span className="account-label"><strong>{session.actor.name}</strong><small>Signed in</small></span><span className="account-dots" aria-hidden="true">···</span><span className="sr-only">Account menu</span></Popover.Trigger><Popover.Portal><Popover.Positioner side="top" align="start" sideOffset={7} collisionPadding={8} className="account-positioner"><Popover.Popup className="account-popup" aria-label="Account settings"><div className="account-popup-heading">{session.actor.name}</div>{workspace&&<RouteLink className={"nav-item "+(route.page==="settings"?"active":"")} to={{page:"settings",workspace:workspace.id}} onClick={()=>setAccountOpen(false)}><IconGear size={16} aria-hidden="true"/><span>Settings</span></RouteLink>}<Mode {...theme}/>{session.signOutUrl&&session.csrf&&<Button variant="ghost" type="button" onClick={onSignOut}>Sign out</Button>}</Popover.Popup></Popover.Positioner></Popover.Portal></Popover.Root></div>
  </aside>
}
function MobileNav({workspace,route}:{workspace:Workspace;route:Route}){const available=primary.filter(x=>workspace.operations.includes(x.op));return <nav className="mobile-nav" aria-label="Primary navigation">{available.map(x=><RouteLink key={x.page} className={"mobile-nav-item "+(primaryPage(route)===x.page?"active":"")} to={{page:x.page,workspace:workspace.id}} aria-current={primaryPage(route)===x.page?"page":undefined}><x.icon size={16} aria-hidden="true"/><span>{x.label}</span></RouteLink>)}<RouteLink className={"mobile-nav-item "+(route.page==="settings"?"active":"")} to={{page:"settings",workspace:workspace.id}} aria-current={route.page==="settings"?"page":undefined}><IconGear aria-hidden="true"/><span>Settings</span></RouteLink></nav>}
function WorkspaceShell({session,workspace,route,theme,onSessionEnd}:{session:SignedIn;workspace:Workspace;route:Route;theme:ThemeControl;onSessionEnd:()=>void}){
  const api=useMemo(()=>new BoardApi(workspace,session.csrf),[workspace,session.csrf])
  const chan=useView("channels",s=>api.can("channels")?api.channels(s):Promise.resolve({channels:[],next:null}),onSessionEnd)
  const sidebarThreads=useView("sidebar-threads",s=>api.can("threads")?api.threads(s,{}):Promise.resolve({threads:[],older:null}),onSessionEnd)
  const sidebarInbox=useView("sidebar-inbox",s=>api.can("inboxItems")?api.inbox(s,"unread"):Promise.resolve({items:[],unread:0,older:null}),onSessionEnd)
  useLiveListener(b=>{if(b.channelList||b.channels.has("*"))sidebarThreads.refresh();if(b.inbox)sidebarInbox.refresh()})
  const [extra,setExtra]=useState<Channels["channels"]>([]),[next,setNext]=useState<string|null|undefined>()
  const pagination=useAction(onSessionEnd)
  // A cursor issued by an older process is invalid after the upgrade. Re-read
  // the first channel page instead of retrying the same stale cursor forever.
  useEffect(()=>{
    if(pagination.error instanceof ApiError&&pagination.error.code==="invalid_cursor"){
      pagination.clear()
      chan.reload()
    }
  },[pagination.error])
  const signout=useAction(onSessionEnd)
  // One stream per open workspace. Remounting on workspace change or sign-out closes it.
  useLiveStream(workspace.apiBase,onSessionEnd)
  useLiveListener(b=>{if(b.channelList||b.reset)chan.refresh()})
  const [collapsed,setCollapsed]=useState(false)
  const [creatingChannel,setCreatingChannel]=useState(false)
  const channelCreatorTrigger=useRef<HTMLElement|null>(null)
  const [detailContext,setDetailContext]=useState<{root:string;channel:string}>()
  const onDetailChannel=useCallback((root:string,channel:string)=>setDetailContext(v=>v?.root===root&&v.channel===channel?v:{root,channel}),[])
  const actualChannel=route.page==="thread"&&route.root===detailContext?.root?detailContext?.channel:undefined
  const navRoute=actualChannel?{...route,path:actualChannel}:route
  const drawer=useRef<HTMLDialogElement>(null),drawerTrigger=useRef<HTMLButtonElement>(null),drawerRouteClose=useRef(false)
  const jump=useJump()
  const [jumpLoading,setJumpLoading]=useState(false)
  const channels=chan.view.kind==="value"?[...new Set([...chan.view.data.channels,...extra].map(c=>c.path))]:[]
  const more=chan.view.kind==="value"?(next===undefined?chan.view.data.next:next):undefined
  const sidebarThreadList=sidebarThreads.view.kind==="value"?sidebarThreads.view.data.threads:[]
  const unreadByChannel=useMemo(()=>{
    const map=new Map<string,number>()
    if(sidebarInbox.view.kind==="value")for(const item of sidebarInbox.view.data.items){
      const count=item.unread+(item.unreadTask?1:0)
      if(count>0)map.set(item.first.channel,(map.get(item.first.channel)??0)+count)
    }
    return map
  },[sidebarInbox.view])
  const unreadTotal=sidebarInbox.view.kind==="value"?sidebarInbox.view.data.unread:0
  useEffect(()=>{setExtra([]);setNext(undefined)},[chan.view.kind])
  useEffect(()=>{
    if(!jump.open||!more){setJumpLoading(false);return}
    let cancelled=false
    const c=new AbortController()
    setJumpLoading(true)
    api.channels(c.signal,more).then(r=>{
      if(cancelled)return
      setExtra(v=>[...v,...r.channels])
      setNext(r.next)
      if(r.next===null)setJumpLoading(false)
    }).catch(e=>{
      if(cancelled)return
      setJumpLoading(false)
      if(e instanceof ApiError&&e.kind==="signedOut")onSessionEnd()
      else if(e instanceof ApiError&&e.code==="invalid_cursor"){setExtra([]);setNext(undefined);chan.reload()}
    })
    return ()=>{cancelled=true;c.abort()}
  },[jump.open,more])
  const ctx:Context={api,actorId:session.actor.id,dark:theme.dark,onSessionEnd}
  function openChannelCreator(trigger:HTMLElement){
    if(!api.canWrite("createChannel"))return
    if(drawer.current?.open){drawerRouteClose.current=true;drawer.current.close();channelCreatorTrigger.current=drawerTrigger.current}
    else channelCreatorTrigger.current=trigger
    setCreatingChannel(true)
  }
  function logout(){signout.run(s=>signOut(session,s),()=>onSessionEnd())}
  function openJump(trigger:HTMLElement){
    let returnTo:HTMLElement|undefined=trigger
    if(drawer.current?.open){drawerRouteClose.current=true;drawer.current.close();returnTo=drawerTrigger.current??undefined}
    jump.setOpen(true,returnTo)
  }
  const routeKey=href(route)
  const viewKey=route.page+"|"+route.workspace+"|"+(route.path??"")+"|"+(route.root??"")+"|"+(route.state??"")
  useEffect(()=>{
    // Re-focus a page landmark when route changes without auto-focusing a text input.
    if(drawer.current?.open){drawerRouteClose.current=true;drawer.current.close()}
    document.getElementById("main-content")?.focus({preventScroll:true})
  },[routeKey])
  let page:React.ReactNode
  const allowed=(op:string)=>api.can(op)
  if(route.page==="inbox"&&allowed("inboxItems"))page=<InboxView ctx={ctx}/>
  else if(route.page==="channel"&&allowed("channels"))page=route.path&&chan.view.kind==="value"&&!channels.includes(route.path)&&!more?<Empty title="Channel not found" description="This channel is unavailable or no longer accessible."/>:<><div className="mobile-channels">{channels.length>0&&<label><span className="sr-only">Channel</span><select aria-label="Choose channel" value={route.path??""} onChange={e=>navigate({page:"channel",workspace:workspace.id,path:e.target.value||undefined})}><option value="">Choose a channel</option>{channels.map(c=><option key={c}>{c}</option>)}</select></label>}</div><ChannelView ctx={ctx} path={route.path} channelsView={chan.view} channelCount={channels.length} onRefreshChannels={chan.reload} onCreateChannel={api.canWrite("createChannel")?openChannelCreator:undefined}/></>
  else if(route.page==="activity"&&allowed("channels"))page=<ActivityView ctx={ctx} channels={channels}/>
  else if(route.page==="search"&&allowed("searchThreads"))page=<SearchView ctx={ctx}/>
  else if(route.page==="thread"&&route.root&&allowed("message"))page=<ThreadView ctx={ctx} id={route.root} onChannel={onDetailChannel}/>
  else if(route.page==="tasks"&&allowed("tasks"))page=<TasksView ctx={ctx} state={route.state} channels={channels}/>
  else if(route.page==="task"&&route.root&&allowed("message")&&allowed("tasks"))page=<TaskView ctx={ctx} id={route.root}/>
  else if(route.page==="settings")page=<Settings session={session} workspace={workspace.id} onSessionEnd={onSessionEnd}/>
  else page=<Empty title="View unavailable" description="This operation is not enabled on the connected Plasma." icon={<IconCircleInfo size={24} aria-hidden="true"/>}/>
  return <div className={"app-frame "+(collapsed?"sidebar-is-collapsed":"")}><a href="#main-content" className="skip-link">Skip to content</a><Sidebar session={session} workspace={workspace} route={navRoute} channels={channels} loadingChannels={chan.view.kind==="loading"} channelError={chan.view.kind==="error"?chan.view.error:null} loadMore={more?()=>pagination.run(s=>api.channels(s,more),r=>{setExtra(v=>[...v,...r.channels]);setNext(r.next)}):undefined} onReload={chan.reload} onCreateChannel={api.canWrite("createChannel")?openChannelCreator:undefined} onJump={openJump} theme={theme} collapsed={collapsed} onSignOut={logout} threads={sidebarThreadList} unreadByChannel={unreadByChannel} unreadTotal={unreadTotal}/>
    <dialog ref={drawer} className="mobile-drawer" aria-label="Workspace menu" onClose={()=>{if(!drawerRouteClose.current)drawerTrigger.current?.focus({preventScroll:true});drawerRouteClose.current=false}}><div className="drawer-heading"><strong>Menu</strong><Button variant="ghost" onClick={()=>drawer.current?.close()} aria-label="Close workspace menu"><IconSidebarLeft aria-hidden="true"/></Button></div><Sidebar session={session} workspace={workspace} route={navRoute} channels={channels} loadingChannels={chan.view.kind==="loading"} channelError={chan.view.kind==="error"?chan.view.error:null} loadMore={more?()=>pagination.run(s=>api.channels(s,more),r=>{setExtra(v=>[...v,...r.channels]);setNext(r.next)}):undefined} onReload={chan.reload} onCreateChannel={api.canWrite("createChannel")?openChannelCreator:undefined} onJump={openJump} theme={theme} collapsed={false} onSignOut={logout} threads={sidebarThreadList} unreadByChannel={unreadByChannel} unreadTotal={unreadTotal}/></dialog>
    <div className="main-shell"><header className="app-header"><div className="header-desktop"><Button variant="ghost" aria-label={collapsed?"Expand sidebar":"Collapse sidebar"} aria-expanded={!collapsed} onClick={()=>setCollapsed(v=>!v)}><IconSidebarLeft aria-hidden="true"/></Button><Separator decorative orientation="vertical" className="header-separator"/><RouteLink to={{page:"workspaces"}} className="header-crumb">{workspace.name}</RouteLink><span className="breadcrumb-divider">/</span><span className="header-page">{route.page==="task"?"Task":route.page==="thread"?(actualChannel?"# "+actualChannel+" / Thread":"Thread"):route.page==="channel"&&route.path?"# "+route.path:route.page[0].toUpperCase()+route.page.slice(1)}</span></div>
    <div className="header-mobile"><Button ref={drawerTrigger} className="drawer-trigger" variant="ghost" aria-label="Open workspace menu" aria-haspopup="dialog" onClick={()=>drawer.current?.showModal()}><IconSidebarLeft aria-hidden="true"/></Button><Brand/><WorkspaceSelect session={session} current={workspace}/></div><div className="header-end"><span className="status-dot" aria-hidden="true"/><span>Signed in</span></div></header>
    <main id="main-content" tabIndex={-1} className={"main-content view-"+route.page+(route.page==="channel"&&!route.path?" channel-overview-page":"")} key={viewKey}>{!!signout.error&&<ErrorNote error={signout.error}/>}<div className={"content-inner "+(route.page==="channel"&&!route.path?"channel-overview":"")}>{page}</div>{route.page==="settings"&&<div className="mobile-settings"><Mode {...theme}/>{session.signOutUrl&&session.csrf&&<Button variant="outline" onClick={logout}>Sign out</Button>}</div>}</main></div>
    <MobileNav workspace={workspace} route={route}/><Jump channels={channels} workspace={workspace.id} operations={workspace.operations} loading={jumpLoading} open={jump.open} onOpenChange={jump.setOpen} restoreFocus={jump.restoreFocus}/>{api.canWrite("createChannel")&&<ChannelCreator ctx={ctx} open={creatingChannel} onOpenChange={setCreatingChannel} onCreated={chan.reload} returnFocus={channelCreatorTrigger}/>}
  </div>
}
function AccountShell({session,theme,onSessionEnd}:{session:SignedIn;theme:ThemeControl;onSessionEnd:()=>void}){
  const signout=useAction(onSessionEnd)
  return <div className="account-shell"><header className="account-header"><Brand/><div className="button-row"><Mode {...theme}/>{session.signOutUrl&&session.csrf&&<Button variant="ghost" onClick={()=>signout.run(s=>signOut(session,s),onSessionEnd)}>Sign out</Button>}</div></header><main id="main-content" tabIndex={-1} className="account-content"><Workspaces session={session}/>{!!signout.error&&<ErrorNote error={signout.error}/>}</main></div>
}
export function App(){
  const theme=useTheme(),route=useRoute()
  const session=useView("session",getSession)
  const [revision,setRevision]=useState(0)
  function reset(){setRevision(v=>v+1);session.reload()}
  function endSession(){clearDrafts();reset()}
  const signed=session.view.kind==="value"&&session.view.data.state==="signedIn"?session.view.data:null
  const workspace=signed?.workspaces.find(w=>w.id===route.workspace)
  useEffect(()=>{
    if(!signed)return
    if(route.page==="sign-in")navigate({page:"workspaces"},true)
  },[signed,route.page])
  useEffect(()=>{
    if(session.view.kind!=="value")return
    if(session.view.data.state==="signedOut")clearDrafts()
    else syncDraftActor(session.view.data.actor.id)
  },[session.view])
  if(session.view.kind==="loading")return <main className="gate"><section className="gate-card" role="status"><img className="brand-mark large-mark" src="/board/board-logo.svg" alt=""/><h1>Loading Plasma…</h1><p>Checking your session.</p></section></main>
  if(session.view.kind==="error"){
    const missing=session.view.error instanceof ApiError&&session.view.error.kind==="unsupported"
    return <main className="gate"><section className="gate-card"><img className="brand-mark large-mark" src="/board/board-logo.svg" alt=""/><div className="eyebrow">Plasma · Workspace</div><h1>{missing?"Plasma is not connected yet.":"Connection unavailable."}</h1><p>{missing?"The native server hasn’t supplied its session endpoint. No workspace data is available.":"The session could not be verified. Your private workspace remains closed."}</p><Button variant="outline" onClick={reset}><IconArrowsClockwise aria-hidden="true"/>Check connection</Button><Mode {...theme}/></section></main>
  }
  if(session.view.data.state==="signedOut")return <main className="gate">{signsInHere(session.view.data)?<SignInHere session={session.view.data} onSignedIn={reset}/>:<SignIn session={session.view.data} route={route}/>}</main>
  if(!signed)return null
  if(route.page==="workspaces"||!route.workspace||route.page==="sign-in")return <AccountShell key={"account:"+revision} session={signed} theme={theme} onSessionEnd={endSession}/>
  if(!workspace)return <main className="gate"><section className="gate-card"><Empty title="Workspace unavailable" description="Not found or no longer available."/><RouteLink className={buttonVariants({})} data-slot="button" to={{page:"workspaces"}}><IconArrowLeft aria-hidden="true"/> Workspaces</RouteLink></section></main>
  return <WorkspaceShell key={revision+"|"+signed.actor.id+"|"+workspace.id} session={signed} workspace={workspace} route={route} theme={theme} onSessionEnd={endSession}/>
}
