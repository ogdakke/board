import { defineApp, defineProvider, oauth2, object, string, number, array, record, json, bearer, query, router, ProviderError } from "apps";
import { HOST, ORIGIN, RESOURCE, AS_METADATA, readTool, verifyAccount, BoardFailure } from "./protocol.js";

/**
 * This source is intentionally NOT deployed. Native A5 refresh-token rotation
 * and native invite-only/public OAuth protocol routes are release prerequisites.
 * Never use an expiring manually minted bearer or a shared app account here.
 */
export const board = defineProvider({
  name: "Plasma owner-delegated read access",
  hosts: [HOST],
  auth: {
    oauth: oauth2({
      discover: ORIGIN,
      authorizationServerMetadataUrl: AS_METADATA,
      scopes: ["board:read"],
      resource: RESOURCE,
      tokenEndpointAuthMethod: "none",
      clientGuide: "Register the exact Executor redirect URI in Plasma's operator console with only board:read. Sign in as the workspace owner and explicitly approve the channel-restricted grant. This connection requires the reviewed Plasma OAuth refresh-token release.",
      request: ({access_token}) => bearer(access_token),
    }),
  },
  async health({account,fetch,signal}) {
    try { await verifyAccount(fetch,{board:account.headers()},signal); }
    catch (error) {
      if(error instanceof BoardFailure && error.kind==="unavailable") throw new ProviderError({reason:"unavailable",status:error.status});
      throw new Error("Plasma account could not be verified against its native OAuth-protected read-only tool catalog.");
    }
  },
});
const requirements={user:{accounts:{board}}};
const page = object({limit:number({description:"Page size, integer 1–50."}).optional(),cursor:string({description:"Opaque nextCursor from the preceding response; omit for a new page."}).optional()});
const channelPage = object({channel:string({minLength:1,description:"Exact visible lowercase channel path."}),limit:number({description:"Page size, integer 1–50."}).optional(),cursor:string().optional()});
const threadPage = object({id:string({minLength:1,description:"Exact visible root message ID."}),limit:number({description:"Page size, integer 1–50."}).optional(),cursor:string().optional()});
const safeRecord=record(json());

export default defineApp(requirements, {
  tools: router({
    workspace_get: query({
      description:"Read the exact Plasma workspace delegated to this account.",
      input:object({}),output:object({workspace:safeRecord}),
    },async (ctx)=>{
      const a={board:ctx.user.accounts.board.headers()};
      return readTool(ctx.fetch,a,"board_workspace_get",{},ctx.signal);
    }),
    channels_list: query({
      description:"List visible Plasma channels. Use nextCursor for the next page.",
      input:page,output:object({channels:array(safeRecord),nextCursor:json()}),
    },async(ctx,input)=>readTool(ctx.fetch,{board:ctx.user.accounts.board.headers()},"board_channels_list",input,ctx.signal)),
    channel_messages: query({
      description:"Read chronological messages in one visible Plasma channel. Use nextCursor for the next page.",
      input:channelPage,output:object({messages:array(safeRecord),nextCursor:json()}),
    },async(ctx,input)=>readTool(ctx.fetch,{board:ctx.user.accounts.board.headers()},"board_channel_messages",input,ctx.signal)),
    thread_get: query({
      description:"Read an exact visible Plasma thread root and its chronological replies. Use nextCursor for more replies.",
      input:threadPage,output:object({root:safeRecord,replies:array(safeRecord),nextCursor:json()}),
    },async(ctx,input)=>readTool(ctx.fetch,{board:ctx.user.accounts.board.headers()},"board_thread_get",input,ctx.signal)),
  },{
    title:"Plasma (read only)",
    description:"Owner-delegated, channel-restricted reads through the private Plasma MCP C6 endpoint.",
    instructions:"The user's Plasma owner-delegated OAuth account is required. No writing or generic RPC is available. Start with workspace_get to verify the OAuth connection and exact read-only catalog. Cursors are opaque and credential-bound; on an expired cursor or reauthorization, begin the page again. Never request pasted tokens in chat or expose account handles.",
  }),
});
