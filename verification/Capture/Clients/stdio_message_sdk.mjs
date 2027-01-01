// Actual persistent pinned official SDK stdio client; private pipe control only.
import assert from 'node:assert/strict';import {createRequire} from 'node:module';import {readFileSync} from 'node:fs';import {join} from 'node:path';import readline from 'node:readline';
const sdk=process.argv[2];const req=createRequire(join(sdk,'package.json'));const {Client}=req('@modelcontextprotocol/client');const {StdioClientTransport}=req('@modelcontextprotocol/client/stdio');assert.equal(JSON.parse(readFileSync(join(sdk,'node_modules/@modelcontextprotocol/client/package.json'),'utf8')).version,'2.6.0');
const VERSION='2026-07-28';const lines=readline.createInterface({input:process.stdin,crlfDelay:Infinity});
let client,transport,catalog,definitions,pid,diagnosticBytes=0,methods=[],sentId=null,replyId=null,stage="setup";
const output=v=>process.stdout.write(JSON.stringify(v)+'\n');
try{
 for await(const line of lines){
  const x=JSON.parse(line);
  if(!client){
   client=new Client({name:'Plasma F14 independent stdio fixture',version:'0.1.0'},{capabilities:{},logger:{},versionNegotiation:{mode:{pin:VERSION},probe:{maxRetries:0}},defaultCacheTtlMs:0,listMaxPages:1,inputRequired:{maxRounds:0}});
   transport=new StdioClientTransport({command:x.binary,args:['serve','--transport','stdio'],cwd:x.cwd,env:x.env,stderr:'pipe',maxBufferSize:1048576});
   transport.stderr.on('data',v=>diagnosticBytes+=v.length);
   const send=transport.send.bind(transport);transport.send=async msg=>{methods.push(msg.method);sentId=msg.id;return send(msg)};
   stage="connect";await client.connect(transport,{signal:AbortSignal.timeout(20000),timeout:15000,maxTotalTimeout:15000});
   const original=transport.onmessage;transport.onmessage=msg=>{if('id' in msg)replyId=msg.id;original?.(msg)};
   stage="discover";let d=client.getDiscoverResult();assert.equal(d.resultType,'complete');assert.equal(d.cacheScope,'private');assert.equal(d.ttlMs,0);assert.ok(d.capabilities.tools);assert.equal(d.capabilities.extensions,undefined);
   stage="list";let t=await client.listTools(undefined,{signal:AbortSignal.timeout(20000),cacheMode:'bypass',timeout:15000});assert.equal(t.cacheScope,'private');assert.equal(t.ttlMs,0);assert.equal(t.nextCursor,undefined);
   stage="catalog";definitions=t.tools;catalog=t.tools.map(v=>v.name).sort();assert.deepEqual(catalog,['board_channel_messages','board_channels_list','board_guide','board_identity_get','board_message_delete','board_message_edit','board_post','board_reply','board_schema_get','board_schemas_list','board_search','board_thread_get','board_workspace_get']);stage='setup-methods';assert.deepEqual(methods,['tools/list']);stage='setup-stderr';assert.equal(diagnosticBytes,0);stage='pid';pid=transport.pid;assert.ok(Number.isInteger(pid)&&pid>0);stage="ready";output({pid,sdk:'2.6.0',protocol:VERSION,catalog,methods,cacheScope:'private',ttlMs:0});continue;
  }
  if(x.close===true){await client.close();assert.equal(diagnosticBytes,0);output({closed:true,pid,diagnosticBytes});break}
  stage='call';assert.ok(['board_post','board_reply','board_thread_get'].includes(x.name));let definition=definitions.find(v=>v.name===x.name);assert.equal(definition.annotations.readOnlyHint,x.name==='board_thread_get');
  methods=[];sentId=null;replyId=null;const result=await client.callTool({name:x.name,arguments:x.args},{signal:AbortSignal.timeout(20000),timeout:15000,maxTotalTimeout:15000,allowInputRequired:true,toolDefinition:definition});
  assert.deepEqual(methods,['tools/call']);assert.ok(sentId!==null&&replyId===sentId);assert.equal(diagnosticBytes,0);
  assert.equal(typeof result.isError,'boolean');assert.equal(result.content.length,1);assert.equal(result.content[0].type,'text');if(result.isError)assert.equal(result.structuredContent,undefined);else assert.deepEqual(JSON.parse(result.content[0].text),result.structuredContent);
  output({sdk:'2.6.0',protocol:VERSION,methods,correlatedResponse:true,result});
 }
}catch(e){process.stderr.write('SDK fixture failed: '+stage+' '+e.name+'\n');process.exitCode=1}
finally{await client?.close();lines.close()}
