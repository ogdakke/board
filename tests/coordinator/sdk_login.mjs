// Disposable fixture only. An unmodified official MCP SDK client given nothing
// but the server URL: discovery, registration, PKCE and token exchange are the
// SDK's own. The harness acts as the human browser and returns the callback.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {createInterface} from 'node:readline';
import {randomBytes} from 'node:crypto';
import {join} from 'node:path';
const req=createRequire(join(process.argv[2],'package.json'));
const {auth,Client,StreamableHTTPClientTransport}=req('@modelcontextprotocol/client');
const serverUrl=process.argv[3],scope=process.argv[4];
const saved={};
// client_secret_post is what many confidential-by-default apps ask for, and
// localhost with a random port is the usual desktop callback.
const provider={
 redirectUrl:'http://localhost:53682/callback',
 clientMetadata:{client_name:'Official SDK fixture',redirect_uris:['http://localhost:53682/callback'],grant_types:['authorization_code','refresh_token'],response_types:['code'],token_endpoint_auth_method:'client_secret_post',application_type:'native',unknown_extension:{nested:true},scope},
 state:()=>saved.state=randomBytes(24).toString('base64url'),
 clientInformation:()=>saved.client,saveClientInformation:v=>{saved.client=v},
 tokens:()=>saved.tokens,saveTokens:v=>{saved.tokens=v},
 codeVerifier:()=>saved.verifier,saveCodeVerifier:v=>{saved.verifier=v},
 discoveryState:()=>saved.discovery,saveDiscoveryState:v=>{saved.discovery=v},
 redirectToAuthorization:u=>{saved.url=u.href},
};
const lines=createInterface({input:process.stdin})[Symbol.asyncIterator]();
const timer=setTimeout(()=>{process.stderr.write('SDK login timeout\n');process.exit(1)},45000);
let client;
try{
 assert.equal(await auth(provider,{serverUrl,scope}),'REDIRECT');
 assert.equal(saved.client.client_secret,undefined);assert.equal(saved.client.token_endpoint_auth_method,'none');
 process.stdout.write(saved.url+'\n');
 const back=new URL((await lines.next()).value);
 assert.equal(back.searchParams.get('state'),saved.state);
 assert.equal(await auth(provider,{serverUrl,scope,authorizationCode:back.searchParams.get('code'),iss:back.searchParams.get('iss')??undefined}),'AUTHORIZED');
 const first=saved.tokens.access_token;
 // Default SDK behaviour: a stored refresh token renews without the browser.
 assert.equal(await auth(provider,{serverUrl,scope}),'AUTHORIZED');assert.notEqual(saved.tokens.access_token,first);
 client=new Client({name:'Official SDK fixture',version:'0.1.0'},{capabilities:{},versionNegotiation:{mode:{pin:'2026-07-28'}}});
 await client.connect(new StreamableHTTPClientTransport(new URL(serverUrl),{authProvider:provider}));
 const tools=(await client.listTools()).tools.map(t=>t.name).sort();
 const got=await client.callTool({name:'board_workspace_get',arguments:{}});assert.notEqual(got.isError,true);
 process.stdout.write(JSON.stringify({tools})+'\n');
}catch(e){process.stderr.write('SDK login failed: '+e.name+': '+String(e.message).slice(0,300)+'\n');process.exitCode=1}
finally{clearTimeout(timer);await client?.close();process.stdin.destroy()}
