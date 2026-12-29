// Actual native C6 listener with signed disposable OAuth fixture; only the
// canonical public-host routing is translated to isolated loopback here.
import assert from 'node:assert/strict';
import {readTool,verifyAccount,RESOURCE,RESOURCE_METADATA,BoardFailure} from './protocol.ts';
const chunks=[];for await(const chunk of process.stdin)chunks.push(chunk);
const x=JSON.parse(Buffer.concat(chunks).toString());
assert.match(x.origin,/^http:\/\/127\.0\.0\.1:[0-9]+$/);
const auth={board:{Authorization:'Bearer '+x.token}};
const signal=AbortSignal.timeout(30000);
const forward=async (url,init)=>{
  assert.equal(url,RESOURCE);assert.equal(init.redirect,'manual');
  const h=new Headers(init.headers);
  assert.ok(!h.has('cf-access-client-id')&&!h.has('cf-access-client-secret'));
  const r=await fetch(x.origin+'/mcp',{...init,headers:h});
  // Native listener's configured resource metadata is loopback-only for this
  // disposable test. Verify exact native challenge before translating its
  // origin to the fixed production identifier expected by the adapter.
  const nativeMeta=x.origin+'/.well-known/oauth-protected-resource/mcp';
  const challenge=r.headers.get('www-authenticate');
  if(challenge){assert.match(challenge,/^Bearer\b/i);assert.ok(challenge.includes(`resource_metadata="${nativeMeta}"`));const headers=new Headers(r.headers);headers.set('www-authenticate',challenge.replace(nativeMeta,RESOURCE_METADATA));return new Response(r.body,{status:r.status,headers});}
  return r;
};
let stage="catalog";
try {
 await verifyAccount(forward,auth,signal);
 stage="workspace";const w=await readTool(forward,auth,'board_workspace_get',{},signal);assert.ok(w.workspace.id);
 stage="channels";const c=await readTool(forward,auth,'board_channels_list',{},signal);assert.ok(c.channels.some(ch=>ch.path==='integration'));
 stage="messages";const m=await readTool(forward,auth,'board_channel_messages',{channel:'integration'},signal);assert.ok(m.messages.some(m=>m.id===x.messageId));
 stage="thread";const t=await readTool(forward,auth,'board_thread_get',{id:x.messageId},signal);assert.equal(t.root.id,x.messageId);
 stage="wrong-board";await assert.rejects(readTool(forward,{...auth,board:{Authorization:'Bearer wrong'}},'board_workspace_get',{},signal),e=>e instanceof BoardFailure&&e.kind==='unauthorized');
 console.log('native SDK adapter PASS: four reads + catalog + rejected token');
} catch(e) {console.error('native adapter FAIL',stage,e instanceof BoardFailure?e.kind:e.name);process.exitCode=1;}
