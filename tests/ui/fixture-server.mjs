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
 msg("r1","engineering","Release notes · Winter build\n\n**Ready for review.** The server contracts are pinned. The next step is a clean build and an integration run.",{author:agent,by:{actor:"agent-1"},attachments:[{id:"f1",name:"build-report.txt",type:"text/plain",size:4075},{id:"f2",name:"checks.json",type:"application/json",size:2850}]}),
 msg("r2","engineering","Native HTTP transport\n\nThe stateless protocol and authorization boundary have been tested. We should run the compatibility fixture before opening the API."),
 msg("r3","engineering","Review the SQLite migration",{author:agent,by:{actor:"agent-1"},task:{state:"ready",epoch:0,owner:"person-1",for:null,needs:[],claim:null}}),
 msg("r4","general","Welcome to the workspace\n\nKeep durable decisions here. Use task claims when picking up work."),
 msg("xss","engineering","Unsafe input fixture: <img src='https://invalid.invalid/pixel' onerror='window.bad=true'>")
]
const replies={r1:[
 msg("reply-1","engineering","The **configuration parser** is ready. Here is a small example:\n\n```ts\nconst settings = { port: 8080, secure: true };\nconsole.log(settings);\n```",{author:agent,by:{actor:"agent-1"},re:"r1",thread:"thread-r1"}),
 msg("reply-2","engineering","Patch for the documentation:\n\n```diff\ndiff --git a/config.ts b/config.ts\nindex 83db48f..f735c2d 100644\n--- a/config.ts\n+++ b/config.ts\n@@ -1,2 +1,2 @@\n-const port = 8000;\n+const port = 8080;\n export { port };\n```",{re:"r1",replyTo:"reply-1",thread:"thread-r1"})
]};
const secondary=[msg("other-1","research","Private second workspace fixture",{author:agent,by:{actor:"agent-1"}})]
const summary=(m)=>({message:m,replies:(replies[m.id]??[]).length,last:(replies[m.id]??[]).at(-1)??null});
const operations=["channels","threads","searchThreads","message","tasks","inboxItems","actors","posted","post","edit","delete","markInboxItem","attachment","createTask","claimTask","renewTask","releaseTask","completeTask"];
let signed=true,inject=true,sessionOverride=null,marked=false,delayWorkspace=false;
const recorded=[];
const MIME={".html":"text/html; charset=utf-8",".js":"application/javascript",".css":"text/css",".wasm":"application/wasm",".svg":"image/svg+xml",".png":"image/png"};
function reply(res,data,status=200){res.writeHead(status,{"Content-Type":"application/json","Cache-Control":"no-store"});res.end(JSON.stringify(data))}
function failure(res,status,code){reply(res,{error:{code,message:"Fixture refusal"}},status)}
export async function makeFixture(){
  const server=createServer(async(req,res)=>{
    const u=new URL(req.url,"http://127.0.0.1"),pathname=u.pathname;
    recorded.push({path:pathname,method:req.method,query:u.search});
    if(pathname==="/fixture/session"){return reply(res,sessionOverride??(signed?{state:"signedIn",actor,workspaces:[{id:"w1",name:"Studio",apiBase:"/fixture/w1",operations},{id:"w2",name:"Research",apiBase:"/fixture/w2",operations:["channels","threads","message"]}],csrf:"fixture-only-csrf",signOutUrl:"/fixture/sign-out"}:{state:"signedOut",signInUrl:"/fixture/sign-in",csrf:"fixture-only-csrf"}))}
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
      if(req.method==="POST"){
        if(req.headers["x-board-csrf"]!=="fixture-only-csrf")return failure(res,403,"forbidden")
        let b="";for await(const chunk of req)b+=chunk;let body;try{body=JSON.parse(b)}catch{return failure(res,400,"invalid_request")}
        if(resource==="/messages"){if(body.channel&&body.text){data.unshift(msg(body.id,body.channel,body.text));return reply(res,{message:data[0]})}
          if(body.re&&body.text){const root=data.find(r=>r.id===body.re)||data.find(r=>replies[r.id]?.some(x=>x.id===body.re));if(!root)return failure(res,404,"not_found");const r=msg(body.id,root.channel,body.text,{thread:root.thread,re:root.id,replyTo:body.re===root.id?null:body.re});(replies[root.id]??=[]).push(r);return reply(res,{message:r})}return failure(res,400,"invalid_request")}
        if(resource==="/me/inbox/read"){marked=true;return reply(res,{})}
        if(resource==="/tasks"){
          const created=msg(body.id,body.channel,body.text,{task:{state:"ready",epoch:0,owner:actor.id,for:null,needs:[],claim:null}});data.push(created);return reply(res,{message:created})
        }
        const taskMatch=resource.match(/^\/tasks\/([^/]+)\/(claim|renew|complete|release)$/)
        if(taskMatch){const root=data.find(r=>r.id===taskMatch[1]);if(!root?.task)return failure(res,404,"not_found");const action=taskMatch[2];
          if(action==="claim"){const until=new Date(Date.now()+900000).toISOString();root.task={...root.task,state:"claimed",epoch:root.task.epoch+1,claim:{actor:actor.id,until}};return reply(res,{claim:{epoch:root.task.epoch,token:"fixture-secret-claim-proof",until}})}
          if(body.token!=="fixture-secret-claim-proof"||body.epoch!==root.task.epoch)return failure(res,409,"claim_lost");
          if(action==="renew")root.task={...root.task,claim:{...root.task.claim,until:new Date(Date.parse(root.task.claim.until)+900000).toISOString()}};
          if(action==="complete"||action==="release")root.task={...root.task,state:action==="complete"?"completed":"ready",claim:null,result:body.result??null};
          return reply(res,{message:root})
        }
        return failure(res,501,"unsupported_feature")
      }
      if(resource==="/actors"){const channel=u.searchParams.get("channel");if(w!=="w1"||!["engineering","general","product/design","ops"].includes(channel))return failure(res,404,"channel_not_found");const prefix=(u.searchParams.get("prefix")??"").toLowerCase(),id=u.searchParams.get("id");const list=[{id:"person-1",name:"Alex Morgan",handle:"alex",kind:"person",verified:true},{id:"agent-1",name:"Build worker",handle:"build",kind:"agent",verified:true}];return reply(res,{actors:list.filter(a=>(!id||id===a.id)&&(!prefix||a.name.toLowerCase().includes(prefix)||a.handle.includes(prefix))),next:null})}
      if(resource.startsWith("/posts/")){const key=decodeURIComponent(resource.slice(7)),m=[...data,...data.flatMap(r=>replies[r.id]??[])].find(r=>r.id===key&&r.by?.actor===actor.id);return m?reply(res,{message:m}):failure(res,404,"post_not_found")}
      if(resource==="/channels")return reply(res,{channels:w==="w1"?[{path:"engineering"},{path:"general"},{path:"product/design"},{path:"ops"}]:[{path:"research"}],cursor:"cursor",next:null})
      if(resource==="/threads"){if(w==="w1"&&delayWorkspace)await new Promise(r=>setTimeout(r,300));const filtered=data.filter(x=>(!u.searchParams.get("channel")||x.channel===u.searchParams.get("channel"))&&(!u.searchParams.get("text")||x.text.toLowerCase().includes(u.searchParams.get("text").toLowerCase())));return reply(res,{threads:filtered.map(summary),cursor:"cursor",older:null})}
      if(resource==="/tasks"){const s=u.searchParams.get("state");return reply(res,{tasks:data.filter(r=>r.task&&(s==="all"||s==="open"&&["ready","waiting","claimed","blocked"].includes(r.task.state)||s===r.task.state)).map(summary),cursor:"cursor"})}
      if(resource==="/me/inbox")return reply(res,{items:[{thread:"r1",message:null,first:roots.find(r=>r.id==="r1"),last:replies.r1.at(-1),unread:marked?0:2,unreadTask:null,reasons:["mention","thread"],at:stamp}],unread:marked?0:1,older:null})
      if(resource.startsWith("/messages/")){const id=decodeURIComponent(resource.slice(10));const r=data.find(x=>x.id===id);return r?reply(res,{message:r,replies:replies[id]??[],cursor:"cursor"}):failure(res,404,"message_not_found")}
      if(resource.startsWith("/attachments/")){res.writeHead(200,{"Content-Type":"text/plain","Content-Disposition":"attachment; filename=fixture.txt","Cache-Control":"no-store"});return res.end("synthetic")}
      return failure(res,404,"not_found")
    }
    let file=pathname==="/"? "landing.html":pathname==="/privacy"?"privacy.html":pathname.startsWith("/board/assets/")?pathname.slice(7):pathname.startsWith("/board/")&&/\.(?:png|svg|css)$/.test(pathname)?pathname.slice(7):pathname.startsWith("/board/")?"index.html":null;
    if(!file||file.includes("..")||!/^[-a-zA-Z0-9_./]+$/.test(file)){res.writeHead(404).end();return}
    try{let bytes=await readFile(path.join(dist,file));if(file==="index.html"&&inject)bytes=bytes.toString().replace("</head>",'<meta name="board-session-endpoint" content="/fixture/session"></head>');
      res.writeHead(200,{"Content-Type":MIME[path.extname(file)]??"application/octet-stream","Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Content-Security-Policy":"default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"});res.end(bytes)
    }catch{res.writeHead(404).end()}
  });await new Promise(r=>server.listen(0,"127.0.0.1",r));
  return {origin:"http://127.0.0.1:"+server.address().port,recorded,close:()=>new Promise(r=>server.close(r)),setSigned:v=>signed=v,setInject:v=>inject=v,setSession:v=>sessionOverride=v,setDelay:v=>delayWorkspace=v}
}
