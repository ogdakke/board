/** Official MCP TypeScript SDK v2, pinned modern protocol; narrow private read adapter. */
import {Client,StreamableHTTPClientTransport} from "@modelcontextprotocol/client";
export const HOST = "board.danielwargh.com";
export const ORIGIN = "https://" + HOST;
export const RESOURCE = ORIGIN + "/mcp";
export const VERSION = "2026-07-28";
export const AS_METADATA = ORIGIN + "/.well-known/oauth-authorization-server";
export const RESOURCE_METADATA = ORIGIN + "/.well-known/oauth-protected-resource/mcp";
const MAX_RESPONSE = 1_048_576;
const MAX_REQUEST = 262_144;
export const READ_TOOLS = [
  "board_workspace_get", "board_channels_list", "board_channel_messages", "board_thread_get"
] as const;
export type ReadTool = typeof READ_TOOLS[number];
const MESSAGE_TOOLS=["board_post","board_reply"] as const;
type MessageTool=typeof MESSAGE_TOOLS[number];
type AdapterTool=ReadTool|MessageTool|"board_task_get";
type Profile="read"|"message"|"taskRead";
export type Page = { limit?: number; cursor?: string };
export type ToolArgs = {
  board_workspace_get: Record<string, never>;
  board_channels_list: Page;
  board_channel_messages: Page & { channel: string };
  board_thread_get: Page & { id: string };
};

export type Json = null | boolean | number | string | Json[] | {[key: string]: Json};
export type SafeRecord = {[key: string]: Json};
type Fetcher = (input: string, init?: RequestInit) => Promise<Response>;
type HeaderPair = Readonly<Record<string, string>>;
type Auth = { board: HeaderPair };

export class BoardFailure extends Error {
  readonly kind: "edge"|"unauthorized"|"forbidden"|"unavailable"|"invalid_input"|"not_found"|"protocol";
  readonly status?: number;
  constructor(kind: BoardFailure["kind"], message: string, status?: number) {
    super(message); this.name = "BoardFailure"; this.kind=kind;this.status=status;
  }
}
function fail(kind: BoardFailure["kind"], message: string, status?: number): never {
  throw new BoardFailure(kind, message, status);
}
function protocol(): never { return fail("protocol","Plasma returned an invalid or unsupported C6 response."); }
function inputError(): never { return fail("invalid_input","Invalid Plasma read input."); }
function isRecord(v: unknown): v is Record<string,unknown> {
  return typeof v==="object" && v!==null && !Array.isArray(v)
    && (Object.getPrototypeOf(v)===Object.prototype || Object.getPrototypeOf(v)===null);
}
function object(v: unknown): Record<string,unknown> { if(!isRecord(v)) return protocol(); return v; }
function keys(v: Record<string,unknown>, expected: readonly string[]): void {
  if(Object.keys(v).length!==expected.length || expected.some(k=>!Object.hasOwn(v,k))) protocol();
}
function inputKeys(v: unknown, allowed: readonly string[]): Record<string,unknown> {
  if(!isRecord(v)||Object.keys(v).some(k=>!allowed.includes(k))) return inputError();
  return v;
}
function str(v:unknown):string { if(typeof v!=="string") return protocol(); return v; }
function int(v:unknown):number { if(typeof v!=="number"||!Number.isSafeInteger(v)||v<0) return protocol(); return v; }
function bool(v:unknown):boolean { if(typeof v!=="boolean") return protocol(); return v; }
function nullable<T extends Json>(v: unknown, f:(v:unknown)=>T):T|null { return v===null?null:f(v); }
function arr<T extends Json>(v:unknown,f:(v:unknown)=>T,max=50):T[] {
  if(!Array.isArray(v)||v.length>max) return protocol(); return v.map(f);
}
function cursor(v:unknown):string|null {
  if(v===null)return null;
  const s=str(v); if(!s||s.length>5500||s.includes("\0"))protocol(); return s;
}
function pageInput(v:Record<string,unknown>):Page {
  const out:Page={};
  if(Object.hasOwn(v,"limit")) {
    if(typeof v.limit!=="number"||!Number.isSafeInteger(v.limit)||v.limit<1||v.limit>50)return inputError();
    out.limit=v.limit;
  }
  if(Object.hasOwn(v,"cursor")) {
    if(typeof v.cursor!=="string"||!v.cursor||v.cursor.length>5500||new TextEncoder().encode(v.cursor).length>5500||v.cursor.includes("\0"))return inputError();
    out.cursor=v.cursor;
  }
  return out;
}
function pathInput(v:unknown):string {
  if(typeof v!=="string"||v.length>2048||!/^[a-z0-9][a-z0-9_-]*(\/[a-z0-9][a-z0-9_-]*)*$/.test(v))return inputError();
  return v;
}
function idInput(v:unknown):string {
  if(typeof v!=="string"||!v||new TextEncoder().encode(v).length>128||v.includes("\0"))return inputError();
  return v;
}
function normalizeInput<T extends ReadTool>(tool:T, args:ToolArgs[T]):SafeRecord {
  switch(tool) {
    case "board_workspace_get":inputKeys(args,[]);return {};
    case "board_channels_list":return {...pageInput(inputKeys(args,["limit","cursor"]))};
    case "board_channel_messages":{const o=inputKeys(args,["channel","limit","cursor"]);return {channel:pathInput(o.channel),...pageInput(o)};}
    case "board_thread_get":{const o=inputKeys(args,["id","limit","cursor"]);return {id:idInput(o.id),...pageInput(o)};}
    default:return inputError();
  }
}
/** Retain exact approved projections, reject new/unknown fields rather than expose them. */
function workspace(v:unknown):SafeRecord {const o=object(v);keys(o,["id","slug","name","created_ms"]);return {id:str(o.id),slug:str(o.slug),name:str(o.name),created_ms:int(o.created_ms)};}
function channel(v:unknown):SafeRecord {const o=object(v);keys(o,["id","path","visibility","created_ms"]);return {id:str(o.id),path:str(o.path),visibility:str(o.visibility),created_ms:int(o.created_ms)};}
function message(v:unknown):SafeRecord {
  // Native delegated MCP projection, not the browser MessageView.
  const o=object(v);keys(o,["id","channel","thread_id","root_id","reply_to_id","actor_id","on_behalf_of","text","deleted","created_ms","revision","version"]);
  return {id:str(o.id),channel:str(o.channel),thread_id:str(o.thread_id),root_id:nullable(o.root_id,str),reply_to_id:nullable(o.reply_to_id,str),actor_id:str(o.actor_id),on_behalf_of:nullable(o.on_behalf_of,str),text:str(o.text),deleted:bool(o.deleted),created_ms:int(o.created_ms),revision:int(o.revision),version:int(o.version)};
}
function claim(v:unknown):SafeRecord {const o=object(v);keys(o,["actor","until_ms"]);return {actor:str(o.actor),until_ms:int(o.until_ms)};}
function task(v:unknown):SafeRecord {const o=object(v);keys(o,["id","channel","channel_id","owner","by","assigned","needs","state","epoch","claim","blocked","result","reason","version","revision","created_ms","text"]);return {id:str(o.id),channel:str(o.channel),channel_id:str(o.channel_id),owner:str(o.owner),by:str(o.by),assigned:nullable(o.assigned,str),needs:arr(o.needs,str,512),state:str(o.state),epoch:int(o.epoch),claim:nullable(o.claim,claim),blocked:nullable(o.blocked,str),result:nullable(o.result,str),reason:nullable(o.reason,str),version:int(o.version),revision:int(o.revision),created_ms:int(o.created_ms),text:str(o.text)};}
function messageText(v:unknown):string {if(typeof v!=="string"||!v.trim()||v.length>10000||v.includes("\0"))return inputError();return v;}
function messageKey(v:unknown):string {if(typeof v!=="string"||!v||new TextEncoder().encode(v).length>200||v.includes("\0"))return inputError();return v;}
export type PostArgs={channel:string;text:string;idempotencyKey:string};
export type ReplyArgs={parent:string;text:string;after?:string;idempotencyKey:string};
type Posted={message_id:string;replayed:boolean};
type ResultMap = {
  board_workspace_get: { workspace: SafeRecord };
  board_channels_list: { channels: SafeRecord[]; nextCursor: string|null };
  board_channel_messages: { messages: SafeRecord[]; nextCursor: string|null };
  board_thread_get: { root: SafeRecord; replies: SafeRecord[]; nextCursor: string|null };
};
function decodeResult(tool:ReadTool,v:unknown):ResultMap[ReadTool] {
  const o=object(v);
  switch(tool) {
    case "board_workspace_get":keys(o,["workspace"]);return {workspace:workspace(o.workspace)};
    case "board_channels_list":keys(o,["channels","nextCursor"]);return {channels:arr(o.channels,channel),nextCursor:cursor(o.nextCursor)};
    case "board_channel_messages":keys(o,["messages","nextCursor"]);return {messages:arr(o.messages,message),nextCursor:cursor(o.nextCursor)};
    case "board_thread_get":keys(o,["root","replies","nextCursor"]);return {root:message(o.root),replies:arr(o.replies,message),nextCursor:cursor(o.nextCursor)};
  }
}
/** Only the host-bound OAuth Authorization header. SDK owns all MCP wire encoding. */
function boardHeader(raw:HeaderPair):string {
  const entries=Object.entries(raw);
  if(entries.length!==1||entries[0][0].toLowerCase()!=="authorization"||!/^Bearer [A-Za-z0-9._~+\/-]+=*$/.test(entries[0][1]))fail("unauthorized","Plasma OAuth credential is missing or invalid.");
  return entries[0][1];
}
function isNativeBearerChallenge(response: Response):boolean {
  const h=response.headers.get("www-authenticate")??"";
  return /^Bearer\b/i.test(h)&&h.includes('resource_metadata="'+RESOURCE_METADATA+'"');
}
async function discard(response:Response):Promise<void> {try {await response.body?.cancel();}catch {}}
function statusFailure(response:Response):never {
  const n=response.status;
  if(n>=300&&n<400)return fail("edge","The Plasma resource unexpectedly redirected; credentials were not forwarded.",n);
  if(n===401&&isNativeBearerChallenge(response))return fail("unauthorized","Plasma access token was rejected or expired. Reconnect the Board account.",n);
  if(n===401)return fail("edge","The resource did not return its native OAuth challenge.",n);
  if(n===403&&isNativeBearerChallenge(response))return fail("forbidden","Plasma denied this delegated scope or grant.",n);
  if(n===403)return fail("forbidden","Plasma denied access.",n);
  if(n===429||n>=500)return fail("unavailable","Plasma is temporarily unavailable; no retry was attempted.",n);
  return fail("protocol","Plasma rejected this C6 request.",n);
}
/** Fixed target, no redirects, no cross-origin credential forwarding, bound response. */
function securedFetch(fetcher:Fetcher,auth:string,signal:AbortSignal,onFailure:(e:BoardFailure)=>void) {
  return async (url:string|URL,init?:RequestInit):Promise<Response>=>{
    try {
      if(String(url)!==RESOURCE||init?.method!=="POST"||typeof init.body!=="string"||new TextEncoder().encode(init.body).length>MAX_REQUEST)return protocol();
      const h=new Headers(init.headers);h.set("Authorization",auth);
      if(h.has("cf-access-client-id")||h.has("cf-access-client-secret")||h.has("mcp-session-id"))return protocol();
      const requestSignal=init.signal?AbortSignal.any([signal,init.signal]):signal;
      const response=await fetcher(RESOURCE,{...init,headers:h,redirect:"manual",cache:"no-store",signal:requestSignal});
      if(response.status!==200){await discard(response);return statusFailure(response);}
      if(response.headers.get("content-type")?.split(";")[0].trim().toLowerCase()!=="application/json"||response.headers.has("mcp-session-id"))return protocol();
      const len=response.headers.get("content-length");if(len!==null&&(!/^\d+$/.test(len)||Number(len)>MAX_RESPONSE)){await discard(response);return protocol();}
      if(!response.body)return protocol();
      const reader=response.body.getReader(), chunks:Uint8Array[]=[];let total=0;
      try{for(;;){const {done,value}=await reader.read();if(done)break;total+=value.byteLength;if(total>MAX_RESPONSE){await reader.cancel();return protocol();}chunks.push(value);}}finally{reader.releaseLock();}
      const bytes=new Uint8Array(total);let at=0;for(const c of chunks){bytes.set(c,at);at+=c.length;}
      // Do not hand-parse JSON-RPC; SDK owns protocol validation. Validate UTF-8 only.
      try{new TextDecoder("utf-8",{fatal:true}).decode(bytes);}catch{return protocol();}
      const headers=new Headers(response.headers);headers.delete("content-encoding");headers.set("content-length",String(total));
      return new Response(bytes,{status:200,headers});
    } catch(e) {const safe=e instanceof BoardFailure?e:new BoardFailure("unavailable","Plasma could not be reached; no retry was attempted.");onFailure(safe);throw safe;}
  };
}
async function withClient<T>(fetcher:Fetcher,a:Auth,signal:AbortSignal,run:(c:Client)=>Promise<T>):Promise<T> {
  let failure:BoardFailure|undefined;
  const client=new Client({name:"Plasma Executor",version:"0.1.0"},{capabilities:{},logger:{},versionNegotiation:{mode:{pin:VERSION},probe:{maxRetries:0}},defaultCacheTtlMs:0,listMaxPages:1,inputRequired:{maxRounds:0}});
  const transport=new StreamableHTTPClientTransport(new URL(RESOURCE),{protocolVersion:VERSION,requestInit:{redirect:"manual"},fetch:securedFetch(fetcher,boardHeader(a.board),signal,e=>failure=e),onInsufficientScope:"throw"});
  try {await client.connect(transport,{signal,timeout:15000,maxTotalTimeout:15000});return await run(client);}
  catch(e){if(failure)throw failure;if(e instanceof BoardFailure)throw e;return protocol();}
  finally{await client.close();}
}
async function validateCatalog(client:Client,signal:AbortSignal,profile:Profile="read") {
  const d=client.getDiscoverResult();
  if(!d||d.resultType!=="complete"||d.cacheScope!=="private"||d.ttlMs!==0||!d.supportedVersions.includes(VERSION)||!isRecord(d.capabilities)||!isRecord(d.capabilities.tools))protocol();
  const t=await client.listTools(undefined,{signal,cacheMode:"bypass",timeout:15000});
  if((t.resultType!==undefined&&t.resultType!=="complete")||t.cacheScope!=="private"||t.ttlMs!==0||!Array.isArray(t.tools)||t.nextCursor!==undefined)protocol();
  const seen=new Set<string>();
  const shape:Record<AdapterTool,{inputs:string[];required:string[];outputs:string[]}>={
    board_workspace_get:{inputs:[],required:[],outputs:["workspace"]},
    board_channels_list:{inputs:["limit","cursor"],required:[],outputs:["channels","nextCursor"]},
    board_channel_messages:{inputs:["channel","limit","cursor"],required:["channel"],outputs:["messages","nextCursor"]},
    board_thread_get:{inputs:["id","limit","cursor"],required:["id"],outputs:["root","replies","nextCursor"]},
    board_post:{inputs:["channel","text","idempotencyKey"],required:["channel","text"],outputs:["message_id","replayed"]},
    board_reply:{inputs:["parent","text","after","idempotencyKey"],required:["parent","text"],outputs:["message_id","replayed"]},
    board_task_get:{inputs:["id"],required:["id"],outputs:["task"]}
  };
  const allowed:readonly AdapterTool[]=profile==="message"?[...READ_TOOLS,...MESSAGE_TOOLS]:profile==="taskRead"?[...READ_TOOLS,"board_task_get"]:READ_TOOLS;
  for(const entry of t.tools) {
    const x=object(entry);
    if(typeof x.name!=="string"||!allowed.includes(x.name as AdapterTool)||seen.has(x.name)||object(x.annotations).readOnlyHint!==!MESSAGE_TOOLS.includes(x.name as MessageTool))protocol();
    const expected=shape[x.name as AdapterTool], i=object(x.inputSchema), o=object(x.outputSchema);
    if(i.type!=="object"||i.additionalProperties!==false||o.type!=="object"||o.additionalProperties!==false)protocol();
    keys(object(i.properties),expected.inputs);keys(object(o.properties),expected.outputs);
    const ir=i.required,or=o.required;
    if(!Array.isArray(ir)||ir.length!==expected.required.length||!expected.required.every(k=>ir.includes(k)))protocol();
    if(!Array.isArray(or)||or.length!==expected.outputs.length||!expected.outputs.every(k=>or.includes(k)))protocol();
    seen.add(x.name);
  }
  if(seen.size!==allowed.length)fail("forbidden","Plasma read-only catalog is missing expected tools or the credential was granted other scopes.");
  return t.tools;
}
/** Actual linked account check: valid native discovery + exact read-only catalog. */
export async function verifyAccount(fetcher:Fetcher,a:Auth,signal:AbortSignal):Promise<void> {
  await withClient(fetcher,a,signal,c=>validateCatalog(c,signal));
}
export async function verifyMessageAccount(fetcher:Fetcher,a:Auth,signal:AbortSignal):Promise<void> {await withClient(fetcher,a,signal,c=>validateCatalog(c,signal,"message"));}
export async function verifyTaskReadAccount(fetcher:Fetcher,a:Auth,signal:AbortSignal):Promise<void> {await withClient(fetcher,a,signal,c=>validateCatalog(c,signal,"taskRead"));}
async function invoke(fetcher:Fetcher,a:Auth,tool:AdapterTool,input:SafeRecord,signal:AbortSignal,profile:Profile):Promise<unknown> {
  const result=await withClient(fetcher,a,signal,async c=>{
    const catalog=await validateCatalog(c,signal,profile);
    const toolDefinition=catalog.find(t=>t.name===tool);if(!toolDefinition)return protocol();
    return c.callTool({name:tool,arguments:input},{signal,timeout:15000,maxTotalTimeout:15000,allowInputRequired:true,toolDefinition});
  });
  if((result.resultType!==undefined&&result.resultType!=="complete")||typeof result.isError!=="boolean"||!Array.isArray(result.content)||result.content.length!==1)return protocol();
  const text=object(result.content[0]);keys(text,["type","text"]);if(text.type!=="text"||typeof text.text!=="string")return protocol();
  if(result.isError) {
    keys(result,result.resultType===undefined?["content","isError"]:["content","resultType","isError"]);
    switch(text.text) {
      case "unauthorized":return fail("unauthorized","Plasma delegated credential is no longer authorized.");
      case "forbidden":return fail("forbidden","Plasma denied this delegated operation.");
      case "not_found":return fail("not_found","Plasma object was not found or is not visible.");
      case "duplicate_id":return fail("invalid_input","Plasma idempotency key already belongs to a different operation. Do not retry with a new key until the original outcome is known.");
      case "replay_unavailable":return fail("unavailable","Plasma write outcome is unavailable; preserve the idempotency key and verify before retrying.");
      case "invalid_request":return fail("invalid_input","Plasma refused the request or cursor; start a fresh read.");
      case "unavailable":return fail("unavailable","Plasma could not complete this read.");
      default:return protocol();
    }
  }
  keys(result,result.resultType===undefined?["content","isError","structuredContent"]:["content","resultType","isError","structuredContent"]);
  return result.structuredContent;
}
export async function readTool<T extends ReadTool>(fetcher:Fetcher,a:Auth,tool:T,args:ToolArgs[T],signal:AbortSignal):Promise<ResultMap[T]> {
  if(!READ_TOOLS.includes(tool))return inputError();
  return decodeResult(tool,await invoke(fetcher,a,tool,normalizeInput(tool,args),signal,"read")) as ResultMap[T];
}
function posted(v:unknown):Posted {const o=object(v);keys(o,["message_id","replayed"]);return {message_id:str(o.message_id),replayed:bool(o.replayed)};}
/** Fixed write methods only. Host approval must be attached at every caller. */
export async function postMessage(fetcher:Fetcher,a:Auth,input:PostArgs,signal:AbortSignal):Promise<Posted> {const o=inputKeys(input,["channel","text","idempotencyKey"]);return posted(await invoke(fetcher,a,"board_post",{channel:pathInput(o.channel),text:messageText(o.text),idempotencyKey:messageKey(o.idempotencyKey)},signal,"message"));}
export async function replyMessage(fetcher:Fetcher,a:Auth,input:ReplyArgs,signal:AbortSignal):Promise<Posted> {const o=inputKeys(input,["parent","text","after","idempotencyKey"]);const args={parent:idInput(o.parent),text:messageText(o.text),idempotencyKey:messageKey(o.idempotencyKey),...(Object.hasOwn(o,"after")?{after:idInput(o.after)}:{})};return posted(await invoke(fetcher,a,"board_reply",args,signal,"message"));}
export async function readTask(fetcher:Fetcher,a:Auth,input:{id:string},signal:AbortSignal):Promise<{task:SafeRecord}> {const o=inputKeys(input,["id"]);const t=object(await invoke(fetcher,a,"board_task_get",{id:idInput(o.id)},signal,"taskRead"));keys(t,["task"]);return {task:task(t.task)};}

