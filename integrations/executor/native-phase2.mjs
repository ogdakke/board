// Actual native signed OAuth fixture; no real user data, no actual Executor host grants.
import assert from 'node:assert/strict';
import {postMessage,replyMessage,readTask,verifyMessageAccount,verifyTaskReadAccount,RESOURCE,RESOURCE_METADATA,BoardFailure} from './protocol.ts';
const chunks=[];for await(const chunk of process.stdin)chunks.push(chunk);const x=JSON.parse(Buffer.concat(chunks).toString());assert.match(x.origin,/^http:\/\/127\.0\.0\.1:[0-9]+$/);
const a=token=>({board:{Authorization:'Bearer '+token}}),signal=AbortSignal.timeout(30000);
const forward=async (url,init)=>{assert.equal(url,RESOURCE);assert.equal(init.redirect,'manual');const h=new Headers(init.headers);assert.ok(!h.has('cf-access-client-id'));const r=await fetch(x.origin+'/mcp',{...init,headers:h});const challenge=r.headers.get('www-authenticate');if(challenge){const meta=x.origin+'/.well-known/oauth-protected-resource/mcp';assert.ok(challenge.includes(`resource_metadata="${meta}"`));const headers=new Headers(r.headers);headers.set('www-authenticate',challenge.replace(meta,RESOURCE_METADATA));return new Response(r.body,{status:r.status,headers});}return r;};
let stage='message catalog';
try{
 await verifyMessageAccount(forward,a(x.write),signal);
 stage='task catalog';await verifyTaskReadAccount(forward,a(x.task),signal);
 stage='wrong profile';await assert.rejects(verifyMessageAccount(forward,a(x.read),signal),e=>e instanceof BoardFailure&&e.kind==='forbidden');
 stage='post';const input={channel:'integration',text:'SDK fixture root',idempotencyKey:'phase2-exact-root'};const p=await postMessage(forward,a(x.write),input,signal);assert.equal(p.replayed,false);assert.ok(p.message_id);
 stage='post replay';const replay=await postMessage(forward,a(x.write),input,signal);assert.deepEqual(replay,{message_id:p.message_id,replayed:true});
 stage='post conflict';await assert.rejects(postMessage(forward,a(x.write),{...input,text:'different'},signal),e=>e instanceof BoardFailure&&e.kind==='invalid_input');
 stage='reply';const ri={parent:p.message_id,text:'SDK fixture reply',idempotencyKey:'phase2-exact-reply'};const r=await replyMessage(forward,a(x.write),ri,signal);assert.ok(r.message_id);assert.equal(r.replayed,false);assert.deepEqual(await replyMessage(forward,a(x.write),ri,signal),{message_id:r.message_id,replayed:true});
 stage='task read';const t=await readTask(forward,a(x.task),{id:x.taskId},signal);assert.equal(t.task.id,x.taskId);assert.ok(!Object.hasOwn(t.task,'token'));
 stage='task writer denied';await assert.rejects(readTask(forward,a(x.write),{id:x.taskId},signal),e=>e instanceof BoardFailure);
 console.log('native phase2 PASS');
}catch(e){console.error('native phase2 FAIL',stage,e instanceof BoardFailure?e.kind:e.name);process.exitCode=1;}
