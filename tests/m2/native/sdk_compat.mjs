// Official pinned MCP SDK, both standard Streamable HTTP lifecycles on
// precisely the same authorized native fixture. Disposable bearer via stdin,
// never argv or logs; no network beyond the supplied loopback endpoint.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {join} from 'node:path';
import {readFileSync} from 'node:fs';
const sdk=process.argv[2];assert.ok(sdk);
const req=createRequire(join(sdk,'package.json'));
const {Client,StreamableHTTPClientTransport}=req('@modelcontextprotocol/client');
assert.equal(JSON.parse(readFileSync(join(sdk,'node_modules/@modelcontextprotocol/client/package.json'),'utf8')).version,'2.6.0');
const chunks=[];for await(const chunk of process.stdin)chunks.push(chunk);
const x=JSON.parse(Buffer.concat(chunks).toString());
assert.match(x.origin,/^http:\/\/127\.0\.0\.1:[0-9]+$/);
const resource=x.origin+'/mcp';
const LEGACY='2025-11-25', MODERN='2026-07-28';
const expected=['board_guide','board_workspace_get','board_channels_list','board_channel_messages','board_search','board_thread_get','board_schemas_list','board_schema_get','board_identity_get'].sort();
const observations=[];
try {
 for(const version of [LEGACY,MODERN]){
  for(const kind of ['read','write']){
   const posts=[]; const statuses=[];
   const fetcher=async(url,init)=>{
    assert.equal(String(url),resource);
    const headers=new Headers(init.headers);
    headers.set('Authorization','Bearer '+x[kind]);
    assert.ok(!headers.has('mcp-session-id'));
    const res=await fetch(resource,{...init,headers,cache:'no-store',redirect:'manual'});
    const bytes=await res.arrayBuffer();assert.ok(bytes.byteLength<=1024*1024);
    assert.ok(!res.headers.has('mcp-session-id'));
    if(init.method==='GET'){
      assert.equal(version,LEGACY);assert.equal(res.status,405);
    }else{
      assert.equal(init.method,'POST');
      const body=JSON.parse(init.body);posts.push(body.method);statuses.push(res.status);
      if(version===MODERN){
       assert.equal(headers.get('mcp-protocol-version'),MODERN);
       assert.equal(headers.get('mcp-method'),body.method);
       assert.equal(body.params._meta['io.modelcontextprotocol/protocolVersion'],MODERN);
      }else{
       assert.ok(!headers.has('mcp-method')&&!headers.has('mcp-name'));
       if(body.method==='initialize'){
        assert.equal(body.params.protocolVersion,LEGACY);
       }else{
        assert.equal(headers.get('mcp-protocol-version'),LEGACY);
        assert.equal(body.params?._meta?.['io.modelcontextprotocol/protocolVersion'],undefined);
       }
      }
      if(body.method==='notifications/initialized'){assert.equal(res.status,202);assert.equal(bytes.byteLength,0)}
      else{
       assert.equal(res.status,200);assert.ok(res.headers.get('content-type')?.startsWith('application/json'));
       const wire=JSON.parse(Buffer.from(bytes).toString());
       assert.equal(wire.jsonrpc,'2.0');assert.equal(wire.id,body.id);
       if(version===LEGACY){
        assert.ok(!Object.hasOwn(wire.result,'resultType')&&!Object.hasOwn(wire.result,'cacheScope')&&!Object.hasOwn(wire.result,'ttlMs'));
       }else{
        assert.equal(wire.result.resultType,'complete');
       }
      }
    }
    return new Response(bytes.byteLength?bytes:null,{status:res.status,headers:res.headers});
   };
   // Legacy mode intentionally uses the SDK's default initialize handshake;
   // modern uses the officially pinned stateless negotiation.
   const options={capabilities:{},logger:{},defaultCacheTtlMs:0,listMaxPages:1,inputRequired:{maxRounds:0}};
   if(version===MODERN)options.versionNegotiation={mode:{pin:MODERN},probe:{maxRetries:0}};
   const client=new Client({name:'Plasma public protocol fixture',version:'1.0'},options);
   const transport=new StreamableHTTPClientTransport(new URL(resource),{...(version===MODERN?{protocolVersion:MODERN}:{}),requestInit:{redirect:'manual'},fetch:fetcher,onInsufficientScope:'throw'});
   const signal=AbortSignal.timeout(60000);
   try{
    await client.connect(transport,{signal,timeout:15000,maxTotalTimeout:15000});
    assert.ok(client.getServerCapabilities().tools);
    if(version===MODERN)assert.deepEqual(client.getDiscoverResult().supportedVersions,[MODERN,LEGACY]);
    else assert.equal(client.getServerVersion().name,'Plasma');
    const t=await client.listTools(undefined,{signal,cacheMode:'bypass',timeout:15000});
    const names=t.tools.map(x=>x.name).sort();
    if(kind==='read')assert.deepEqual(names,expected);
    else assert.deepEqual(names,[...expected,'board_message_delete','board_message_edit','board_post','board_reply'].sort());
    const call=async(name,args)=>{
     const def=t.tools.find(v=>v.name===name);
     return await client.callTool({name,arguments:args},{signal,timeout:15000,maxTotalTimeout:15000,allowInputRequired:true,...(def?{toolDefinition:def}:{})});
    };
    const ws=await call('board_workspace_get',{});assert.equal(ws.isError,false);assert.equal(ws.structuredContent.workspace.id,x.workspace);
    const denied=await call('board_post',{channel:kind==='read'?'general':'hidden',text:'not permitted',idempotencyKey:'never:'+version+kind});
    assert.equal(denied.isError,true);assert.equal(denied.structuredContent,undefined);
    assert.equal(denied.content[0].text,kind==='read'?'forbidden':'not_found');
    let mid;
    if(kind==='write'){
     const args={channel:'general',text:'SDK standard '+version,idempotencyKey:'sdk:'+version};
     const first=await call('board_post',args);assert.equal(first.isError,false);assert.equal(first.structuredContent.replayed,false);
     mid=first.structuredContent.message_id;
     const retry=await call('board_post',args);assert.equal(retry.isError,false);assert.deepEqual(retry.structuredContent,{message_id:mid,replayed:true});
     const thread=await call('board_thread_get',{id:mid});assert.equal(thread.isError,false);assert.equal(thread.structuredContent.root.id,mid);
    }
    assert.deepEqual(posts.slice(0,version===LEGACY?3:2),version===LEGACY?['initialize','notifications/initialized','tools/list']:['server/discover','tools/list']);
    observations.push({version,kind,posts,statuses,toolCount:names.length,...(mid?{mid}:{})});
   }finally{await client.close()}
  }
 }
 process.stdout.write(JSON.stringify(observations)+'\n');
}catch(e){process.stderr.write('SDK compatibility fixture failed: '+e.name+'\n');process.exitCode=1}
