// Disposable fixture only: use the actual pinned official SDK stdio transport.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
const sdk=process.argv[2];const req=createRequire(join(sdk,'package.json'));
const {Client}=req('@modelcontextprotocol/client');
const {StdioClientTransport}=req('@modelcontextprotocol/client/stdio');
assert.equal(JSON.parse(readFileSync(join(sdk,'node_modules/@modelcontextprotocol/client/package.json'),'utf8')).version,'2.6.0');
const chunks=[];for await(const chunk of process.stdin)chunks.push(chunk);
const x=JSON.parse(Buffer.concat(chunks).toString());const VERSION='2026-07-28';
const client=new Client({name:'Plasma M3 native fixture',version:'0.1.0'},{capabilities:{},logger:{},versionNegotiation:{mode:{pin:VERSION},probe:{maxRetries:0}},defaultCacheTtlMs:0,listMaxPages:1,inputRequired:{maxRounds:0}});
const transport=new StdioClientTransport({command:x.binary,args:['serve','--transport','stdio'],cwd:x.cwd,env:x.env,stderr:'pipe',maxBufferSize:1048576});
let diagnostic=0;transport.stderr.on('data',b=>{diagnostic+=b.length});
const signal=AbortSignal.timeout(60000);
try {
 await client.connect(transport,{signal,timeout:15000,maxTotalTimeout:15000});
 const d=client.getDiscoverResult();assert.equal(d.resultType,'complete');assert.equal(d.cacheScope,'private');assert.equal(d.ttlMs,0);assert.ok(d.capabilities.tools);assert.equal(d.capabilities.extensions,undefined);
 const t=await client.listTools(undefined,{signal,cacheMode:'bypass',timeout:15000});
 assert.equal(t.cacheScope,'private');assert.equal(t.ttlMs,0);assert.equal(t.nextCursor,undefined);
 const expected=['board_channel_messages','board_channels_list','board_guide','board_message_delete','board_message_edit','board_post','board_reply','board_search','board_thread_get','board_workspace_get'];
 assert.deepEqual(t.tools.map(v=>v.name).sort(),expected);
 const call=async(name,args)=>await client.callTool({name,arguments:args},{signal,timeout:15000,maxTotalTimeout:15000,allowInputRequired:true,toolDefinition:t.tools.find(v=>v.name===name)});
 const args={channel:'m3-fixture',text:'M3 fixture root',idempotencyKey:x.key};
 const root=await call('board_post',args);assert.equal(root.isError,false);const mid=root.structuredContent.message_id;
 const retry=await call('board_post',args);assert.deepEqual(retry.structuredContent,{message_id:mid,replayed:true});
 const conflict=await call('board_post',{...args,text:'M3 fixture conflicting'});assert.equal(conflict.isError,true);assert.equal(conflict.content[0].text,'duplicate_id');
 const reply=await call('board_reply',{parent:mid,text:'M3 fixture reply'});assert.equal(reply.isError,false);
 const thread=await call('board_thread_get',{id:mid});assert.equal(thread.structuredContent.root.id,mid);assert.equal(thread.structuredContent.replies.length,1);assert.equal(thread.structuredContent.replies[0].text,'M3 fixture reply');
 assert.equal(diagnostic,0);
 process.stdout.write(JSON.stringify({root:mid,reply:reply.structuredContent.message_id,toolCount:expected.length,passed:5})+'\n');
}catch(e){process.stderr.write('M3 SDK failed: '+e.name+'\n');process.exitCode=1}
finally{await client.close()}
