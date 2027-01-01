/** C9 browser port. H2 supplies the session endpoint; no hardcoded H1/H2 base.
 * H1 resource paths match the pinned C2 routes; capability names come from server.
 * Never log raw responses, credentials, queries or mutation errors. */
export type Actor = { id: string; name: string; kind: "person" | "agent" | "service" }
export type MentionActor={id:string;name:string;handle:string;kind:"person"|"agent"}
export type Workspace = { id:string; name:string; apiBase:string; operations:string[] }
export type IdentityProvider={id:string;issuer:string;signInUrl:string}
export type Session = { state:"signedOut"; providers?:IdentityProvider[]; signInUrl?:string;csrf?:string } | {state:"signedIn";actor:Actor;workspaces:Workspace[];csrf?:string;signOutUrl?:string}
export type TaskState = "waiting"|"ready"|"claimed"|"blocked"|"completed"|"failed"|"canceled"
export type Task = {state:TaskState;epoch:number;owner?:string;for?:string|null;needs:string[];claim?:{actor:string;until:string}|null;reason?:string|null;result?:string|null;blocked?:unknown}
export type Attachment = {id:string;name:string;type:string;size:number}
export type MessageAuthor={id?:string;name?:string|null;handle?:string|null;kind?:string;verified?:boolean;avatar?:string|null;via?:{name:string;environment?:string|null};platform?:string}
export type MessageBy={actor:string;principal?:string|null;profile?:string|null}|unknown
export type Message = {id:string;channel:string;text:string;re:string|null;replyTo:string|null;thread?:string;author?:MessageAuthor|null;by?:MessageBy;createdAt?:string;editedAt?:string|null;deleted:boolean;revision:number;version:number;attachments:Attachment[];labels?:Record<string,string>;task?:Task;reactions?:Record<string,string[]>}
export type Summary = {message:Message;replies:number;last:Message|null}
export type Channels = {channels:{path:string;id?:string;name?:string}[];next?:string|null}
export type Threads = {threads:Summary[];cursor?:string;older?:string|null;scanned?:number}
export type Thread = {message:Message;replies:Message[];cursor?:string;older?:string|null}
export type FeedEvent = {cursor:string;type:string;createdAt:string;message:Message}
export type Tasks = {tasks:Summary[];cursor?:string}
export type Inbox = {items:{thread:string;message:string|null;first:Message;last:Message;unread:number;unreadTask?:string|null;reasons:string[];snoozed?:string|null;at?:string}[];unread:number;older?:string|null}
export type InboxState = "all"|"unread"|"read"|"snoozed"
export type FollowTarget = {channel:string}|{thread:string}
export type FollowEntry={kind?:string;channel?:string;thread?:string|null;by?:string;at?:string}
export type TypingEntry={thread:string;channel:string;actor:{id?:string;name?:string|null;handle?:string|null;kind?:string;verified?:boolean;via?:{name:string;environment?:string|null}};status?:string}
export type TypingPage={typing:TypingEntry[];cursor:string}
export type ClaimProof = {epoch:number;token:string;until:string}
export class ApiError extends Error {
  constructor(public kind:"unsupported"|"unavailable"|"signedOut"|"denied"|"missing"|"conflict"|"invalid"|"tooLarge"|"unknownCommit", public code?:string, public retryAfterMs?:number) { super(kind) }
}
const states = new Set<TaskState>(["waiting","ready","claimed","blocked","completed","failed","canceled"])
const obj = (x:unknown): x is Record<string,unknown> => !!x && typeof x === "object" && !Array.isArray(x)
const str = (x:unknown): x is string => typeof x === "string" && x.length <= 1_000_000
const nonempty = (x:unknown): x is string => str(x) && !!x.length
const integer = (x:unknown): x is number => typeof x === "number" && Number.isSafeInteger(x) && x >= 0
const strings = (x:unknown): x is string[] => Array.isArray(x) && x.every(str)
const bad = () => { throw new ApiError("unavailable") }
export function localPath(value:unknown, base = false):string {
  // URL origin alone is insufficient: deny protocol-relative, backslashes,
  // encoded separators, controls, dot components and fragment/query on API base.
  if (!nonempty(value) || !value.startsWith("/") || value.startsWith("//") || /[\\\x00-\x20\x7f]|%(?:2f|5c|00|2e)/i.test(value.split("?")[0])) throw new ApiError("unavailable")
  const u = new URL(value, location.origin)
  if (u.origin !== location.origin || u.hash || (base && u.search) || value.split(/[/?]/).some(s=>s==="."||s==="..")) throw new ApiError("unavailable")
  const result = u.pathname + u.search
  if (base && (result === "/" || result.startsWith("/board"))) throw new ApiError("unavailable")
  return base ? result.replace(/\/$/,"") : result
}
function parseSession(x:unknown):Session {
  if (!obj(x)) return bad()
  if (x.csrf!==undefined && (!nonempty(x.csrf) || x.csrf.length>4096 || /[\r\n]/.test(String(x.csrf)))) return bad()
  if (x.state === "signedOut") {
    const providers=x.providers===undefined?[]:Array.isArray(x.providers)?x.providers.map((p:unknown)=>{
      if(!obj(p)||typeof p.id!=="string"||!/^[a-z][a-z0-9-]{0,39}$/.test(p.id)||!nonempty(p.issuer))return bad()
      const issuer=new URL(p.issuer)
      if(issuer.protocol!=="https:"||issuer.username||issuer.password||issuer.hash||issuer.search)return bad()
      return {id:p.id,issuer:p.issuer,signInUrl:localPath(p.signInUrl)}
    }):bad()
    return {state:"signedOut",providers,signInUrl:x.signInUrl===undefined?undefined:localPath(x.signInUrl),csrf:x.csrf as string|undefined}
  }
  if (x.state !== "signedIn" || !obj(x.actor) || !nonempty(x.actor.id) || !nonempty(x.actor.name) || !["person","agent","service"].includes(String(x.actor.kind)) || !Array.isArray(x.workspaces)) return bad()
  const actor = x.actor as Actor
  const workspaces:Workspace[] = x.workspaces.map(w=>{
    if (!obj(w) || !nonempty(w.id) || !nonempty(w.name) || !strings(w.operations)) return bad()
    return {id:w.id,name:w.name,apiBase:localPath(w.apiBase,true),operations:[...new Set(w.operations)]}
  })
  if (new Set(workspaces.map(w=>w.id)).size !== workspaces.length || new Set(workspaces.map(w=>w.apiBase)).size !== workspaces.length) return bad()
  return {state:"signedIn",actor,workspaces,csrf:x.csrf as string|undefined,signOutUrl:x.signOutUrl===undefined?undefined:localPath(x.signOutUrl)}
}
function retryAfter(value:string|null):number|undefined {
  const text=value?.trim()
  if(!text)return undefined
  if(/^\d+$/.test(text)){const secs=Number(text);return Number.isFinite(secs)?Math.min(secs*1000,24*60*60*1000):undefined}
  const at=Date.parse(text)
  return Number.isFinite(at)?Math.max(0,Math.min(at-Date.now(),24*60*60*1000)):undefined
}
async function refused(r:Response,otherwise:"unknownCommit"|"unavailable"):Promise<ApiError> {
  let code:string|undefined
  try {const x:unknown=await r.json(); if(obj(x)&&obj(x.error)&&str(x.error.code)&&/^[a-z_]{1,60}$/.test(x.error.code)) code=x.error.code}catch{}
  return new ApiError(r.status===401?"signedOut":r.status===403?"denied":r.status===404?"missing":r.status===409?"conflict":r.status===400?"invalid":r.status===413?"tooLarge":r.status===501?"unsupported":otherwise,code,retryAfter(r.headers.get("retry-after")))
}
async function request(path:string, signal:AbortSignal, body?:unknown, csrf?:string):Promise<unknown> {
  const post=body!==undefined
  if (post && !csrf) throw new ApiError("unsupported")
  const headers:Record<string,string>={Accept:"application/json"}
  if (post) { headers["Content-Type"]="application/json";headers["X-Board-CSRF"]=csrf! }
  let r:Response
  try { r=await fetch(localPath(path),{method:post?"POST":"GET", credentials:"same-origin",cache:"no-store",redirect:"error",signal,headers,body:post?JSON.stringify(body):undefined}) }
  catch(e) { if(signal.aborted) throw e; throw new ApiError(post?"unknownCommit":"unavailable") }
  // Response errors never surface arbitrary upstream text.
  if(!r.ok) throw await refused(r,post?"unknownCommit":"unavailable")
  if(r.status===204) return null
  if(!r.headers.get("content-type")?.includes("application/json")) throw new ApiError(post?"unknownCommit":"unavailable")
  try{return await r.json()}catch{throw new ApiError(post?"unknownCommit":"unavailable")}
}
export async function getSession(signal:AbortSignal) {
  const v=document.querySelector<HTMLMetaElement>('meta[name="board-session-endpoint"]')?.content
  if(!v) throw new ApiError("unsupported")
  return parseSession(await request(localPath(v),signal))
}
// Operator-provisioned identities only. The server independently checks current
// session, exact origin/CSRF, first-binding role, owner and channel scope.
export const grantActorId=(s:unknown):s is string=>typeof s==="string"&&/^[A-Za-z0-9._~:-]{1,128}$/.test(s)
function grantSession(session:Extract<Session,{state:"signedIn"}>,workspaceId:string){
  if(session.actor.kind!=="person"||!session.csrf||!session.workspaces.some(w=>w.id===workspaceId))throw new ApiError("denied")
  return session.csrf
}
export type ManagedClient={clientId:string;actorId:string;displayName:string;scopes:string[];active:boolean}
const channelPattern=(p:string)=>p==="*"||p.length<=2049&&/^[a-z0-9][a-z0-9_-]*(?:\/[a-z0-9][a-z0-9_-]*)*\/?$/.test(p)
const canMap=(c:unknown):c is Record<string,string[]>=>obj(c)&&Object.entries(c).length<=500&&Object.entries(c).every(([p,v])=>channelPattern(p)&&strings(v)&&v.length<=6&&new Set(v).size===v.length&&v.every(s=>["read","post","react","label","sync","manage"].includes(s)))
export type ManagedGrant={grantId:string;actorId:string;scopes:string[];can:Record<string,string[]>;hiddenRules:number;expiresMs:number|null;state:"active"|"expired"|"revoked"}
export type OwnerGrantManagement={workspaceId:string;clients:ManagedClient[];grants:ManagedGrant[];moreClients:boolean;moreGrants:boolean}
export async function getOwnerGrantManagement(session:Extract<Session,{state:"signedIn"}>,workspaceId:string,signal:AbortSignal):Promise<OwnerGrantManagement>{
  grantSession(session,workspaceId)
  if(!grantActorId(workspaceId))throw new ApiError("invalid")
  const r=await request("/api/grants/manage/"+encodeURIComponent(workspaceId),signal)
  if(!obj(r)||r.workspaceId!==workspaceId||typeof r.moreClients!=="boolean"||typeof r.moreGrants!=="boolean"||!Array.isArray(r.clients)||r.clients.length>100||!Array.isArray(r.grants)||r.grants.length>100)return bad()
  const clients:ManagedClient[]=r.clients.map(c=>{if(!obj(c)||!(nonempty(c.clientId)&&c.clientId.length<=2048)||!grantActorId(c.actorId)||!nonempty(c.displayName)||c.displayName.length>256||!strings(c.scopes)||!c.scopes.length||c.scopes.length>16||typeof c.active!=="boolean")return bad();return {clientId:c.clientId,actorId:c.actorId,displayName:c.displayName,scopes:[...c.scopes],active:c.active}})
  const grants:ManagedGrant[]=r.grants.map(g=>{if(!obj(g)||!grantActorId(g.grantId)||!grantActorId(g.actorId)||!strings(g.scopes)||!g.scopes.length||g.scopes.length>16||!canMap(g.can)||!integer(g.hiddenRules)||(g.expiresMs!==null&&(!integer(g.expiresMs)||g.expiresMs===0))||!(g.state==="active"||g.state==="expired"||g.state==="revoked"))return bad();return {grantId:g.grantId,actorId:g.actorId,scopes:[...g.scopes],can:g.can,hiddenRules:g.hiddenRules,expiresMs:g.expiresMs,state:g.state}})
  if(new Set(clients.map(c=>c.clientId)).size!==clients.length||new Set(grants.map(g=>g.grantId)).size!==grants.length)return bad()
  return {workspaceId,clients,grants,moreClients:r.moreClients,moreGrants:r.moreGrants}
}
export async function revokeGrant(session:Extract<Session,{state:"signedIn"}>,workspaceId:string,grantId:string,signal:AbortSignal){
  const csrf=grantSession(session,workspaceId)
  if(!grantActorId(grantId))throw new ApiError("invalid")
  const r=await request("/api/grants/revoke",signal,{workspaceId,grantId},csrf)
  if(r!==null)throw new ApiError("unknownCommit")
}
export type BoardPrincipal = {kind:"user";userId:string;email?:string|null}|{kind:"app";clientId:string;name?:string|null}|{kind:"all-users"|"all-apps"|"everyone"}
export type BoardCanValue = string[]|"all"
export type BoardGrant = {id:string;principals:BoardPrincipal[];can:Record<string,BoardCanValue>;capped:boolean;by?:string|null;at?:string|null}
export type BoardPrincipalInput = {kind:"user";userId:string}|{kind:"app";app:string}|{kind:"all-users"|"all-apps"|"everyone"}
export type BoardGrantCreate = {principals:BoardPrincipalInput[];can:Record<string,BoardCanValue>;lockMeOut?:boolean}
export type BoardGrantUpdate = {add?:BoardPrincipalInput[];remove?:BoardPrincipalInput[];can?:Record<string,BoardCanValue>;lockMeOut?:boolean}
export type BoardGrantExplanation = {channel:string;pattern:string|null;over:string[];level:string|null;grants:BoardGrant[];capped:boolean;can:string[]}
const grantPattern=(p:string)=>p==="*"||p.length<=2049&&/^[a-z0-9][a-z0-9_-]*(?:\/[a-z0-9][a-z0-9_-]*)*\/?$/.test(p)
const grantVerbs=new Set(["read","post","react","label","sync","manage"])
const boardCan=(x:unknown):x is Record<string,BoardCanValue>=>obj(x)&&Object.entries(x).length<=64&&Object.entries(x).every(([p,v])=>grantPattern(p)&&(v==="all"||Array.isArray(v)&&v.length<=8&&v.every(s=>typeof s==="string"&&grantVerbs.has(s))))
function boardGrant(x:unknown):BoardGrant{
  if(!obj(x)||!nonempty(x.id)||x.id.length>256||!Array.isArray(x.principals)||!x.principals.length||x.principals.length>32||!boardCan(x.can)||typeof x.capped!=="boolean")throw bad()
  const principals:BoardPrincipal[]=x.principals.map(p=>{
    if(!obj(p)||typeof p.kind!=="string")return bad()
    if(p.kind==="user"){if(!nonempty(p.userId)||p.userId.length>256)return bad();return {kind:"user",userId:p.userId,email:typeof p.email==="string"||p.email===null?p.email as string|null:undefined}}
    if(p.kind==="app"){if(!nonempty(p.clientId)||p.clientId.length>2048)return bad();return {kind:"app",clientId:p.clientId,name:typeof p.name==="string"||p.name===null?p.name as string|null:undefined}}
    if(p.kind==="all-users"||p.kind==="all-apps"||p.kind==="everyone")return {kind:p.kind}
    throw bad()
  })
  return {id:x.id,principals,can:x.can,capped:x.capped,by:typeof x.by==="string"?x.by:null,at:typeof x.at==="string"?x.at:null}
}
const boardPrincipalInput=(p:BoardPrincipalInput):BoardPrincipalInput=>{
  if(!obj(p))throw new ApiError("invalid")
  if(p.kind==="user"){if(!nonempty(p.userId)||p.userId.length>256)throw new ApiError("invalid");return {kind:"user",userId:p.userId}}
  if(p.kind==="app"){if(!nonempty(p.app)||p.app.length>2048)throw new ApiError("invalid");return {kind:"app",app:p.app}}
  if(p.kind==="all-users"||p.kind==="all-apps"||p.kind==="everyone")return {kind:p.kind}
  throw new ApiError("invalid")
}
export async function getBoardGrants(session:Extract<Session,{state:"signedIn"}>,workspace:Workspace,signal:AbortSignal):Promise<BoardGrant[]>{
  const csrf=grantSession(session,workspace.id)
  void csrf
  const r=await request(workspace.apiBase+"/grants",signal)
  if(!obj(r)||!Array.isArray(r.grants)||r.grants.length>256)throw bad()
  return r.grants.map(boardGrant)
}
export async function createBoardGrant(session:Extract<Session,{state:"signedIn"}>,workspace:Workspace,body:BoardGrantCreate,signal:AbortSignal):Promise<BoardGrant>{
  const csrf=grantSession(session,workspace.id)
  const principals=body.principals?.map(boardPrincipalInput)
  if(!Array.isArray(principals)||!principals.length||!boardCan(body.can))throw new ApiError("invalid")
  const r=await request(workspace.apiBase+"/grants",signal,{principals,can:body.can,...(body.lockMeOut?{lockMeOut:true}: {})},csrf)
  if(!obj(r)||!r.grant)throw new ApiError("unknownCommit")
  return boardGrant(r.grant)
}
export async function updateBoardGrant(session:Extract<Session,{state:"signedIn"}>,workspace:Workspace,id:string,patch:BoardGrantUpdate,signal:AbortSignal):Promise<BoardGrant>{
  const csrf=grantSession(session,workspace.id)
  if(!grantActorId(id))throw new ApiError("invalid")
  const body:Record<string,unknown>={}
  if(patch.add){body.add=patch.add.map(boardPrincipalInput);if(!(body.add as unknown[]).length)delete body.add}
  if(patch.remove){body.remove=patch.remove.map(boardPrincipalInput);if(!(body.remove as unknown[]).length)delete body.remove}
  if(patch.can){if(!boardCan(patch.can))throw new ApiError("invalid");body.can=patch.can}
  if(patch.lockMeOut)body.lockMeOut=true
  if(!Object.keys(body).length)throw new ApiError("invalid")
  const r=await request(workspace.apiBase+"/grants/"+idPath(id)+"/update",signal,body,csrf)
  if(!obj(r)||!r.grant)throw new ApiError("unknownCommit")
  return boardGrant(r.grant)
}
export async function revokeBoardGrant(session:Extract<Session,{state:"signedIn"}>,workspace:Workspace,id:string,lockMeOut:boolean,signal:AbortSignal):Promise<boolean>{
  const csrf=grantSession(session,workspace.id)
  if(!grantActorId(id))throw new ApiError("invalid")
  const r=await request(workspace.apiBase+"/grants/"+idPath(id)+"/revoke",signal,lockMeOut?{lockMeOut:true}: {},csrf)
  if(!obj(r)||typeof r.revoked!=="boolean")throw new ApiError("unknownCommit")
  return r.revoked
}
export async function explainBoardGrant(session:Extract<Session,{state:"signedIn"}>,workspace:Workspace,params:{channel:string;user?:string;app?:string},signal:AbortSignal):Promise<BoardGrantExplanation>{
  const csrf=grantSession(session,workspace.id)
  void csrf
  if(!nonempty(params.channel))throw new ApiError("invalid")
  const r=await request(workspace.apiBase+"/grants/explain"+query({channel:params.channel,user:params.user,app:params.app}),signal)
  if(!obj(r)||typeof r.channel!=="string"||!(r.pattern===null||typeof r.pattern==="string")||!strings(r.over)||!(r.level===null||typeof r.level==="string")||!Array.isArray(r.grants)||typeof r.capped!=="boolean"||!strings(r.can))throw bad()
  return {channel:r.channel,pattern:r.pattern,over:r.over,level:r.level,grants:r.grants.map(boardGrant),capped:r.capped,can:r.can}
}
export type Enrollment={enrollment:"existing"}|{enrollment:"invite";token:string;workspaceId:string}|{enrollment:"bootstrap";token:string}
export async function startSignIn(session:Extract<Session,{state:"signedOut"}>,id:string,enrollment:Enrollment,signal:AbortSignal){
  const provider=session.providers?.find(p=>p.id===id)
  if(!provider||!session.csrf)throw new ApiError("unsupported")
  const r=await request(provider.signInUrl,signal,enrollment,session.csrf)
  if(!obj(r)||!nonempty(r.authorizationUrl))throw new ApiError("unavailable")
  let uri:URL;try{uri=new URL(r.authorizationUrl)}catch{throw new ApiError("unavailable")}
  if(uri.protocol!=="https:"||uri.origin!==new URL(provider.issuer).origin||uri.username||uri.password||uri.hash)throw new ApiError("unavailable")
  return uri.href
}
/** A board that runs on this computer signs its owner in with a key only they can read. */
export const signsInHere=(session:Extract<Session,{state:"signedOut"}>)=>session.signInUrl==="/auth/local"
export async function signInHere(session:Extract<Session,{state:"signedOut"}>,key:string,signal:AbortSignal){
  if(!signsInHere(session)||!session.csrf)throw new ApiError("unsupported")
  await request(session.signInUrl!,signal,{key},session.csrf)
}
export async function signOut(session:Extract<Session,{state:"signedIn"}>, signal:AbortSignal){if(!session.signOutUrl) throw new ApiError("unsupported"); await request(session.signOutUrl,signal,{},session.csrf)}
const idPath=(id:string)=>{if(!nonempty(id)||id==="."||id===".."||/[\\/]/.test(id))throw new ApiError("invalid");return encodeURIComponent(id)}
function message(x:unknown):Message {
  if(!obj(x)||!nonempty(x.id)||!str(x.channel)||!str(x.text)||(x.re!==null&&!str(x.re))||(x.replyTo!==null&&!str(x.replyTo))||typeof x.deleted!=="boolean"||!integer(x.revision)||!integer(x.version))return bad()
  const a=x.attachments??[]
  if(!Array.isArray(a)||!a.every(v=>obj(v)&&nonempty(v.id)&&str(v.name)&&str(v.type)&&integer(v.size)))return bad()
  if(x.task!==undefined){const t=x.task;if(!obj(t)||!states.has(t.state as TaskState)||!integer(t.epoch)||!strings(t.needs))return bad()}
  const m={...x,attachments:a} as Message
  // Tombstones never carry old private content even if the producer is buggy.
  return m.deleted ? {...m,text:"",attachments:[],labels:{},reactions:{},task:undefined} : m
}
function summary(x:unknown):Summary {if(!obj(x)||!integer(x.replies))return bad();return {message:message(x.message),replies:x.replies,last:x.last===null?null:message(x.last)}}
function list<T>(x:unknown, key:string, parse:(a:unknown)=>T) {if(!obj(x)||!Array.isArray(x[key]))return bad();return {list:x[key].map(parse),raw:x}}
function query(args:Record<string,string|number|boolean|string[]|undefined>){const q=new URLSearchParams();for(const [k,v] of Object.entries(args)){if(v===undefined||v==="")continue;if(Array.isArray(v)){for(const one of v)if(one!=="")q.append(k,one)}else q.set(k,String(v))}return q.size?"?"+q.toString():""}
/** Authorization is checked by the actual server per request. Capability hints only gate UI. */
export class BoardApi {
  constructor(readonly workspace:Workspace,private readonly csrf?:string){}
  can(op:string){return this.workspace.operations.includes(op)}
  canWrite(op:string){return !!this.csrf&&this.can(op)}
  private call(op:string,path:string,signal:AbortSignal,body?:unknown){
    if(!this.can(op))throw new ApiError("unsupported")
    return request(this.workspace.apiBase+path,signal,body,this.csrf)
  }
  async channels(signal:AbortSignal,next?:string,prefix?:string):Promise<Channels>{const r=list(await this.call("channels","/channels"+query({limit:100,after:next,prefix}),signal),"channels",x=>{if(!obj(x)||!nonempty(x.path))return bad();return x as Channels["channels"][number]});return {channels:r.list,next:typeof r.raw.next==="string"?r.raw.next:null}}
  async createChannel(signal:AbortSignal,path:string){const r=await this.call("createChannel","/channels",signal,{path});if(!obj(r)||!obj(r.channel)||r.channel.path!==path)throw new ApiError("unknownCommit");return path}
  async react(signal:AbortSignal,id:string,emoji:string,remove:boolean){const r=await this.call("react","/messages/"+idPath(id)+"/reactions",signal,{emoji,remove});if(!obj(r)||r.ok!==true)throw new ApiError("unknownCommit")}
  async threads(signal:AbortSignal,opts:{channel?:string;text?:string;before?:string;labels?:string[]}):Promise<Threads>{const r=list(await this.call("threads","/threads"+query({channel:opts.channel,text:opts.text,before:opts.before,label:opts.labels,limit:30}),signal),"threads",summary);if(r.raw.scanned!==undefined)throw new ApiError("unsupported");return {threads:r.list,older:typeof r.raw.older==="string"?r.raw.older:null,cursor:typeof r.raw.cursor==="string"?r.raw.cursor:undefined}}
  async feed(signal:AbortSignal,opts:{all?:boolean;last?:number;after?:string;text?:string;labels?:string[];from?:string}={}):Promise<{events:FeedEvent[];cursor:string}>{
    if(!this.can("channels"))throw new ApiError("unsupported")
    const r=await this.call("channels","/events"+query({all:opts.all?"true":undefined,last:opts.last??100,after:opts.after,text:opts.text,label:opts.labels,from:opts.from}),signal)
    if(!obj(r)||!Array.isArray(r.events)||!nonempty(r.cursor))throw bad()
    const events:FeedEvent[]=r.events.map(e=>{if(!obj(e)||!nonempty(e.cursor)||!nonempty(e.type)||!nonempty(e.createdAt)||!obj(e.message))throw bad();return {cursor:e.cursor,type:e.type,createdAt:e.createdAt,message:message(e.message)}})
    return {events,cursor:r.cursor}
  }
  async thread(signal:AbortSignal,id:string):Promise<Thread>{const x=await this.call("message","/messages/"+idPath(id)+query({limit:100}),signal);if(!obj(x)||!Array.isArray(x.replies))return bad();const root=message(x.message);if(root.id!==id||root.re!==null)return bad();const replies=x.replies.map(message);if(replies.some(r=>r.re!==id))return bad();return {message:root,replies,cursor:typeof x.cursor==="string"?x.cursor:undefined,older:typeof x.older==="string"?x.older:null}}
  // Replies older than the page already shown; `before` is the cursor the previous page returned.
  async threadBefore(signal:AbortSignal,id:string,before:string):Promise<{replies:Message[];older:string|null}>{const x=await this.call("message","/messages/"+idPath(id)+query({limit:100,before}),signal);if(!obj(x)||!Array.isArray(x.replies))return bad();const replies=x.replies.map(message);if(replies.some(r=>r.re!==id))return bad();return {replies,older:typeof x.older==="string"?x.older:null}}
  async tasks(signal:AbortSignal,opts:{state?:string;after?:string;labels?:string[];channel?:string;owner?:string;by?:string;for?:string;needs?:string;latest?:boolean}):Promise<Tasks>{const r=list(await this.call("tasks","/tasks"+query({state:opts.state??"open",after:opts.after,label:opts.labels,channel:opts.channel,owner:opts.owner,by:opts.by,for:opts.for,needs:opts.needs,latest:opts.latest,limit:30}),signal),"tasks",summary);return {tasks:r.list,cursor:typeof r.raw.cursor==="string"?r.raw.cursor:undefined}}
  private async inboxPage(signal:AbortSignal,state:InboxState,before:string|undefined,label:string|undefined,limit:number):Promise<Inbox>{const r=list(await this.call("inboxItems","/me/inbox"+query({before,limit,label,...(state==="all"?{}:{[state]:"true"})}),signal),"items",x=>{if(!obj(x)||!nonempty(x.thread)||!(x.message===null||str(x.message))||!integer(x.unread)||!strings(x.reasons))return bad();return {...x,first:message(x.first),last:message(x.last)} as Inbox["items"][number]});if(!integer(r.raw.unread))return bad();return {items:r.list,unread:r.raw.unread,older:typeof r.raw.older==="string"?r.raw.older:null}}
  inbox(signal:AbortSignal,state:InboxState="all",before?:string,label?:string){return this.inboxPage(signal,state,before,label,30)}
  /** Finds an item across the whole inbox whatever list or label is showing, so a missing list row can be told apart from a removed item. */
  async inboxLookup(signal:AbortSignal,id:string):Promise<Inbox["items"][number]|null>{
    for(const state of ["all","snoozed"] as const){
      let before:string|undefined
      for(;;){
        const page=await this.inboxPage(signal,state,before,undefined,500)
        const found=page.items.find(item=>(item.message??item.thread)===id)
        if(found)return found
        if(!page.older)break
        before=page.older
      }
    }
    return null
  }
  async actors(signal:AbortSignal,channel:string,prefix:string,id?:string):Promise<MentionActor[]>{
    // The server rejects id combined with prefix, limit or after.
    const r=await this.call("actors","/actors"+(id===undefined?query({channel,prefix,limit:20}):query({channel,id})),signal)
    if(!obj(r)||!Array.isArray(r.actors))return bad()
    const candidates=r.actors.flatMap(a=>{if(!obj(a)||!nonempty(a.id)||!(/^[a-zA-Z0-9._:-]{1,256}$/).test(a.id)||!nonempty(a.name)||!nonempty(a.handle)||!(/^[a-zA-Z0-9._-]{1,256}$/).test(a.handle)||a.verified!==true||!["person","human","agent","profile"].includes(String(a.kind)))return [];return [{id:a.id,name:a.name,handle:a.handle,kind:(a.kind==="person"||a.kind==="human"?"person":"agent") as MentionActor["kind"]}]})
    const counts=new Map<string,number>();for(const a of candidates)counts.set(a.handle,(counts.get(a.handle)??0)+1)
    return candidates.filter((a,i)=>(!id||a.id===id)&&counts.get(a.handle)===1&&candidates.findIndex(b=>b.id===a.id)===i).slice(0,20)
  }
  async posted(signal:AbortSignal,key:string):Promise<Message|null>{
    // C2 own creation-key lookup. Absence can also mean no longer readable;
    // it does not prove a mutation did not commit. Same-key retry is safe.
    let r:unknown;try{r=await this.call("posted","/posts/"+idPath(key),signal)}catch(e){if(e instanceof ApiError&&e.kind==="missing")return null;throw e}
    if(!obj(r))return bad();return message(r.message)
  }
  post(signal:AbortSignal,body:{text:string;channel?:string;re?:string;after?:string;id:string;attachments?:string[];labels?:Record<string,string>}){return this.call("post","/messages",signal,body)}
  async writeLabels(signal:AbortSignal,id:string,set:Record<string,string>,unset:string[],expect?:Record<string,string|null>){const body:Record<string,unknown>={set,unset};if(expect&&Object.keys(expect).length)body.if=expect;const r=await this.call("label","/messages/"+idPath(id)+"/labels",signal,body);if(!obj(r)||r.ok!==true)throw new ApiError("unknownCommit")}
  edit(signal:AbortSignal,id:string,text:string,revision:number){return this.call("edit","/messages/"+idPath(id)+"/edit",signal,{text,revision})}
  delete(signal:AbortSignal,id:string,revision:number){return this.call("delete","/messages/"+idPath(id)+"/delete",signal,{revision})}
  async addInbox(signal:AbortSignal,id:string){const r=await this.call("addInboxItem","/me/inbox",signal,{id});if(!obj(r)||!obj(r.item))throw new ApiError("unknownCommit")}
  markInbox(signal:AbortSignal,id:string,unread=false){return this.call("markInboxItem","/me/inbox/read",signal,{id,unread})}
  snoozeInbox(signal:AbortSignal,id:string,until:string|null){return this.call("snoozeInboxItem","/me/inbox/snooze",signal,{id,until})}
  removeInbox(signal:AbortSignal,id:string){return this.call("removeInboxItem","/me/inbox/remove",signal,{id})}
  async following(signal:AbortSignal,what:FollowTarget):Promise<boolean>{return list(await this.call("follows","/me/inbox/follows"+query(what),signal),"follows",x=>obj(x)?x:bad()).list.length>0}
  async follows(signal:AbortSignal,after?:string,limit=50):Promise<{follows:FollowEntry[];older:string|null}>{const raw=await this.call("follows","/me/inbox/follows"+query({before:after,limit}),signal);const r=list(raw,"follows",x=>{if(!obj(x))return bad();if(typeof x.channel!=="string"&&typeof x.thread!=="string")return bad();return x as FollowEntry});return {follows:r.list,older:typeof r.raw.older==="string"?r.raw.older:null}}
  follow(signal:AbortSignal,what:FollowTarget,on:boolean){const op=on?"follow":"unfollow";return this.call(op,"/me/inbox/"+op,signal,what)}
  async typingStart(signal:AbortSignal,id:string,status?:string,lease?:number){if(!this.canWrite("typing"))throw new ApiError("unsupported");const body:Record<string,unknown>={};if(status)body.status=status;if(lease)body.lease=lease;const r=await this.call("typing","/messages/"+idPath(id)+"/typing",signal,body);if(!obj(r)||!Array.isArray(r.targets))throw new ApiError("unavailable")}
  async typingList(signal:AbortSignal,channel?:string,after?:string,wait=15):Promise<TypingPage>{const r=await this.call("listTyping","/typing"+query({channel,after,wait}),signal);if(!obj(r)||!Array.isArray(r.typing)||!nonempty(r.cursor))return bad();const typing:TypingEntry[]=r.typing.flatMap(x=>{if(!obj(x)||!nonempty(x.thread)||typeof x.channel!=="string"||!obj(x.actor)||(!nonempty(x.actor.name)&&!nonempty(x.actor.handle)))return [];return [{thread:x.thread,channel:x.channel,actor:x.actor as TypingEntry["actor"],...(typeof x.status==="string"?{status:x.status}:{})}]});return {typing,cursor:r.cursor}}
  /** Sends one file's bytes. Until a post links it, it is private and expires, so a failed upload is safe to repeat. */
  async upload(signal:AbortSignal,channel:string,file:File):Promise<Attachment>{
    if(!this.canWrite("uploadAttachment"))throw new ApiError("unsupported")
    let r:Response
    try{r=await fetch(localPath(this.workspace.apiBase+"/attachments"),{method:"POST",credentials:"same-origin",cache:"no-store",redirect:"error",signal,body:file,headers:{Accept:"application/json","Content-Type":file.type||"application/octet-stream","X-Board-CSRF":this.csrf!,"X-Board-Channel":encodeURIComponent(channel),"X-Board-Filename":encodeURIComponent(file.name)}})}
    catch(e){if(signal.aborted)throw e;throw new ApiError("unavailable")}
    if(!r.ok)throw await refused(r,"unavailable")
    let x:unknown;try{x=await r.json()}catch{return bad()}
    if(obj(x)&&obj(x.attachment))x=x.attachment
    if(!obj(x)||!nonempty(x.id)||!str(x.name)||!str(x.type)||x.size!==file.size)return bad()
    return x as Attachment
  }
  async claim(signal:AbortSignal,id:string):Promise<ClaimProof>{const r=await this.call("claimTask","/tasks/"+idPath(id)+"/claim",signal,{});if(!obj(r)||!obj(r.claim)||!integer(r.claim.epoch)||!nonempty(r.claim.token)||!str(r.claim.until)||!Number.isFinite(Date.parse(r.claim.until)))throw new ApiError("unknownCommit");return r.claim as ClaimProof}
  async renew(signal:AbortSignal,id:string,proof:ClaimProof,actor:string):Promise<ClaimProof>{
    const r=await this.taskAction(signal,id,"renewTask",proof)
    if(!obj(r)||!obj(r.message))throw new ApiError("unknownCommit")
    let m:Message;try{m=message(r.message)}catch{throw new ApiError("unknownCommit")}
    const task=m.task,claim=task?.claim
    if(m.id!==id||task?.state!=="claimed"||task.epoch!==proof.epoch||claim?.actor!==actor||typeof claim.until!=="string"||!Number.isFinite(Date.parse(claim.until))||Date.parse(claim.until)<=Date.now())throw new ApiError("unknownCommit")
    // C2: renewal changes only expiry; epoch and caller's proof token unchanged.
    return {epoch:proof.epoch,token:proof.token,until:claim.until}
  }
  taskAction(signal:AbortSignal,id:string,op:"renewTask"|"completeTask"|"releaseTask",proof:ClaimProof,result?:string){const path={renewTask:"renew",completeTask:"complete",releaseTask:"release"}[op];return this.call(op,"/tasks/"+idPath(id)+"/"+path,signal,{epoch:proof.epoch,token:proof.token,...(result?{result}:{})})}
  private async taskChange(signal:AbortSignal,op:string,id:string,action:string,body:unknown):Promise<Message>{
    const r=await this.call(op,"/tasks/"+idPath(id)+"/"+action,signal,body)
    if(!obj(r)||!obj(r.message))throw new ApiError("unknownCommit")
    let m:Message;try{m=message(r.message)}catch{throw new ApiError("unknownCommit")}
    if(m.id!==id||!m.task)throw new ApiError("unknownCommit")
    return m
  }
  assignTask(signal:AbortSignal,id:string,actor:string|null){return this.taskChange(signal,"assignTask",id,"assign",{for:actor})}
  setTaskNeeds(signal:AbortSignal,id:string,needs:string[]){return this.taskChange(signal,"setTaskNeeds",id,"needs",{needs})}
  cancelTask(signal:AbortSignal,id:string,reason:string){return this.taskChange(signal,"cancelTask",id,"cancel",{reason})}
  reopenTask(signal:AbortSignal,id:string){return this.taskChange(signal,"reopenTask",id,"reopen",{})}
  unblockTask(signal:AbortSignal,id:string){return this.taskChange(signal,"unblockTask",id,"unblock",{})}
  blockTask(signal:AbortSignal,id:string,reason:string,proof?:ClaimProof){return this.taskChange(signal,"blockTask",id,"block",proof?{epoch:proof.epoch,token:proof.token,reason}:{reason})}
  failTask(signal:AbortSignal,id:string,proof:ClaimProof,reason:string){return this.taskChange(signal,"failTask",id,"fail",{epoch:proof.epoch,token:proof.token,reason})}
  createTask(signal:AbortSignal,channel:string,text:string,id:string){return this.call("createTask","/tasks",signal,{channel,text,id})}
  attachmentPath(id:string){if(!this.can("attachment"))throw new ApiError("unsupported");return localPath(this.workspace.apiBase+"/attachments/"+idPath(id))}
  /** The bytes of a picture, typed by what the upload said, since downloads are always untyped. */
  async picture(signal:AbortSignal,file:Attachment):Promise<Blob>{const r=await fetch(this.attachmentPath(file.id),{credentials:"same-origin",redirect:"error",signal});if(!r.ok)throw await refused(r,"unavailable");return new Blob([await r.arrayBuffer()],{type:file.type})}
}
export const requiresReview=(error:unknown)=>error instanceof ApiError&&(error.kind==="unknownCommit"||error.kind==="conflict"||error.kind==="denied")
export function explain(error:unknown):string {
  if(!(error instanceof ApiError))return "Could not load this view. Try again."
  if(error.code==="grant_lockout")return "This change would lock you out of managing workspace grants."
  if(error.code==="invalid_grant")return "Check the channel pattern and allowed actions for each rule."
  if(error.code==="not_in_grant")return "That principal is not on this grant."
  if(error.code==="grant_empty")return "A grant needs at least one principal."
  if(error.code==="grant_not_found")return "That grant no longer exists."
  if(error.code==="invalid_needs")return "Dependencies must be other tasks you can read; a task cannot depend on itself or a canceled task."
  if(error.code==="task_not_owned")return "Only the task owner or a channel manager can make that change."
  if(error.code==="task_claimed")return "This task is claimed; release the claim before changing it."
  if(error.code==="task_blocked")return "This task is already blocked."
  if(error.code==="task_finished")return "This task is finished or claimed and cannot take that change."
  if(error.code==="task_assigned")return "This task is assigned to another actor."
  if(error.code==="claim_lost")return "The claim is no longer yours. Refresh for the current state."
  switch(error.kind){
    case "unsupported":return "This operation is not available on the connected Plasma yet."
    case "signedOut":return "Your session has ended. Sign in again."
    case "denied":return "You do not have permission for this operation."
    case "missing":return "Not found or no longer available."
    case "conflict":return "Someone changed this since you started. The current version is loaded; your text is still here."
    case "tooLarge":return "This is larger than the connected Plasma allows."
    case "invalid":return "The server rejected the input. Check your entry."
    case "unknownCommit":return "Plasma could not confirm the result. The current version is loaded; check it before trying again."
    default:return "Plasma could not respond. Check the connection and try again."
  }
}
