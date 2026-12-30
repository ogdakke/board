/** Browser at a real disposable local listener; remote IdP origin is intercepted. */
import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {randomBytes,createHash} from "node:crypto";
const {chromium}=createRequire(new URL("../../web/package.json",import.meta.url))("@playwright/test");
const origin=process.argv[2]; assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(origin));
const callback="http://127.0.0.1:38080/callback",scope="board:read";
const r=await fetch(origin+"/oauth/register",{method:"POST",headers:{"Content-Type":"application/json"},
  body:JSON.stringify({client_name:"OIDC browser fixture",redirect_uris:[callback],scope})});
assert.equal(r.status,201);const client=(await r.json()).client_id;assert(client);
// RFC 6749: omitted scope uses the documented default; ignore a benign extension.
const q=new URLSearchParams({response_type:"code",client_id:client,redirect_uri:callback,prompt:"consent",
  state:randomBytes(32).toString("base64url"),resource:origin+"/mcp",code_challenge_method:"S256",
  code_challenge:createHash("sha256").update(randomBytes(32).toString("base64url")).digest("base64url")});
const b=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox"]});
try {
 const p=await b.newPage();let challenged=false,resumed=false;
 p.on("response",r=>{if(challenged && r.url()===origin+"/oauth/authorize?"+q && r.status()===200)resumed=true});
 await p.route("https://idp.example.invalid/**",route=>{
   const url=new URL(route.request().url());assert.equal(url.pathname,"/realms/staff/authorize");
   const q=url.searchParams;assert.equal(q.get("redirect_uri"),origin+"/auth/staff/callback");
   assert.equal(q.get("code_challenge_method"),"S256");assert(q.get("nonce"));challenged=true;
   return route.fulfill({status:302,headers:{location:origin+"/auth/staff/callback?"+new URLSearchParams({state:q.get("state"),code:"link"})}});
 });
 const res=await p.goto(origin+"/oauth/authorize?"+q);assert.equal(res.status(),401);
 const picker=p.getByLabel("Sign-in provider");assert.deepEqual(await picker.locator("option").allTextContents(),["google","staff"]);
 await picker.selectOption("staff");await p.locator("#oauth-signin").click();
 await p.locator("#consent").waitFor({timeout:30000});
 assert(challenged && resumed);assert.equal(p.url(),origin+"/oauth/authorize?"+q);
 const session=await p.evaluate(async()=>(await fetch("/api/session")).json());assert.equal(session.state,"signedIn");
 console.log("DCR → second OIDC provider selection → signed callback → original MCP consent passed");
} finally {await b.close()}
