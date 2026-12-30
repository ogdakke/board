/** Selected real Chromium browser task lifecycle, UI for the ordinary
 * actions and browser fetch only for explicit wrong/stale proof probes. A
 * private ACK after every actual response forces an independent DB snapshot
 * before the next mutation. No response relabeling or simulated UI evidence. */
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {createInterface} from 'node:readline';
import {resolve} from 'node:path';
const [repo,origin]=process.argv.slice(2);assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(origin));
const require=createRequire(resolve(process.env.F14_PLAYWRIGHT_ROOT||resolve(repo,'web'),'package.json'));
const {chromium}=require('@playwright/test');const playwrightVersion=require('@playwright/test/package.json').version;
const input=createInterface({input:process.stdin,crlfDelay:Infinity})[Symbol.asyncIterator]();
const proof=(await input.next()).value;assert(/^[A-Za-z0-9_-]{43}$/.test(proof));
const emit=x=>process.stdout.write(JSON.stringify(x)+'\n');
const maps={workspace:new Map(),channel:new Map(),actor:new Map(),message:new Map(),key:new Map(),token:new Map()};
const sym=(kind,id)=>id==null?null:(maps[kind].has(id)?maps[kind].get(id):((maps[kind].set(id,maps[kind].size+(kind==='actor'?11:1))),maps[kind].get(id)));
const text='F14 task lifecycle';
const safeText=t=>{assert.equal(t,text);return t};
const message=m=>{assert(Array.isArray(m.attachments)&&!m.attachments.length&&m.task&&m.author?.verified===true&&m.author.id===m.by?.actor);const t=m.task;return {id:sym('message',m.id),channel:m.channel,root:sym('message',m.re),replyTo:sym('message',m.replyTo),actor:sym('actor',m.author.id),text:safeText(m.text),revision:m.revision,version:m.version,deleted:!!m.deleted,task:{state:t.state,epoch:t.epoch,claim:t.claim===null?null:{actor:sym('actor',t.claim.actor),until:t.claim.until}}}};
function bodyView(b){assert(b&&typeof b==='object');return {...(b.error?{error:{code:b.error.code}}:{}),...(b.message?{message:message(b.message)}:{}),...(b.claim?{claim:{epoch:b.claim.epoch,symbolicClaimToken:sym('token',b.claim.token),until:b.claim.until}}:{}),...(b.until?{until:b.until}:{}),...(Array.isArray(b.replies)?{replies:b.replies.map(message)}:{}),...(b.channel?{channel:{id:sym('channel',b.channel.id),path:b.channel.path}}:{})}}
function argsFor(req,ws){
 const u=new URL(req.url());assert.equal(u.origin,origin);assert(u.pathname.startsWith(ws.apiBase+'/'));
 const segments=u.pathname.slice(ws.apiBase.length+1).split('/'),method=req.method();assert(['GET','POST'].includes(method));const [resource,id,action]=segments;assert(segments.length<=3);
 const args={workspace:sym('workspace',ws.id),method,resource};if(id)args.id=sym('message',decodeURIComponent(id));if(action)args.action=action;
 for(const [k,v] of u.searchParams){assert(k==='limit');args.limit=Number(v)}
 if(method==='POST'){
  const b=req.postDataJSON();assert(b&&typeof b==='object');for(const k of Object.keys(b))assert(['path','channel','text','id','epoch','token','result'].includes(k),'unsupported selected request field');
  if(b.path!==undefined)args.channel=b.path;if(b.channel!==undefined)args.channel=b.channel;if(b.text!==undefined)args.text=safeText(b.text);if(b.id!==undefined)args.symbolicRequestKey=sym('key',b.id);if(b.epoch!==undefined)args.epoch=b.epoch;if(b.token!==undefined)args.symbolicClaimToken=sym('token',b.token);if(b.result!==undefined){assert.equal(b.result,'done');args.result=b.result}
 }
 return args;
}
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:['--no-sandbox','--disable-dev-shm-usage']});
try {
 const context=await browser.newContext({viewport:{width:1280,height:850}}),p=await context.newPage();let failed=false,selected=null,serial=0,enabled=false;
 await p.route('**/*',async r=>{const u=new URL(r.request().url());if(u.origin===origin||u.protocol==='data:')return r.continue();if(u.origin==='https://accounts.google.com'){
  const state=u.searchParams.get('state');assert(state);return r.fulfill({status:302,headers:{location:origin+'/auth/google/callback?'+new URLSearchParams({state,code:'owner'})}});
 }failed=true;return r.abort()});p.on('pageerror',()=>{failed=true});
 await p.goto(origin+'/board/sign-in');await p.getByLabel('Sign-in method').selectOption('bootstrap');await p.getByLabel('One-time setup token').fill(proof);await p.getByRole('button',{name:'Continue with Google'}).click();await p.getByRole('heading',{name:'Workspaces'}).waitFor({timeout:30000});
 const session=await p.evaluate(async()=>await (await fetch('/api/session',{credentials:'same-origin',cache:'no-store'})).json());assert.equal(session.state,'signedIn');assert.equal(session.workspaces.length,1);const ws=session.workspaces[0];assert.equal(sym('actor',session.actor.id),11);assert.equal(sym('workspace',ws.id),1);
 function mark(control){emit({control,browserVersion:browser.version(),playwrightVersion,workspace:ws.id,actorId:session.actor.id,identityMap:Object.fromEntries(Object.entries(maps).map(([k,v])=>[k,[...v]]))})}
 // Do not silently omit an unexpected mutation while selecting serial cases.
 // Auxiliary reads for rendered views are allowed but never mislabeled as
 // selected operations. Each selected response is from the exact request object.
 p.on('request',req=>{if(enabled&&req.method()!=='GET'&&new URL(req.url()).origin===origin&&(!selected||!selected.match(req)||selected.count++!==0))failed=true});
 const fetchProbe=async(path,body)=>p.evaluate(async({path,body,csrf,base})=>{const r=await fetch(base+path,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json','X-Board-CSRF':csrf},body:JSON.stringify(body)});await r.arrayBuffer();return r.status},{path,body,csrf:session.csrf,base:ws.apiBase});
 async function operation(op,method,path,act,ui,expectedStatus){
  console.error('browser-stage '+(serial+1)+' start '+op);assert(!failed&&!selected);const match=req=>{const u=new URL(req.url());return u.origin===origin&&u.pathname===ws.apiBase+path&&req.method()===method};selected={match,count:0};
  let exactReq;const request=p.waitForRequest(req=>{if(!match(req))return false;exactReq=req;return true});const response=p.waitForResponse(resp=>exactReq!==undefined&&resp.request()===exactReq);
  await act();console.error('browser-stage '+(serial+1)+' acted '+op);const req=await request,resp=await response;console.error('browser-stage '+(serial+1)+' response '+op);assert.equal(resp.status(),expectedStatus);const raw=await resp.json();console.error('browser-stage '+(serial+1)+' body '+op);const args=argsFor(req,ws);const view=bodyView(raw);if(op==='channel.create'){assert.equal(resp.status(),201);assert.equal(raw.created,true);view.created=raw.created}
  const uiEvidence=await ui(raw);console.error('browser-stage '+(serial+1)+' ui '+op);assert(!failed);if(method==='POST')assert.equal(selected.count,1,'unexpected repeat mutation');selected=null;
  const oid='op'+(++serial),base={opId:oid,operation:op,decisionTime:null,callerActor:11};
  emit({record:{...base,kind:'invocation',args,observation:{},knowledge:null,happensAfter:[]}});
  emit({record:{...base,kind:'response',args:{},observation:{scope:'actual Chromium request response',status:resp.status(),...view,browserUi:uiEvidence},knowledge:resp.ok()?'success':'denial',happensAfter:[]}});
  mark('operation');assert.equal((await input.next()).value,'ACK');assert(!failed);return {raw,body:method==='POST'?req.postDataJSON():null};
 }
 await p.getByRole('link',{name:ws.name}).click();await p.getByRole('heading',{name:'No channels yet'}).waitFor();mark('authenticated');assert.equal((await input.next()).value,'GO');enabled=true;
 await operation('channel.create','POST','/channels',async()=>{await p.getByRole('button',{name:'Create channel',exact:true}).click();await p.getByRole('textbox',{name:'Channel path'}).fill('f14-live');await p.getByRole('button',{name:'Create channel',exact:true}).click()},async b=>{assert.equal(b.channel.path,'f14-live');await p.getByRole('heading',{name:/f14-live/}).waitFor();return {action:'channelDialog',renderedChannel:true}},201);
 await p.getByRole('link',{name:'Tasks',exact:true}).click();await p.getByRole('heading',{name:'Tasks',exact:true}).waitFor();
 const created=await operation('task.create','POST','/tasks',async()=>{await p.getByRole('button',{name:'New task'}).click();await p.getByLabel('Channel',{exact:true}).selectOption('f14-live');await p.getByRole('textbox',{name:'Task description'}).fill(text);await p.getByRole('button',{name:'Create task',exact:true}).click()},async b=>{assert(b.task?.id);await p.getByRole('link',{name:new RegExp(text)}).waitFor();return {action:'taskComposer',renderedText:text}},200);assert(created.body.id);
 const taskId=created.raw.task.id,path='/tasks/'+taskId;
 await p.getByRole('link',{name:new RegExp(text)}).click();await p.getByRole('heading',{name:text}).waitFor();const taskUrl=p.url();
 const panel=p.getByRole('region',{name:'Task status'});
 const ready=async()=>{await panel.getByRole('button',{name:'Claim task'}).waitFor();return {action:'taskRelease',renderedState:'ready'}};
 const owned=async()=>{await panel.getByRole('button',{name:'Complete task'}).waitFor();return {action:'taskClaim',renderedState:'claimed'}};
 const first=await operation('task.claim','POST',path+'/claim',()=>panel.getByRole('button',{name:'Claim task'}).click(),owned,200);
 const ep={epoch:first.raw.claim.epoch,token:first.raw.claim.token};
 await operation('task.renew','POST',path+'/renew',()=>panel.getByRole('button',{name:'Renew lease'}).click(),async b=>{await owned();await panel.locator('time[datetime='+JSON.stringify(b.until)+']').waitFor();return {action:'taskRenew',renderedState:'claimed'}},200);
 await operation('task.complete','POST',path+'/complete',()=>fetchProbe(path+'/complete',{epoch:ep.epoch,token:'x'.repeat(43)}),async b=>{assert.equal(b.error.code,'claim_lost');return {action:'browserFetchWrongToken'}},409);
 await operation('task.release','POST',path+'/release',()=>panel.getByRole('button',{name:'Release claim'}).click(),ready,200);
 const second=await operation('task.claim','POST',path+'/claim',()=>panel.getByRole('button',{name:'Claim task'}).click(),owned,200);assert.equal(second.raw.claim.epoch,ep.epoch+1);
 await operation('task.complete','POST',path+'/complete',()=>fetchProbe(path+'/complete',ep),async b=>{assert.equal(b.error.code,'claim_lost');return {action:'browserFetchStaleGeneration'}},409);
 const completed=async(action)=>{await panel.getByText('done',{exact:true}).waitFor();await panel.getByText('completed',{exact:true}).waitFor();return {action,renderedState:'completed',renderedResult:'done'}};
 await operation('task.complete','POST',path+'/complete',async()=>{await panel.getByLabel('Completion note (optional)').fill('done');await panel.getByRole('button',{name:'Complete task'}).click()},()=>completed('taskComplete'),200);
 enabled=false;mark('restart');assert.equal((await input.next()).value,'RESUME');enabled=true;
 await operation('messages.read','GET','/messages/'+taskId,()=>p.goto(taskUrl),()=>completed('browserReloadAfterRestart'),200);
 enabled=false;assert(!failed);mark('complete');await context.close();
} catch(e){console.error('browser-capture-error '+e.name+' '+(e.stack?.match(/browser_task\.mjs:[0-9]+:[0-9]+/)?.[0]??''));process.exitCode=1} finally {await browser.close();await input.return?.()}
