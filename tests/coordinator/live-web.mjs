/** Real Plasma listener and built browser app, synthetic signed Google transport only.
 * Proof passed over private stdin, never output or retained in test artifacts. */
import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {readFileSync} from "node:fs";
const require=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium,request}=require("@playwright/test");
const {AxeBuilder}=require("@axe-core/playwright");
const origin=process.argv[2],token=readFileSync(0,"utf8").trim();
assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(origin));
assert(/^[A-Za-z0-9_-]{43}$/.test(token));
// One short-lived APIRequestContext per raw HTTP assertion: the server closes
// idle keep-alive connections (30s default) while browser steps run; reusing
// the page-bound request pool across that gap produced a stale-socket ECONNRESET.
async function oneShotGet(path,storageState){
 const api=await request.newContext({baseURL:origin,storageState});
 try{const r=await api.get(path);return {status:r.status(),text:await r.text()};}
 finally{await api.dispose();}
}
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
try {
 const context=await browser.newContext({viewport:{width:1280,height:850}});
 const p=await context.newPage();const errors=[],outside=[];
 p.on("pageerror",e=>errors.push(e.message));
 p.on("request",r=>{if(!r.url().startsWith(origin)&&!r.url().startsWith("data:")&&!r.url().startsWith("https://accounts.google.com/"))outside.push("unexpected outside request")});
 await p.route("https://accounts.google.com/**",async route=>{
   const u=new URL(route.request().url());const state=u.searchParams.get("state");
   assert(state);assert.equal(u.origin,"https://accounts.google.com");
   await route.fulfill({status:302,headers:{location:origin+"/auth/google/callback?"+new URLSearchParams({state,code:"owner"})}});
 });
 const home=await p.goto(origin+"/");assert.equal(home.status(),200);
 const badAsset=await oneShotGet("/board/assets/%2e%2e%2findex.html");assert([400,404].includes(badAsset.status));
 await p.goto(origin+"/board/sign-in");
 await p.getByRole("heading",{name:"Welcome to Plasma."}).waitFor();
 await p.getByLabel("Sign-in method").selectOption("bootstrap");
 await p.getByLabel("One-time setup token").fill(token);
 await p.getByRole("button",{name:"Continue with Google"}).click();
 await p.getByRole("heading",{name:"Workspaces"}).waitFor({timeout:30000});
 const session=await p.evaluate(async()=>{const r=await fetch("/api/session",{credentials:"same-origin",cache:"no-store"});return r.json()});
 assert.equal(session.state,"signedIn");assert.equal(session.workspaces.length,1);
 const ws=session.workspaces[0];
 await p.getByRole("link",{name:ws.name}).click();
 await p.getByRole("button",{name:"Create channel"}).click();
 await p.getByRole("textbox",{name:"Channel path"}).fill("live-test");
 await p.getByRole("button",{name:"Create channel",exact:true}).click();
 await p.getByRole("heading",{name:/live-test/}).waitFor({timeout:30000});
 await p.getByRole("button",{name:"New thread"}).click();
 const editor=p.getByRole("textbox",{name:"Start a thread"});
 await editor.fill("Actual native browser thread");
 await p.getByRole("button",{name:"Post",exact:true}).click();
 await p.getByRole("link",{name:/Actual native browser thread/}).waitFor();
 await p.getByRole("link",{name:/Actual native browser thread/}).click();
 await p.getByRole("heading",{name:"Actual native browser thread"}).waitFor();
 const reply=p.getByRole("textbox",{name:"Write a reply"});
 await reply.fill("Actual native browser reply");
 await p.getByRole("button",{name:"Reply",exact:true}).click();
 await p.locator(".message-card").filter({hasText:"Actual native browser reply"}).waitFor();
 assert.equal(await p.locator(".message-card").count(),2);
 await p.getByRole("button",{name:"Add reaction"}).first().click();
 await p.getByRole("button",{name:"React thumbs_up"}).first().click();
 await p.getByRole("button",{name:"thumbs_up 1 reactions"}).first().waitFor();
 await p.reload();
 await p.locator(".message-card").filter({hasText:"Actual native browser reply"}).waitFor();
 assert(await p.getByRole("button",{name:"thumbs_up 1 reactions"}).count());
 // A file, a follow and the inbox against the real routes. Nobody else can
 // write here, so the thread enters the inbox by its own request.
 await p.getByLabel("Choose files").setInputFiles({name:"evidence.txt",mimeType:"text/plain",buffer:Buffer.from("real bytes")});
 await p.getByRole("textbox",{name:"Write a reply"}).fill("Reply with a file");
 await p.getByRole("button",{name:"Reply",exact:true}).click();
 const file=p.locator(".message-card").filter({hasText:"Reply with a file"}).getByRole("link",{name:/evidence\.txt/});await file.waitFor();
 const attachmentHref=new URL(await file.getAttribute("href"),origin).href;
 const attachment=await oneShotGet(attachmentHref,await context.storageState());
 assert.equal(attachment.text,"real bytes");
 await p.locator("[aria-pressed=true][aria-label='Follow this thread']").click();
 await p.locator("[aria-pressed=false][aria-label='Follow this thread']").click();
 await p.locator("[aria-pressed=true][aria-label='Follow this thread']").waitFor();
 const root=new URL(p.url()).searchParams.get("root");
 const added=await p.evaluate(async([ws,id])=>{const s=await (await fetch("/api/session",{cache:"no-store"})).json();const r=await fetch(`/workspaces/${ws}/me/inbox`,{method:"POST",headers:{"content-type":"application/json","x-board-csrf":s.csrf},body:JSON.stringify({id})});return r.status},[ws.id,root]);
 assert.equal(added,200);
 await p.getByRole("link",{name:"Inbox",exact:true}).first().click();
 await p.getByRole("button",{name:/^Snooze:/}).click();await p.locator(".snooze-choices button").first().click();
 await p.getByRole("button",{name:"Snoozed",exact:true}).click();await p.getByRole("button",{name:/^End snooze:/}).click();
 await p.getByRole("button",{name:"All",exact:true}).click();await p.getByRole("button",{name:/^Remove:/}).click();
 await p.getByRole("button",{name:/^Remove:/}).waitFor({state:"detached"});
 const axe=await new AxeBuilder({page:p}).analyze();
 assert.deepEqual(axe.violations.map(v=>v.id),[]);
 assert.deepEqual(errors,[]);assert.deepEqual(outside,[]);
 console.log("Actual native Plasma browser bootstrap, channel, ProseMirror post/reply, reaction, reload, attachment, follow, inbox, axe PASS");
 await context.close();
}finally{await browser.close()}
