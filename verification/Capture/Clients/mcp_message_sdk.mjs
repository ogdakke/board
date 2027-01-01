// Actual official MCP SDK invocation, one selected tool per process.
// Disposable token/opaque IDs arrive only on stdin and stay in private pipes.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
const sdk=process.argv[2];assert.ok(sdk);
const req=createRequire(join(sdk,'package.json'));
const {Client,StreamableHTTPClientTransport}=req('@modelcontextprotocol/client');
assert.equal(JSON.parse(readFileSync(join(sdk,'node_modules/@modelcontextprotocol/client/package.json'),'utf8')).version,'2.6.0');
const chunks=[];for await(const chunk of process.stdin)chunks.push(chunk);
const x=JSON.parse(Buffer.concat(chunks).toString());
assert.match(x.origin,/^http:\/\/127\.0\.0\.1:[0-9]+$/);const resource=x.origin+'/mcp';const VERSION='2026-07-28';
assert.ok(['board_post','board_reply','board_thread_get'].includes(x.name));
const methods=[],statuses=[];let calls=0;
const fetcher=async (url,init)=>{
 assert.equal(String(url),resource);assert.equal(init.method,'POST');assert.equal(typeof init.body,'string');assert.ok(new TextEncoder().encode(init.body).length<=65536);
 const body=JSON.parse(init.body);assert.ok(['server/discover','tools/list','tools/call'].includes(body.method));methods.push(body.method);
 if(body.method==='tools/call'){calls++;assert.equal(calls,1);assert.equal(body.params.name,x.name)}
 const h=new Headers(init.headers);h.set('Authorization','Bearer '+x.token);assert.ok(!h.has('mcp-session-id')&&!h.has('cf-access-client-id')&&!h.has('cf-access-client-secret'));
 const r=await fetch(resource,{...init,headers:h,redirect:'manual',cache:'no-store'});statuses.push(r.status);assert.equal(r.status,200);assert.ok(r.headers.get('content-type')?.startsWith('application/json')&&!r.headers.has('mcp-session-id'));
 const bytes=await r.arrayBuffer();assert.ok(bytes.byteLength<=1024*1024);return new Response(bytes,{status:r.status,headers:r.headers});
};
const signal=AbortSignal.timeout(30000);
const client=new Client({name:'Plasma F14 independent SDK',version:'0.1.0'},{capabilities:{},logger:{},versionNegotiation:{mode:{pin:VERSION},probe:{maxRetries:0}},defaultCacheTtlMs:0,listMaxPages:1,inputRequired:{maxRounds:0}});
const transport=new StreamableHTTPClientTransport(new URL(resource),{protocolVersion:VERSION,requestInit:{redirect:'manual'},fetch:fetcher,onInsufficientScope:'throw'});
try {
 await client.connect(transport,{signal,timeout:15000,maxTotalTimeout:15000});
 const d=client.getDiscoverResult();assert.equal(d.resultType,'complete');assert.equal(d.cacheScope,'private');assert.equal(d.ttlMs,0);assert.ok(d.supportedVersions.includes(VERSION)&&d.capabilities.tools);
 const t=await client.listTools(undefined,{signal,cacheMode:'bypass',timeout:15000});assert.equal(t.cacheScope,'private');assert.equal(t.ttlMs,0);assert.equal(t.nextCursor,undefined);
 const expected=['board_attachment_download_url','board_attachment_get','board_channel_messages','board_channels_list','board_guide','board_identity_get','board_message_delete','board_message_edit','board_post','board_reply','board_schema_get','board_schemas_list','board_search','board_thread_get','board_typing','board_typing_list','board_workspace_get'];const catalog=t.tools.map(v=>v.name).sort();assert.deepEqual(catalog,expected);
 const definition=t.tools.find(v=>v.name===x.name);assert.equal(definition.annotations.readOnlyHint,x.name==='board_thread_get');
 const result=await client.callTool({name:x.name,arguments:x.args},{signal,timeout:15000,maxTotalTimeout:15000,allowInputRequired:true,toolDefinition:definition});
 assert.equal(calls,1);assert.deepEqual(methods,['server/discover','tools/list','tools/call']);assert.equal(typeof result.isError,'boolean');assert.equal(result.content.length,1);assert.equal(result.content[0].type,'text');
 if(result.isError)assert.equal(result.structuredContent,undefined);else assert.deepEqual(JSON.parse(result.content[0].text),result.structuredContent);
 process.stdout.write(JSON.stringify({sdk:'2.6.0',protocol:VERSION,catalog,methods,statuses,result})+'\n');
} catch(e) {process.stderr.write('SDK fixture failed: '+e.name+'\n');process.exitCode=1;}
finally{await client.close();}
