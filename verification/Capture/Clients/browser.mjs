/** Actual Playwright Chromium against locally launched immutable listener/web.
 * Google provider is the established signed synthetic fixture, never real Google.
 * Stdout is private recorder protocol: only sanitized observations + transient
 * synthetic identity map for the independent DB observer. No bearer/cookie/CSRF. */
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {createInterface} from 'node:readline';
import {resolve} from 'node:path';
const [repo,origin]=process.argv.slice(2);
assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(origin));
const require=createRequire(resolve(process.env.F14_PLAYWRIGHT_ROOT||resolve(repo,'web'),'package.json'));
const playwrightVersion=require('@playwright/test/package.json').version;
const {chromium}=require('@playwright/test');
const input=createInterface({input:process.stdin,crlfDelay:Infinity})[Symbol.asyncIterator]();
const proof=(await input.next()).value;assert(/^[A-Za-z0-9_-]{43}$/.test(proof));
const emit=x=>process.stdout.write(JSON.stringify(x)+'\n');
const maps={workspace:new Map(),channel:new Map(),actor:new Map(),message:new Map(),key:new Map()};
const sym=(kind,id)=>id==null?null:(maps[kind].has(id)?maps[kind].get(id):((maps[kind].set(id,maps[kind].size+(kind==='actor'?11:1))),maps[kind].get(id)));
const textAllow=new Set(['F14 root · actual Chromium','F14 reply · actual Chromium','F14 keyed message','F14 conflicting keyed message','F14 edited root']);
const safeText=t=>{assert.equal(typeof t,'string');assert(textAllow.has(t)||t==='','unexpected text, not recorded');return t};
const message=m=>({id:sym('message',m.id),channel:m.channel,root:sym('message',m.re),replyTo:sym('message',m.replyTo),actor:sym('actor',m.author?.id??m.by?.actor),text:safeText(m.text),revision:m.revision,version:m.version,deleted:!!m.deleted});
const bodyView=b=>({...(b.error?{error:{code:b.error.code}}:{}),...(b.message?{message:message(b.message)}:{}),...(Array.isArray(b.replies)?{replies:b.replies.map(message)}:{}),...(Array.isArray(b.messages)?{messages:b.messages.map(message)}:{}),...(Array.isArray(b.threads)?{threads:b.threads.map(t=>message(t.message))}:{}),...(b.channel?{channel:{id:sym('channel',b.channel.id),path:b.channel.path}}:{}),...(Array.isArray(b.channels)?{channels:b.channels.map(c=>({id:sym('channel',c.id),path:c.path}))}:{}),...(Object.hasOwn(b,'older')?{olderPresent:b.older!=null}:{}),...(Object.hasOwn(b,'cursor')?{cursorPresent:b.cursor!=null}:{})});
function identify(req){
 const url=new URL(req.url()); if(url.origin!==origin)return null;
 const m=url.pathname.match(/^\/workspaces\/([^/]+)\/(channels|messages|posts|threads)(?:\/([^/]+))?(?:\/(edit|delete|reactions))?$/);if(!m)return null;
 const [,workspace,resource,id,verb]=m,method=req.method(); if(!['GET','POST'].includes(method))return null;
 const args={workspace:sym('workspace',workspace),method,resource}; if(id)args.id=sym('message',decodeURIComponent(id));if(verb)args.action=verb;
 const q=url.searchParams;if(q.has('channel'))args.channel=q.get('channel');if(q.has('limit'))args.limit=Number(q.get('limit'));if(q.has('before'))args.beforePresent=true;if(q.has('after'))args.afterPresent=true;
 if(method==='POST'){
   const b=req.postDataJSON()??{};
   if(b.channel!==undefined)args.channel=b.channel;if(b.path!==undefined)args.channel=b.path;
   if(b.text!==undefined)args.text=safeText(b.text);if(b.id!==undefined)args.symbolicRequestKey=sym('key',b.id);
   if(b.re!==undefined)args.root=sym('message',b.re);if(b.after!==undefined)args.after=sym('message',b.after);
   if(b.revision!==undefined)args.revision=b.revision;
   const header=req.headers()['idempotency-key'];if(header)args.symbolicRequestKey=sym('key',header);
 }
 return {operation:method==='POST'?(verb?`message.${verb}`:resource==='messages'?(args.root?'message.reply':'message.create'):'channel.create'):`${resource}.read`,args};
}
const active=new Map(),done=[],tasks=new Set();let serial=0,seq=0,failed=null,actor=null,enabled=false;
const record=(kind,op,extra={})=>emit({record:{sequence:++seq,kind,opId:op.id,operation:op.operation,args:kind==='invocation'?op.args:{},observation:extra.observation??{},knowledge:extra.knowledge??null,decisionTime:null,happensAfter:kind==='invocation'?[...done]:[],callerActor:actor}});
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:['--no-sandbox','--disable-dev-shm-usage']});
try {
 const context=await browser.newContext({viewport:{width:1280,height:850}}),p=await context.newPage();
 await p.route('**/*',async r=>{const u=new URL(r.request().url());if(u.origin===origin||u.protocol==='data:')return r.continue();if(u.origin==='https://accounts.google.com'){
   const state=u.searchParams.get('state');assert(state);return r.fulfill({status:302,headers:{location:origin+'/auth/google/callback?'+new URLSearchParams({state,code:'owner'})}});
 }return r.abort();});
 p.on('request',req=>{if(!enabled)return;try{const info=identify(req);if(info){const op={...info,id:`op${++serial}`};active.set(req,op);record('invocation',op);}}catch(e){failed=e;}});
 p.on('response',resp=>{const req=resp.request(),op=active.get(req);if(!op)return;const t=(async()=>{try{
   const status=resp.status();let view={};try{view=bodyView(await resp.json());}catch(e){if(status===200||status===201)throw e;view={nonJson:true};}
   const knowledge=status>=200&&status<300?'success':view.error?.code==='unknown_commit'?'unknownCommit':status>=500?'inconclusive':'denial';
   record('response',op,{observation:{scope:'actual browser HTTP response',status,...view},knowledge});done.push(op.id);active.delete(req);
 }catch(e){failed=e;}})();tasks.add(t);t.finally(()=>tasks.delete(t));});
 p.on('requestfailed',req=>{const op=active.get(req);if(!op)return;record('response',op,{observation:{scope:'browser transport failure; no response'},knowledge:req.method()==='POST'?'unknownCommit':'inconclusive'});done.push(op.id);active.delete(req);});
 async function drain(){for(let j=0;j<20;j++){await Promise.all([...tasks]);if(!active.size)break;await p.waitForTimeout(100);}if(failed)throw failed;assert.equal(active.size,0,'incomplete capture');}
 await p.goto(origin+'/board/sign-in');await p.getByLabel('Sign-in method').selectOption('bootstrap');await p.getByLabel('One-time setup token').fill(proof);await p.getByRole('button',{name:'Continue with Google'}).click();await p.getByRole('heading',{name:'Workspaces'}).waitFor({timeout:30000});
 const session=await p.evaluate(async()=>await (await fetch('/api/session',{credentials:'same-origin',cache:'no-store'})).json());assert.equal(session.state,'signedIn');assert.equal(session.workspaces.length,1);
 const ws=session.workspaces[0];actor=sym('actor',session.actor.id);sym('workspace',ws.id);
 // Bootstrap channel before the measured history: its real creation changes
 // the auth epoch, and UI background reads may overlap that change. Initial
 // independent DB readback is taken after bootstrap; don't invent epochs.
 await p.getByRole('link',{name:ws.name}).click();await p.getByRole('button',{name:'Create channel'}).click();await p.getByRole('textbox',{name:'Channel path'}).fill('f14-live');await p.getByRole('button',{name:'Create channel',exact:true}).click();await p.getByRole('heading',{name:/f14-live/}).waitFor();
 emit({control:'authenticated',browserVersion:browser.version(),playwrightVersion,workspace:ws.id,actorId:session.actor.id,identityMap:Object.fromEntries(Object.entries(maps).map(([k,v])=>[k,[...v]]))});assert.equal((await input.next()).value,'GO');enabled=true;
 await p.getByRole('button',{name:'New thread'}).click();await p.getByRole('textbox',{name:'Start a thread'}).fill('F14 root · actual Chromium');await p.getByRole('button',{name:'Post',exact:true}).click();await p.getByRole('link',{name:/F14 root · actual Chromium/}).click();await p.getByRole('heading',{name:'F14 root · actual Chromium'}).waitFor();
 await p.getByRole('textbox',{name:'Write a reply'}).fill('F14 reply · actual Chromium');await p.getByRole('button',{name:'Reply',exact:true}).click();await p.locator('.message-card').filter({hasText:'F14 reply · actual Chromium'}).waitFor();
 const threadUrl=p.url();
 const call=async(path,body)=>p.evaluate(async({path,body,csrf,base})=>{const r=await fetch(base+path,{method:body===null?'GET':'POST',credentials:'same-origin',cache:'no-store',headers:body===null?{}:{'Content-Type':'application/json','X-Board-CSRF':csrf},body:body===null?undefined:JSON.stringify(body)});return {status:r.status,body:await r.json()}},{path,body,csrf:session.csrf,base:ws.apiBase});
 const threads=await call('/threads?channel=f14-live',null);assert.equal(threads.status,200);const root=threads.body.threads.find(t=>t.message.text==='F14 root · actual Chromium').message;
 const key=await p.evaluate(()=>crypto.randomUUID());const first=await call('/messages',{channel:'f14-live',id:key,text:'F14 keyed message'});assert.equal(first.status,200);const retry=await call('/messages',{channel:'f14-live',id:key,text:'F14 keyed message'});assert.equal(retry.status,200);assert.equal(retry.body.message.id,first.body.message.id);const conflict=await call('/messages',{channel:'f14-live',id:key,text:'F14 conflicting keyed message'});assert.equal(conflict.status,409);assert.equal(conflict.body.error.code,'duplicate_id');
 const edit=await call('/messages/'+root.id+'/edit',{text:'F14 edited root',revision:root.revision});assert.equal(edit.status,200);const stale=await call('/messages/'+root.id+'/edit',{text:'F14 conflicting keyed message',revision:root.revision});assert.equal(stale.status,409);assert.equal(stale.body.error.code,'revision_conflict');
 await drain();enabled=false;emit({control:'restart',identityMap:Object.fromEntries(Object.entries(maps).map(([k,v])=>[k,[...v]])),workspace:ws.id,actorId:session.actor.id});assert.equal((await input.next()).value,'RESUME');enabled=true;
 await p.goto(threadUrl);await p.getByRole('heading',{name:'F14 edited root'}).waitFor({timeout:30000});await p.locator('.message-card').filter({hasText:'F14 reply · actual Chromium'}).waitFor();const read=await call('/messages/'+root.id,null);assert.equal(read.status,200);assert.equal(read.body.message.text,'F14 edited root');assert(read.body.replies.some(x=>x.text==='F14 reply · actual Chromium'));
 await drain();enabled=false;emit({control:'complete',identityMap:Object.fromEntries(Object.entries(maps).map(([k,v])=>[k,[...v]])),workspace:ws.id,actorId:session.actor.id});await context.close();
} finally {await browser.close();}
