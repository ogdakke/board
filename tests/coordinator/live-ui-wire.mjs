/** Real Plasma listener and built browser app, synthetic signed Google transport only.
 * Proof passed over private stdin, never output or retained in test artifacts. */
import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {readFileSync,mkdirSync} from "node:fs";
import {join} from "node:path";
import {settleFiniteAnimations} from "../axe-settle.mjs";
const require=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium}=require("@playwright/test");
const {AxeBuilder}=require("@axe-core/playwright");
const origin=process.argv[2],token=readFileSync(0,"utf8").trim();
const output=process.env.PLASMA_UI_SCREENSHOTS;
if(output)mkdirSync(output,{recursive:true});
async function shot(p,name){if(output)await p.screenshot({path:join(output,name+".png")})}
async function setTheme(p,theme){await p.getByRole("button",{name:/Account menu/}).first().click();await p.getByLabel("Appearance").first().selectOption(theme);await p.keyboard.press("Escape");await p.waitForTimeout(70);await p.locator(".main-content").click({position:{x:4,y:4}})}
assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(origin));
assert(/^[A-Za-z0-9_-]{43}$/.test(token));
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
 assert([400,404].includes((await p.request.get(origin+"/board/assets/%2e%2e%2findex.html")).status()));
 await p.goto(origin+"/board/sign-in");
 await p.getByRole("heading",{name:"Welcome to Plasma."}).waitFor();
 await shot(p,"01-sign-in");
 assert.deepEqual(await p.getByLabel("Identity provider").locator("option").allTextContents(),["google","staff"]);
 await p.getByLabel("Identity provider").selectOption("staff");
 await p.getByRole("button",{name:"Continue with Staff"}).waitFor();
 await p.getByLabel("Identity provider").selectOption("google");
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
 await editor.fill("Release notes · Winter build");
 await p.getByRole("button",{name:"Post",exact:true}).click();
 await p.getByRole("link",{name:/Release notes · Winter build/}).waitFor();
 const getThreads=async(limit,before)=>p.evaluate(async({base,limit,before})=>{const q=new URLSearchParams({channel:"live-test",limit:String(limit)});if(before)q.set("before",before);const r=await fetch(base+"/threads?"+q,{credentials:"same-origin",cache:"no-store"});if(!r.ok)throw Error("thread lookup failed");return r.json()},{base:ws.apiBase,limit,before});
 const one=await getThreads(1);
 {assert.equal(one.threads.length,1);assert.equal(one.older,null);assert.equal(one.threads[0].message.author.verified,true);assert.equal(one.threads[0].message.author.id,session.actor.id);assert.equal(one.threads[0].message.by.actor,session.actor.id);assert.equal(await p.getByRole("button",{name:"Load older"}).count(),0);assert.equal(await p.getByText("Unverified actor",{exact:true}).count(),0)}
 await shot(p,"02-channel-light");
 await setTheme(p,"dark");
 await p.locator("html.dark").waitFor();
 await shot(p,"03-channel-dark");
 await setTheme(p,"light");

 await p.getByRole("link",{name:/Release notes · Winter build/}).click();
 await p.getByRole("heading",{name:"Release notes · Winter build"}).waitFor();
 const reply=p.getByRole("textbox",{name:"Write a reply"});
 await reply.fill("Native transport and authorization are tested. Ready for review.");
 assert.equal(await p.getByRole("button",{name:"Reply",exact:true}).textContent(),"");await p.getByRole("button",{name:"Reply",exact:true}).click();
 await p.locator(".message-card").filter({hasText:"Native transport and authorization are tested. Ready for review."}).waitFor();
 {assert.equal(await p.locator(".message-card").count(),2);assert.equal(await p.locator(".message-card .message-meta strong").filter({hasText:session.actor.name}).count(),2);assert.equal(await p.getByText("Unverified actor",{exact:true}).count(),0)}
 // The authenticated actor is offered by the real scoped mention endpoint.
 if(ws.operations.includes("actors")){
   await p.getByRole("textbox",{name:"Write a reply"}).pressSequentially("@"+session.actor.name.slice(0,5));
   await p.getByRole("listbox",{name:"Mention people and agents"}).waitFor();
   await p.getByRole("option",{name:new RegExp(session.actor.name)}).first().waitFor();
   await p.keyboard.press("Escape");
   await p.getByRole("textbox",{name:"Write a reply"}).fill("");
 }
 // Nested target picker is contextual; selecting changes the actual persisted parent.
 const nestedCard=p.locator(".message-card").filter({hasText:"Native transport and authorization are tested. Ready for review."});
 await nestedCard.hover();await nestedCard.getByRole("button",{name:"Reply to this message"}).click();
 await p.getByText("Replying to "+session.actor.name,{exact:true}).waitFor();
 await p.getByRole("textbox",{name:"Write a reply"}).fill("The review checklist is ready.");
 await p.getByRole("button",{name:"Reply",exact:true}).click();
 await p.locator(".message-card").filter({hasText:"The review checklist is ready."}).waitFor();
 assert(await p.locator(".reply-context").count());
 await p.getByRole("button",{name:"Add reaction"}).first().click();
 await p.getByRole("button",{name:"React thumbs_up"}).first().click();
 await p.getByRole("button",{name:"thumbs_up 1 reactions"}).first().waitFor();
 await p.reload();
 await p.locator(".message-card").filter({hasText:"Native transport and authorization are tested. Ready for review."}).waitFor();
 assert(await p.getByRole("button",{name:"thumbs_up 1 reactions"}).count());
 const threadUrl=p.url();
 await shot(p,"04-thread-light");
 await settleFiniteAnimations(p,"native live ui thread light");
 let axe=await new AxeBuilder({page:p}).analyze();
 assert.deepEqual(axe.violations.map(v=>v.id),[],JSON.stringify(axe.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>({target:n.target,html:n.html,summary:n.failureSummary}))}))));
 await setTheme(p,"dark");
 await p.locator("html.dark").waitFor();
 await shot(p,"05-thread-dark");
 await settleFiniteAnimations(p,"native live ui thread dark");
 axe=await new AxeBuilder({page:p}).analyze();assert.deepEqual(axe.violations.map(v=>v.id),[],JSON.stringify(axe.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>({target:n.target,html:n.html,summary:n.failureSummary}))}))));
 // Same authenticated browser storage, resize and check actual responsive UI.
 await p.setViewportSize({width:390,height:844});await shot(p,"06-thread-mobile-dark");
 await settleFiniteAnimations(p,"native live ui thread mobile dark");
 axe=await new AxeBuilder({page:p}).analyze();assert.deepEqual(axe.violations.map(v=>v.id),[],JSON.stringify(axe.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>({target:n.target,html:n.html,summary:n.failureSummary}))}))));
 assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),390);
 await p.evaluate(()=>{localStorage.setItem("board-theme","light")});await p.reload();
 await p.locator(".message-card").filter({hasText:"Native transport and authorization are tested. Ready for review."}).waitFor();
 await shot(p,"07-thread-mobile-light");
 await settleFiniteAnimations(p,"native live ui thread mobile light");
 axe=await new AxeBuilder({page:p}).analyze();assert.deepEqual(axe.violations.map(v=>v.id),[],JSON.stringify(axe.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>({target:n.target,html:n.html,summary:n.failureSummary}))}))));
 await p.setViewportSize({width:320,height:780});assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),320);
 await p.getByRole("button",{name:"Open workspace menu"}).click();await p.getByRole("dialog",{name:"Workspace menu"}).waitFor();await p.keyboard.press("Escape");
 await p.setViewportSize({width:1280,height:850});
 await p.locator(".breadcrumb-back").click();
 await p.getByRole("heading",{name:/live-test/}).waitFor();
 await p.getByRole("button",{name:"New thread"}).click();
 await p.getByRole("textbox",{name:"Start a thread"}).fill("QA plan · Native browser");
 await p.getByRole("button",{name:"Post",exact:true}).click();
 await p.getByRole("link",{name:/QA plan · Native browser/}).waitFor();
 const first=await getThreads(1);const all=await getThreads(2);
 {assert(first.older);assert.equal(first.threads.length,1);assert.equal(all.threads.length,2);assert.equal(all.older,null);const last=await getThreads(1,first.older);assert.equal(last.threads.length,1);assert.equal(last.older,null);assert.notEqual(first.threads[0].message.id,last.threads[0].message.id)}
 // Produce actual, realistic project activity in the disposable workspace.
 const seeded=await p.evaluate(async ({base,csrf})=>{
   const post=async(path,body)=>{const r=await fetch(base+path,{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-CSRF":csrf},body:JSON.stringify(body)});if(!r.ok)throw Error("fixture mutation failed: "+r.status);return r.json()};
   for(const path of ["engineering","design","platform","releases"])await post("/channels",{path});
   const titles=[
     ["Database migrations · production checklist","Review the final migration plan and backup verification."],
     ["Design tokens for dark mode","Align visual density and the color system across views."],
     ["API authentication edge cases","Verify expired sessions, stale proofs and revoked membership."],
     ["MCP transport · integration status","Document real capabilities, errors and supported workflows."],
     ["Reduce initial bundle size","Measure the baseline before moving technical views behind lazy loading."],
     ["Release readiness review","Final pass on tests, deployment and operational runbook."]
   ];
   for(const [title,body] of titles)await post("/messages",{channel:"live-test",id:crypto.randomUUID(),text:title+"\n\n"+body});
   const detail=(await post("/messages",{channel:"live-test",id:crypto.randomUUID(),text:"Workspace delivery · December review\n\nThe native runtime now handles authenticated browser requests and atomic dependency updates.\n\nNext steps\n- Verify the production configuration.\n- Record the final release candidate.\n\n```ts\nconst status = await workspace.health();\nif (status.ready) await publish();\n```"})).message;
   await post("/messages",{re:detail.id,id:crypto.randomUUID(),text:"The browser acceptance run is green. The remaining review is production configuration."});
   await post("/messages",{re:detail.id,id:crypto.randomUUID(),text:"Document the deployment command and verify the backup before release."});
   return detail.id;
 },{base:ws.apiBase,csrf:session.csrf});
 await p.reload();await p.locator("main").getByRole("link",{name:/Workspace delivery · December review/}).waitFor();
 assert.equal(await p.getByRole("button",{name:"Load older"}).count(),0);
 await shot(p,"08-populated-channel-light");await setTheme(p,"dark");await shot(p,"09-populated-channel-dark");await setTheme(p,"light");
 await p.locator("main").getByRole("link",{name:/Workspace delivery · December review/}).click();
 await p.getByRole("heading",{name:"Workspace delivery · December review"}).waitFor();
 await p.locator(".code-frame span[class^=syntax-]").first().waitFor({state:"visible"});
 await shot(p,"10-populated-thread-light");await setTheme(p,"dark");await shot(p,"11-populated-thread-dark");
 await p.setViewportSize({width:390,height:844});await shot(p,"12-populated-thread-mobile-dark");assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),390);
 await p.evaluate(()=>localStorage.setItem("board-theme","light"));await p.reload();await p.getByRole("heading",{name:"Workspace delivery · December review"}).waitFor();
 await shot(p,"13-populated-thread-mobile-light");
 await p.locator(".breadcrumb-back").click();await p.locator("main").getByRole("link",{name:/Workspace delivery · December review/}).waitFor();await shot(p,"14-populated-channel-mobile-light");assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),390);


 assert.deepEqual(errors,[]);assert.deepEqual(outside,[]);
 console.log("Actual authenticated native browser and wire: persisted author, exact pagination, post/reply, reaction, reload, desktop/mobile light/dark axe PASS");
 await context.close();
}finally{await browser.close()}
