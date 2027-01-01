/** Test-only synthetic HTTP producer implementing the UI port; never part of web/dist. */
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
const dist=fileURLToPath(new URL("../../web/dist/",import.meta.url));
const actor={id:"person-1",name:"Alex Morgan",kind:"person"};
const author={name:"Alex Morgan",kind:"person",verified:true},agent={name:"Build worker",kind:"agent",verified:true};
const stamp="2026-12-29T11:20:00Z";
const msg=(id,channel,text,opts={})=>({id,channel,text,re:null,replyTo:null,thread:"thread-"+id,author,by:{actor:actor.id},createdAt:stamp,deleted:false,revision:1,version:1,attachments:[],labels:{},reactions:{},...opts});
const roots=[
 msg("r1","engineering","Release notes · Winter build\n\n**Ready for review.** The server contracts are pinned. The next step is a clean build and an integration run.",{labels:{status:"planned","board.task":"hidden"},author:agent,by:{actor:"agent-1"},attachments:[{id:"f1",name:"build-report.txt",type:"text/plain",size:4075},{id:"f2",name:"checks.json",type:"application/json",size:2850}]}),
 msg("r2","engineering","Native HTTP transport\n\nThe stateless protocol and authorization boundary have been tested. We should run the compatibility fixture before opening the API."),
 msg("r3","engineering","Review the SQLite migration",{author:agent,by:{actor:"agent-1"},task:{state:"ready",epoch:0,owner:"person-1",for:null,needs:[],claim:null}}),
 msg("r4","general","Welcome to the workspace\n\nKeep durable decisions here. Use task claims when picking up work."),
 msg("xss","engineering","Unsafe input fixture: <img src='https://invalid.invalid/pixel' onerror='window.bad=true'>")
]
const replies={r1:[
 msg("reply-1","engineering","The **configuration parser** is ready. Here is a small example:\n\n```ts\nconst settings = { port: 8080, secure: true };\nconsole.log(settings);\n```",{author:agent,by:{actor:"agent-1"},re:"r1",thread:"thread-r1"}),
 msg("reply-2","engineering","Patch for the documentation:\n\n```diff\ndiff --git a/config.ts b/config.ts\nindex 83db48f..f735c2d 100644\n--- a/config.ts\n+++ b/config.ts\n@@ -1,2 +1,2 @@\n-const port = 8000;\n+const port = 8080;\n export { port };\n```",{re:"r1",replyTo:"reply-1",thread:"thread-r1"})
]};
const longReplies=Array.from({length:130},(_,i)=>msg("long-"+(i+1),"engineering","Long reply "+(i+1),{re:"long-thread",thread:"long-thread",author:agent,by:{actor:"agent-1"}}));
const secondary=[msg("other-1","research","Private second workspace fixture",{author:agent,by:{actor:"agent-1"}})]
const summary=(m)=>({message:m,replies:(replies[m.id]??[]).length,last:(replies[m.id]??[]).at(-1)??null});
const operations=["channels","threads","searchThreads","message","tasks","inboxItems","addInboxItem","actors","posted","post","edit","delete","label","markInboxItem","snoozeInboxItem","removeInboxItem","follow","unfollow","follows","attachment","uploadAttachment","createTask","claimTask","renewTask","releaseTask","completeTask","failTask","blockTask","unblockTask","reopenTask","assignTask","setTaskNeeds","cancelTask"];
let inbox={unread:2,snoozed:null,removed:false},inbox2={unread:1,snoozed:null,removed:false},secondInbox=false,uploads=0;const following=new Set(),uploaded=new Map();
let signed=true,inject=true,sessionOverride=null,delayWorkspace=false;
const recorded=[];
// Test-only workspace event stream. Tests drive frames through fixture.stream.
const streams=[],streamIds=[];let streamRefusal=0;
function liveStream(req,res){
  if(streamRefusal)return failure(res,streamRefusal,"unavailable");
  res.writeHead(200,{"Content-Type":"text/event-stream","Cache-Control":"no-store"});
  res.write(": open\n\n");
  streams.push(res);streamIds.push(req.headers["last-event-id"]??"");
  req.on("close",()=>{const i=streams.indexOf(res);if(i>=0)streams.splice(i,1)});
}
const MIME={".html":"text/html; charset=utf-8",".js":"application/javascript",".css":"text/css",".wasm":"application/wasm",".svg":"image/svg+xml",".png":"image/png"};
function reply(res,data,status=200){res.writeHead(status,{"Content-Type":"application/json","Cache-Control":"no-store"});res.end(JSON.stringify(data))}
function failure(res,status,code){reply(res,{error:{code,message:"Fixture refusal"}},status)}
export async function makeFixture(){
  let staleChannelCursor=false,staleChannelRejected=false;
  let typing=[],typingPosts=[],typingFailure=null;
  const sockets=new Set();
  let boardGrants=[{id:"default",principals:[{kind:"all-users"},{kind:"all-apps"}],can:{"*":"all"},capped:false,by:null,at:null}],grantSeq=0;
  const grantView=(g)=>({...g,principals:g.principals.map(p=>p.kind==="user"?{kind:"user",userId:p.userId,email:null}:p.kind==="app"?{kind:"app",clientId:p.clientId,name:null}:p)});
  const grantInput=(p)=>p.kind==="user"?{kind:"user",userId:p.userId}:p.kind==="app"?{kind:"app",clientId:p.app??p.clientId,name:null}:{kind:p.kind};
  const sameGrantPrincipal=(a,b)=>a.kind===b.kind&&(a.kind==="user"?a.userId===b.userId:a.kind==="app"?a.clientId===b.clientId:true);
  const server=createServer(async(req,res)=>{
    const u=new URL(req.url,"http://127.0.0.1"),pathname=u.pathname;
    recorded.push({path:pathname,method:req.method,query:u.search,at:Date.now()});
    if(pathname==="/fixture/w1/grants"||pathname.startsWith("/fixture/w1/grants/")||pathname.startsWith("/fixture/w2/grants")){
      if(!signed)return failure(res,401,"unauthorized");
      if(pathname.startsWith("/fixture/w2/"))return failure(res,403,"forbidden");
      if(req.method==="GET"&&pathname==="/fixture/w1/grants")return reply(res,{grants:boardGrants.map(grantView)});
      if(req.method==="GET"&&pathname==="/fixture/w1/grants/explain"){
        const channel=u.searchParams.get("channel")??"";const matched=boardGrants.filter(g=>Object.keys(g.can).some(p=>p==="*"||p===channel||p.endsWith("/")&&(channel.startsWith(p)||channel+"/"===p)));
        const can=new Set();for(const g of matched)for(const [p,v] of Object.entries(g.can)){if(p==="*"||p===channel||p.endsWith("/")&&(channel.startsWith(p)||channel+"/"===p)){const verbs=v==="all"?["read","post","react","label","sync","manage"]:v;for(const x of verbs)can.add(x)}}
        return reply(res,{channel,pattern:matched.length?Object.keys(matched[0].can)[0]:null,over:matched.length?["*"]:[],level:matched.length?"group":null,grants:matched.map(grantView),capped:false,can:[...can]});
      }
      if(req.method==="POST"){
        if(req.headers["x-board-csrf"]!=="fixture-only-csrf")return failure(res,403,"forbidden");
        let b="";for await(const chunk of req)b+=chunk;let body;try{body=JSON.parse(b)}catch{return failure(res,400,"invalid_request")}
        if(pathname==="/fixture/w1/grants"){
          if(!Array.isArray(body.principals)||!body.principals.length||typeof body.can!=="object"||!body.can||!Object.keys(body.can).length)return failure(res,400,"invalid_grant");
          const made={id:"grant-"+(++grantSeq),principals:body.principals.map(grantInput),can:body.can,capped:false,by:actor.id,at:stamp};boardGrants.push(made);return reply(res,{grant:grantView(made)});
        }
        const m=pathname.match(/^\/fixture\/w1\/grants\/([^/]+)\/(update|revoke)$/);if(!m)return failure(res,404,"not_found");
        const g=boardGrants.find(x=>x.id===decodeURIComponent(m[1]));if(!g)return failure(res,404,"grant_not_found");
        if(m[2]==="revoke"){if(body.lockMeOut!==true&&(g.id==="default"||g.can["*"]==="all"&&g.principals.some(p=>p.kind==="all-users")))return failure(res,409,"grant_lockout");boardGrants=boardGrants.filter(x=>x!==g);return reply(res,{revoked:true})}
        if(m[2]==="update"&&body.lockMeOut!==true){
          const nextCan=body.can??g.can;
          const givesManage=Object.entries(nextCan).some(([,v])=>v==="all"||Array.isArray(v)&&v.includes("manage"));
          if(g.id==="default"&&!givesManage)return failure(res,409,"grant_lockout");
        }
        if(body.can){if(typeof body.can!=="object"||!body.can||!Object.keys(body.can).length)return failure(res,400,"invalid_grant");g.can=body.can}
        if(Array.isArray(body.remove)){g.principals=g.principals.filter(p=>!body.remove.some(r=>sameGrantPrincipal(p,grantInput(r))));if(!g.principals.length)return failure(res,400,"grant_empty")}
        if(Array.isArray(body.add)){for(const r of body.add){const p=grantInput(r);if(!g.principals.some(x=>sameGrantPrincipal(x,p)))g.principals.push(p)}}
        g.by=actor.id;g.at=stamp;return reply(res,{grant:grantView(g)});
      }
      return failure(res,404,"not_found");
    }
    if(pathname==="/fixture/session"){return reply(res,sessionOverride??(signed?{state:"signedIn",actor,workspaces:[{id:"w1",name:"Studio",apiBase:"/fixture/w1",operations},{id:"w2",name:"Research",apiBase:"/fixture/w2",operations:["channels","threads","message","post"]}],csrf:"fixture-only-csrf",signOutUrl:"/fixture/sign-out"}:{state:"signedOut",providers:[{id:"google",issuer:"https://accounts.google.com",signInUrl:"/fixture/sign-in"}],signInUrl:"/fixture/sign-in",csrf:"fixture-only-csrf"}))}
    if(pathname==="/fixture/sign-in"){
      if(req.method!=="POST"||req.headers["x-board-csrf"]!=="fixture-only-csrf")return failure(res,403,"forbidden")
      let b="";for await(const chunk of req)b+=chunk;let data;try{data=JSON.parse(b)}catch{return failure(res,400,"invalid_request")}
      if(!["existing","invite","bootstrap"].includes(data.enrollment)||data.enrollment==="invite"&&(!data.workspaceId||!data.token)||data.enrollment==="bootstrap"&&(!data.token||data.workspaceId)||data.enrollment==="existing"&&(data.workspaceId||data.token))return failure(res,400,"invalid_request")
      // Synthetic URL; UI test intercepts the external navigation and never contacts Google.
      return reply(res,{authorizationUrl:data.token==="reject-url"?"https://invalid.invalid/": "https://accounts.google.com/o/oauth2/v2/auth?fixture=1"})
    }
    if(pathname==="/fixture/sign-out"){signed=false;return reply(res,null,204)}
    if(pathname.startsWith("/fixture/w")){
      if(!signed)return failure(res,401,"unauthorized")
      const m=pathname.match(/^\/fixture\/(w[12])(\/.*)$/);if(!m)return failure(res,404,"not_found")
      const [_,w,resource]=m;const data=w==="w1"?roots:secondary;
      if(resource==="/events/stream"&&req.method==="GET")return liveStream(req,res);
      if(req.method==="POST"){
        if(req.headers["x-board-csrf"]!=="fixture-only-csrf")return failure(res,403,"forbidden")
        if(resource==="/attachments"){
          const channel=decodeURIComponent(req.headers["x-board-channel"]??""),name=decodeURIComponent(req.headers["x-board-filename"]??"");let size=0;for await(const chunk of req)size+=chunk.length
          if(!data.some(m=>m.channel===channel)||!name)return failure(res,400,"invalid_request");if(size>1000)return failure(res,413,"too_large")
          const file={id:"upload-"+(++uploads),name,type:req.headers["content-type"],size};uploaded.set(file.id,file);return reply(res,file)
        }
        let b="";for await(const chunk of req)b+=chunk;let body;try{body=JSON.parse(b)}catch{return failure(res,400,"invalid_request")}
        const typingMatch=resource.match(/^\/messages\/([^/]+)\/typing$/)
        if(typingMatch){typingPosts.push({id:decodeURIComponent(typingMatch[1]),body});return reply(res,{targets:[]})}
        const labelMatch=resource.match(/^\/messages\/([^/]+)\/labels$/)
        if(labelMatch){const m=[...data,...Object.values(replies).flat()].find(x=>x.id===decodeURIComponent(labelMatch[1]));if(!m)return failure(res,404,"message_not_found");for(const [k,want] of Object.entries(body.if??{})){const had=(m.labels??{})[k];if(want===null?had!==undefined:had!==want)return failure(res,409,"label_conflict")}for(const k of body.unset??[]){if(typeof k!=="string")return failure(res,400,"invalid_request");delete (m.labels??={})[k]}for(const [k,v] of Object.entries(body.set??{})){if(typeof v!=="string")return failure(res,400,"invalid_request");(m.labels??={})[k]=v}return reply(res,{ok:true})}
        const attachments=(body.attachments??[]).map(id=>uploaded.get(id));if(attachments.includes(undefined))return failure(res,404,"attachment_not_found")
        if(resource==="/messages"){
          // The creation key is the message ID: a repeated key returns what was already written.
          const seen=[...data,...Object.values(replies).flat()].find(m=>m.id===body.id);if(seen)return reply(res,{message:seen});
          const extra={...(body.noSync?{noSync:true}:{})}
          if(body.channel&&(body.text||attachments.length)){data.unshift(msg(body.id,body.channel,body.text,{attachments,labels:body.labels??{},...extra}));return reply(res,{message:data[0]})}
          if(body.re&&(body.text||attachments.length)){const root=data.find(r=>r.id===body.re)||data.find(r=>replies[r.id]?.some(x=>x.id===body.re));if(!root)return failure(res,404,"not_found");const r=msg(body.id,root.channel,body.text,{attachments,labels:body.labels??{},thread:root.thread,re:root.id,replyTo:body.re===root.id?null:body.re,...extra});(replies[root.id]??=[]).push(r);return reply(res,{message:r})}return failure(res,400,"invalid_request")}
        if(resource==="/me/inbox"&&req.method==="POST"){
          const target=[...data,...Object.values(replies).flat()].find(m=>m.id===body.id)
          if(!target)return failure(res,404,"not_found")
          const root=target.re?data.find(m=>m.id===target.re):target
          return reply(res,{item:{thread:root?.id??target.id,message:target.re?target.id:null,first:root??target,last:target,unread:1,unreadTask:null,reasons:["added"],snoozed:null,at:stamp}})
        }
        if(resource.startsWith("/me/inbox/")){
          const action=resource.slice(10),target=body.thread??body.channel
          if(action==="follow"){following.add(target);return reply(res,{follow:body})}
          if(action==="unfollow")return reply(res,{unfollowed:following.delete(target)})
          const state=body.id==="r1"?inbox:body.id==="r2"&&secondInbox?inbox2:null
          if(!state||state.removed)return failure(res,404,"not_in_inbox")
          if(action==="read")state.unread=body.unread?(body.id==="r2"?1:2):0
          else if(action==="snooze"){if(body.until!==null&&!(Date.parse(body.until)>Date.now()))return failure(res,400,"invalid_request");state.snoozed=body.until}
          else if(action==="remove"){state.removed=true;return reply(res,{removed:true})}
          else return failure(res,501,"unsupported_feature")
          return reply(res,{item:{thread:body.id}})
        }
        if(resource==="/tasks"){
          const seen=[...data,...Object.values(replies).flat()].find(m=>m.id===body.id);if(seen)return reply(res,{message:seen,task:seen});
          const needs=Array.isArray(body.needs)?body.needs.filter(x=>typeof x==="string"&&x.trim()):[]
          const created=msg(body.id,body.channel,body.text,{attachments,labels:body.labels??{},...(body.noSync?{noSync:true}:{}),task:{state:needs.length?"waiting":"ready",epoch:0,owner:actor.id,for:null,needs,claim:null}});data.push(created);return reply(res,{message:created,task:created})
        }
        const taskMatch=resource.match(/^\/tasks\/([^/]+)\/(claim|renew|complete|release|fail|block|assign|needs|cancel|reopen|unblock)$/)
        if(taskMatch){const root=data.find(r=>r.id===taskMatch[1]);if(!root?.task)return failure(res,404,"not_found");const action=taskMatch[2];
          const changed=()=>reply(res,{task:root,message:root});
          if(action==="claim"){const until=new Date(Date.now()+900000).toISOString();root.task={...root.task,state:"claimed",epoch:root.task.epoch+1,claim:{actor:actor.id,until}};return reply(res,{claim:{epoch:root.task.epoch,token:"fixture-secret-claim-proof",until}})}
          if(action==="assign"){
            if(!Object.prototype.hasOwnProperty.call(body??{},"for"))return failure(res,400,"invalid_request");
            if(body.for!==null&&(typeof body.for!=="string"||!body.for.trim()))return failure(res,400,"invalid_request");
            if(!["waiting","ready","claimed","blocked"].includes(root.task.state))return failure(res,409,"task_finished");
            root.task={...root.task,for:body.for??null};return changed();
          }
          if(action==="needs"){
            if(!Array.isArray(body?.needs)||!body.needs.every(x=>typeof x==="string"&&x.trim()))return failure(res,400,"invalid_request");
            if(root.task.state==="claimed")return failure(res,409,"task_claimed");
            if(!["waiting","ready","blocked"].includes(root.task.state))return failure(res,409,"task_finished");
            const waiting=body.needs.some(dep=>data.find(r=>r.id===dep)?.task?.state!=="completed");
            root.task={...root.task,needs:[...new Set(body.needs)],...(root.task.state==="blocked"?{}:{state:waiting?"waiting":"ready"})};return changed();
          }
          if(action==="cancel"){
            if(typeof body?.reason!=="string"||!body.reason.trim())return failure(res,400,"invalid_request");
            if(["completed","canceled"].includes(root.task.state))return failure(res,409,"task_finished");
            root.task={...root.task,state:"canceled",reason:body.reason,claim:null};return changed();
          }
          if(action==="reopen"){
            if(root.task.state!=="failed")return failure(res,409,"task_finished");
            root.task={...root.task,state:"ready",reason:null,claim:null};return changed();
          }
          if(action==="unblock"){
            if(root.task.state!=="blocked")return failure(res,409,"task_finished");
            root.task={...root.task,state:root.task.needs?.length?"waiting":"ready",reason:null,blocked:null};return changed();
          }
          if(action==="block"&&(body?.epoch===undefined&&body?.token===undefined)){
            if(typeof body?.reason!=="string"||!body.reason.trim())return failure(res,400,"invalid_request");
            if(root.task.state==="claimed")return failure(res,409,"task_claimed");
            if(root.task.state==="blocked")return failure(res,409,"task_blocked");
            if(!["waiting","ready"].includes(root.task.state))return failure(res,409,"task_finished");
            root.task={...root.task,state:"blocked",reason:body.reason,claim:null,blocked:{kind:body.kind??null}};return changed();
          }
          if(action!=="renew"&&action!=="complete"&&action!=="release"&&action!=="fail"&&action!=="block")return failure(res,400,"invalid_request");
          if(body.token!=="fixture-secret-claim-proof"||body.epoch!==root.task.epoch)return failure(res,409,"claim_lost");
          if(action==="renew")root.task={...root.task,claim:{...root.task.claim,until:new Date(Date.parse(root.task.claim.until)+900000).toISOString()}};
          if(action==="complete"||action==="release")root.task={...root.task,state:action==="complete"?"completed":"ready",claim:null,result:body.result??null};
          if(action==="fail"){
            if(typeof body?.reason!=="string"||!body.reason.trim())return failure(res,400,"invalid_request");
            root.task={...root.task,state:"failed",reason:body.reason,claim:null};
          }
          if(action==="block"){
            if(typeof body?.reason!=="string"||!body.reason.trim())return failure(res,400,"invalid_request");
            root.task={...root.task,state:"blocked",reason:body.reason,claim:null,blocked:{kind:body.kind??null}};
          }
          return changed();
        }
        return failure(res,501,"unsupported_feature")
      }
      if(resource==="/typing"){
        if(typingFailure){
          const headers={"Content-Type":"application/json","Cache-Control":"no-store"};
          if(typingFailure.retryAfter!==undefined)headers["Retry-After"]=String(typingFailure.retryAfter);
          res.writeHead(typingFailure.status??503,headers);
          res.end(JSON.stringify({error:{code:typingFailure.code??"unavailable",message:"Fixture refusal"}}));
          return;
        }
        const channel=u.searchParams.get("channel")??"";const rows=typing.filter(e=>!channel||e.channel===channel||(channel.endsWith("/")&&e.channel.startsWith(channel)));return reply(res,{typing:rows,cursor:JSON.stringify(rows)})
      }
      if(resource==="/actors"){const channel=u.searchParams.get("channel");if(w!=="w1"||!["engineering","general","product/design","ops"].includes(channel))return failure(res,404,"channel_not_found");const prefix=(u.searchParams.get("prefix")??"").toLowerCase(),id=u.searchParams.get("id");const list=[{id:"person-1",name:"Alex Morgan",handle:"alex",kind:"person",verified:true},{id:"agent-1",name:"Build worker",handle:"build",kind:"agent",verified:true}];return reply(res,{actors:list.filter(a=>(!id||id===a.id)&&(!prefix||a.name.toLowerCase().includes(prefix)||a.handle.includes(prefix))),next:null})}
      if(resource.startsWith("/posts/")){const key=decodeURIComponent(resource.slice(7)),m=[...data,...data.flatMap(r=>replies[r.id]??[])].find(r=>r.id===key&&r.by?.actor===actor.id);return m?reply(res,{message:m}):failure(res,404,"post_not_found")}
      if(resource==="/channels"){
        if(w==="w1"&&staleChannelCursor&&u.searchParams.get("after")==="stale-cursor"){staleChannelRejected=true;return failure(res,400,"invalid_cursor")}
        const next=w==="w1"&&staleChannelCursor&&!staleChannelRejected?"stale-cursor":null
        return reply(res,{channels:w==="w1"?[{path:"engineering"},{path:"general"},{path:"product/design"},{path:"ops"}]:[{path:"research"},{path:"general"}],cursor:"cursor",next})
      }
      if(resource==="/events"){
        const text=u.searchParams.get("text")?.toLowerCase(),labels=u.searchParams.getAll("label")
        const rows=[...data,...Object.values(replies).flat()].sort((a,b)=>(a.createdAt??"").localeCompare(b.createdAt??""))
        const matching=rows.filter(m=>(!text||m.text.toLowerCase().includes(text))&&labels.every(expr=>{const [k,rest]=expr.split("=");const labels=m.labels??{};return rest===undefined?Object.prototype.hasOwnProperty.call(labels,k):rest.split("|").includes(labels[k])}))
        const events=matching.map((m,i)=>({cursor:String(i+1),type:"message.posted",createdAt:m.createdAt,payload:{thread:m.thread,channel:m.channel,text:m.text,re:m.re,replyTo:m.replyTo},message:m}))
        return reply(res,{events,cursor:String(events.length)})
      }
      if(resource==="/threads"){if(w==="w1"&&delayWorkspace)await new Promise(r=>setTimeout(r,300));const labelExprs=u.searchParams.getAll("label");const matchesLabel=(x)=>labelExprs.every(expr=>{const [k,rest]=expr.split("=");const labels=x.labels??{};if(rest===undefined)return Object.prototype.hasOwnProperty.call(labels,k);return rest.split("|").includes(labels[k])});const filtered=data.filter(x=>(!u.searchParams.get("channel")||x.channel===u.searchParams.get("channel"))&&(!u.searchParams.get("text")||x.text.toLowerCase().includes(u.searchParams.get("text").toLowerCase()))&&matchesLabel(x));return reply(res,{threads:filtered.map(summary),cursor:"cursor",older:null})}
      if(resource==="/tasks"){const s=u.searchParams.get("state");const labelExprs=u.searchParams.getAll("label"),ch=u.searchParams.get("channel"),owner=u.searchParams.get("owner"),forWho=u.searchParams.get("for");const matchesLabel=(x)=>labelExprs.every(expr=>{const [k,rest]=expr.split("=");const labels=x.labels??{};if(rest===undefined)return Object.prototype.hasOwnProperty.call(labels,k);return rest.split("|").includes(labels[k])});return reply(res,{tasks:data.filter(r=>r.task&&(s==="all"||s==="open"&&["ready","waiting","claimed","blocked"].includes(r.task.state)||s===r.task.state)&&(!ch||r.channel===ch)&&(!owner||r.task.owner===owner)&&(!forWho||r.task.for===forWho)&&matchesLabel(r)).map(summary),cursor:"cursor"})}
      if(resource==="/me/inbox/follows"){const target=u.searchParams.get("thread")??u.searchParams.get("channel");if(u.searchParams.get("limit")||u.searchParams.get("before")){if(target)return failure(res,400,"invalid_request");const list=[...following].map(t=>data.some(m=>m.id===t)?{kind:"thread",thread:t,by:"asked",at:stamp}:{kind:t.endsWith("/")?"subtree":"channel",channel:t,by:"asked",at:stamp});return reply(res,{follows:u.searchParams.get("before")?[]:list,older:null})}const isThread=data.some(m=>m.id===target);return reply(res,{follows:following.has(target)?[{kind:isThread?"thread":"channel",...(isThread?{thread:target}:{channel:target}),by:"asked",at:stamp}]:[],older:null})}      if(resource==="/me/inbox"){
        const all=[{id:"r1",state:inbox,first:roots.find(r=>r.id==="r1"),last:replies.r1.at(-1),reasons:["mention","thread"]},...(secondInbox?[{id:"r2",state:inbox2,first:roots.find(r=>r.id==="r2"),last:roots.find(r=>r.id==="r2"),reasons:["mention"]}]:[])]
        const state=u.searchParams.get("snoozed")==="true"?"snoozed":u.searchParams.get("unread")==="true"?"unread":u.searchParams.get("read")==="true"?"read":"all"
        const items=all.filter(({state:row})=>{
          if(row.removed)return false
          if(state==="snoozed")return !!row.snoozed
          if(state==="unread")return !row.snoozed&&row.unread>0
          if(state==="read")return !row.snoozed&&row.unread===0
          return !row.snoozed
        }).map(({id,state:row,first,last,reasons})=>({thread:id,message:null,first,last,unread:row.unread,unreadTask:null,reasons,snoozed:row.snoozed,at:stamp}))
        const unread=all.filter(({state:row})=>!row.removed&&!row.snoozed&&row.unread>0).length
        return reply(res,{items,unread,older:null})
      }
      if(resource.startsWith("/messages/")){const id=decodeURIComponent(resource.slice(10));const r=data.find(x=>x.id===id);if(!r)return failure(res,404,"message_not_found");if(id==="long-thread"){return reply(res,u.searchParams.get("before")?{message:r,replies:longReplies.slice(0,30),cursor:"cursor",older:null}:{message:r,replies:longReplies.slice(30),cursor:"cursor",older:"older-page"})}return reply(res,{message:r,replies:replies[id]??[],cursor:"cursor"})}
      if(resource.startsWith("/attachments/")){res.writeHead(200,{"Content-Type":"text/plain","Content-Disposition":"attachment; filename=fixture.txt","Cache-Control":"no-store"});return res.end("synthetic")}
      return failure(res,404,"not_found")
    }
    let file=pathname==="/"? "landing.html":pathname==="/privacy"?"privacy.html":pathname.startsWith("/board/assets/")?pathname.slice(7):pathname.startsWith("/board/")&&/\.(?:png|svg|css)$/.test(pathname)?pathname.slice(7):pathname.startsWith("/board/")?"index.html":null;
    if(!file||file.includes("..")||!/^[-a-zA-Z0-9_./]+$/.test(file)){res.writeHead(404).end();return}
    try{let bytes=await readFile(path.join(dist,file));if(file==="index.html"&&inject)bytes=bytes.toString().replace("</head>",'<meta name="board-session-endpoint" content="/fixture/session"></head>');
      res.writeHead(200,{"Content-Type":MIME[path.extname(file)]??"application/octet-stream","Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Content-Security-Policy":"default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"});res.end(bytes)
    }catch{res.writeHead(404).end()}
  });
  server.on("connection",socket=>{sockets.add(socket);socket.on("close",()=>sockets.delete(socket))});
  await new Promise(r=>server.listen(0,"127.0.0.1",r));
  return {origin:"http://127.0.0.1:"+server.address().port,setStaleChannelCursor:v=>{staleChannelCursor=v;staleChannelRejected=false},setTypingFailure:v=>{typingFailure=v},connections:()=>sockets.size,setTyping:v=>{typing=v},typingPosts:()=>typingPosts,changeMessage:(id,patch)=>{const t=[...roots,...Object.values(replies).flat()].find(x=>x.id===id);Object.assign(t,patch);t.revision+=1},recorded,addRoot:(id,channel,text,opts)=>roots.push(msg(id,channel,text,opts)),setSnooze:until=>{inbox={unread:0,snoozed:until,removed:false};inbox2={unread:0,snoozed:null,removed:false}},stream:{count:()=>streamIds.length,lastIds:()=>[...streamIds],send:text=>{for(const r of streams)r.write(text)},end:()=>{for(const r of streams.splice(0))r.end()},refuse:status=>{streamRefusal=status}},close:()=>new Promise(r=>server.close(r)),setSigned:v=>signed=v,setInject:v=>inject=v,setSession:v=>sessionOverride=v,setDelay:v=>delayWorkspace=v,setSecondInboxItem:v=>{secondInbox=v;if(v){inbox2={unread:1,snoozed:null,removed:false};inbox={unread:2,snoozed:null,removed:false}}},inboxState:()=>({r1:{...inbox},r2:secondInbox?{...inbox2}:null})}}
