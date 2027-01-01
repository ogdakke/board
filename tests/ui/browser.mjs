/** Browser checks against the built UI and disposable test-only producer, NOT live backend. */
import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {mkdir} from "node:fs/promises";
import {makeFixture} from "./fixture-server.mjs";
import {settleFiniteAnimations} from "../axe-settle.mjs";
const require=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium}=require("@playwright/test");
const {AxeBuilder}=require("@axe-core/playwright");
const fixture=await makeFixture();
let browser;
const output=process.env.UI_SCREENSHOTS;
if(output)await mkdir(output,{recursive:true});
async function checkOverflow(page,width){assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width,"horizontal overflow")}
// Code colors come from the highlighter's own theme, which does not reach 4.5:1 everywhere.
async function axe(page,label){await settleFiniteAnimations(page,label);const a=await new AxeBuilder({page}).exclude(".code-frame").exclude(".diff-frame").analyze();if(a.violations.length)console.log(label,JSON.stringify(a.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>({target:n.target,summary:n.failureSummary}))})),null,2));assert.deepEqual(a.violations.map(v=>v.id),[],label)}
try {
 browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox"]});
 const ctx=await browser.newContext({viewport:{width:1280,height:850}});
 const page=await ctx.newPage();const errors=[];const outside=[];page.on("pageerror",e=>errors.push(e.message));page.on("request",r=>{if(!r.url().startsWith(fixture.origin)&&!r.url().startsWith("data:")) outside.push(r.url())});
 fixture.setInject(false);
 await page.goto(fixture.origin+"/board/channel?workspace=w1&path=engineering");await page.getByRole("heading",{name:"Plasma is not connected yet."}).waitFor();assert(!await page.getByText("Release notes", {exact:false}).count());
 fixture.setInject(true);fixture.setSigned(false);
 await page.reload();await page.getByRole("heading",{name:"Welcome to Plasma."}).waitFor();await page.getByRole("button",{name:/Continue with Google/}).waitFor();await axe(page,"signed out");if(output)await page.screenshot({path:output+"/desktop-signin.png"});
 await page.getByLabel("Sign-in method").selectOption("invite");await page.getByLabel("Workspace ID").fill("w1");await page.getByLabel("Invitation token").fill("reject-url");await page.getByRole("button",{name:/Continue with Google/}).click();await page.getByRole("alert").waitFor();assert(!page.url().includes("reject-url"));
 await page.getByLabel("Sign-in method").selectOption("bootstrap");assert.equal(await page.getByLabel("Workspace ID").count(),0);assert.equal(await page.getByLabel("One-time setup token").inputValue(),"");await page.getByLabel("One-time setup token").fill("fixture-bootstrap");
 await page.route("https://accounts.google.com/**",route=>route.fulfill({status:200,contentType:"text/html",body:"<!doctype html><title>Fixture Google navigation</title>"}));await page.getByRole("button",{name:/Continue with Google/}).click();await page.waitForURL("https://accounts.google.com/o/oauth2/v2/auth?fixture=1");assert(!page.url().includes("fixture-bootstrap"));assert(outside.every(url=>url==="https://accounts.google.com/o/oauth2/v2/auth?fixture=1"));outside.splice(0);await page.unroute("https://accounts.google.com/**");
 fixture.setSigned(true);await page.goto(fixture.origin+"/board/channel?workspace=w1&path=engineering");
 await page.getByRole("heading",{name:/engineering/}).waitFor();await page.locator("main").getByText("Release notes · Winter build",{exact:true}).waitFor();
 await checkOverflow(page,1280);await axe(page,"desktop channel");
 if(output)await page.screenshot({path:output+"/desktop-channel.png",fullPage:true});
 await page.getByRole("button",{name:"New thread"}).click();const draft=page.getByRole("textbox",{name:"Start a thread"});await draft.fill("Browser fixture post");assert(await draft.evaluate(e=>document.activeElement===e));
 // A failed POST may have committed; Retry sends the same pending post with the same idempotency key.
 const posts=[];await page.route("**/fixture/w1/messages",async route=>{if(route.request().method()==="POST"){posts.push(route.request().postDataJSON());if(posts.length===1)return route.abort("connectionreset")}return route.continue()});
 await draft.press("ControlOrMeta+Enter");await page.locator(".pending-post").getByRole("button",{name:"Retry",exact:true}).waitFor();assert.equal(posts.length,1);
 await page.locator(".pending-post").getByRole("button",{name:"Retry",exact:true}).click();for(let i=0;i<300&&posts.length<2;i++)await page.waitForTimeout(50);assert.equal(posts.length,2);
 await page.locator("main").getByText("Browser fixture post",{exact:true}).waitFor();assert.deepEqual(posts[0],posts[1]);await page.unroute("**/fixture/w1/messages");
 await page.locator("main").getByRole("link",{name:/Release notes · Winter build/}).click();await page.getByRole("heading",{name:"Release notes · Winter build"}).waitFor();
 await page.getByText("Pierre highlights",{exact:true}).waitFor();await page.getByText("Pierre diffs",{exact:true}).waitFor();
 await page.locator("span[class^=syntax-]").first().waitFor({state:"attached"});
 await page.locator("diffs-container").first().waitFor({state:"attached"});
 await page.getByRole("button",{name:"Tree view"}).click();await page.locator(".attachment-tree-widget").waitFor();
 await page.getByRole("button",{name:"List view"}).click();
 await page.getByRole("textbox",{name:"Write a reply"}).fill("Browser fixture reply");
 await page.getByRole("button",{name:"Reply",exact:true}).click();await page.locator(".message-card").filter({hasText:"Browser fixture reply"}).waitFor();
 // Files go up once with the post. An oversized one is refused before anything is posted.
 const choose=async(...files)=>page.getByLabel("Choose files").setInputFiles(files.map(([name,size])=>({name,mimeType:"text/plain",buffer:Buffer.alloc(size,97)})));
 const send=page.getByRole("button",{name:"Reply",exact:true});await choose(["huge.txt",2000]);await send.click();await page.getByText("This is larger than the connected Plasma allows.").waitFor();
 await page.locator(".pending-post").getByRole("button",{name:"Discard",exact:true}).click();await page.locator(".pending-post").waitFor({state:"detached"});
 await choose(["räport 1.txt",12],["two.txt",5]);await send.click();await page.getByRole("link",{name:/räport 1\.txt/}).waitFor();await page.getByRole("link",{name:/two\.txt/}).waitFor();assert.equal(await page.getByRole("list",{name:"Files to attach"}).count(),0);
 assert.deepEqual(await page.getByRole("list",{name:"Labels"}).allInnerTexts(),["status: planned"]);
 const bell=page.getByRole("button",{name:"Follow this thread"});assert.equal(await bell.getAttribute("aria-pressed"),"false");await bell.click();await page.locator("[aria-pressed=true][aria-label='Follow this thread']").waitFor();await page.getByRole("button",{name:"Refresh thread"}).click();await page.locator("[aria-pressed=true][aria-label='Follow this thread']").waitFor();
 await checkOverflow(page,1280);await axe(page,"desktop thread");if(output)await page.screenshot({path:output+"/desktop-thread.png",fullPage:true});
 // Technical components are lazy, and no content-derived URL fetched outside origin.
 await page.getByRole("navigation",{name:"Workspace navigation"}).getByRole("link",{name:"Search",exact:true}).click();await page.getByRole("textbox",{name:"Search threads"}).fill("native HTTP");await page.getByRole("button",{name:"Search",exact:true}).click();await page.locator("main").getByText("Native HTTP transport",{exact:true}).waitFor();assert(!page.url().includes("native"));
 await page.getByRole("navigation",{name:"Workspace navigation"}).getByRole("link",{name:"Inbox",exact:true}).click();await page.getByRole("heading",{name:"Inbox"}).waitFor();await page.locator(".inbox-detail-header h2").waitFor();await page.getByText("0 unread",{exact:true}).waitFor();
 await page.getByRole("button",{name:/Mark unread:/}).click();await page.getByText("1 unread",{exact:true}).waitFor();await page.getByRole("button",{name:/^Snooze:/}).click();await axe(page,"inbox");if(output)await page.screenshot({path:output+"/desktop-inbox.png",fullPage:true});await page.getByRole("button",{name:"Tomorrow morning"}).click();await page.getByText("You’re caught up").waitFor();
 await page.getByRole("button",{name:"Snoozed",exact:true}).click();await page.getByRole("button",{name:/End snooze:/}).click();await page.getByText("Nothing snoozed").waitFor();await page.getByRole("button",{name:"All",exact:true}).click();await page.getByRole("button",{name:/Mark unread:/}).click();await page.getByText("1 unread",{exact:true}).waitFor();await page.getByRole("button",{name:/^Remove:/}).click();await page.getByRole("button",{name:"Unread",exact:true}).click();await page.getByText("Nothing unread").waitFor();
 await page.getByRole("navigation",{name:"Workspace navigation"}).getByRole("link",{name:"Tasks",exact:true}).click();await page.locator("main").getByText("Review the SQLite migration",{exact:true}).first().waitFor();await page.locator("main").getByRole("link",{name:/Review the SQLite migration/}).click();await page.getByRole("button",{name:"Claim task"}).click();await page.getByRole("button",{name:"Complete task"}).waitFor();assert(!await page.getByText("fixture-secret-claim-proof").count());
 await page.getByRole("button",{name:"Renew lease"}).click();await page.getByRole("button",{name:"Release claim"}).waitFor();await page.getByRole("button",{name:"Release claim"}).click();await page.getByRole("button",{name:"Claim task"}).click();await page.getByRole("button",{name:"Complete task"}).waitFor();await page.reload();await page.getByText("Claimed by this actor; proof unavailable in this tab.").waitFor();assert.equal(await page.getByRole("button",{name:"Complete task"}).count(),0);
 await page.getByRole("link",{name:"Tasks",exact:true}).first().click();await page.getByRole("button",{name:"New task",exact:true}).click();await page.getByLabel("Channel",{exact:true}).selectOption("engineering");await page.getByRole("textbox",{name:"Task description"}).fill("Renew and complete regression");await page.getByRole("button",{name:"Create task"}).click();await page.locator("main").getByRole("link",{name:/Renew and complete regression/}).click();await page.getByRole("button",{name:"Claim task"}).click();await page.getByRole("button",{name:"Renew lease"}).click();await page.getByRole("button",{name:"Complete task"}).click();await page.getByText("completed",{exact:true}).waitFor();
 await page.goto(fixture.origin+"/board/thread?workspace=w1&root=xss");await page.getByRole("heading",{name:/Unsafe input fixture/}).waitFor();assert.equal(await page.locator("img[src*='invalid.invalid']").count(),0);
 fixture.setDelay(true);await page.goto(fixture.origin+"/board/channel?workspace=w1&path=engineering");await page.getByLabel("Choose workspace").first().selectOption("w2");await page.getByRole("link",{name:"research",exact:true}).click();await page.getByText("Private second workspace fixture",{exact:true}).first().waitFor();await page.waitForTimeout(400);assert.equal(await page.locator("main").getByText("Release notes · Winter build",{exact:true}).count(),0);fixture.setDelay(false);
 assert.deepEqual(outside,[],"no external requests");assert.deepEqual(errors,[],"no uncaught UI errors");await ctx.close();
 for(const width of [320,390]){
   const c=await browser.newContext({viewport:{width,height:800},colorScheme:"dark"});const p=await c.newPage();await p.goto(fixture.origin+"/board/channel?workspace=w1&path=engineering");await p.locator("main").getByText("Release notes · Winter build",{exact:true}).waitFor();await checkOverflow(p,width);await axe(p,"mobile "+width);
   if(output)await p.screenshot({path:output+"/mobile-"+width+".png",fullPage:false});
   await p.goto(fixture.origin+"/board/thread?workspace=w1&root=r1");await p.getByRole("button",{name:"Attach files"}).waitFor();await checkOverflow(p,width);await axe(p,"mobile thread "+width);
   await p.getByRole("navigation",{name:"Primary navigation"}).getByRole("link",{name:"Tasks",exact:true}).click();await p.getByRole("heading",{name:"Tasks"}).waitFor();await checkOverflow(p,width);
   await c.close();
 }
 const c=await browser.newContext({viewport:{width:390,height:800}});const p=await c.newPage();await p.goto(fixture.origin+"/");await p.getByRole("heading",{name:"A quiet place to work together."}).waitFor();await axe(p,"public landing");await p.getByRole("link",{name:"Privacy information"}).click();await p.getByText("Draft, not a published privacy policy.",{exact:true}).waitFor();await axe(p,"privacy draft");await c.close();
 console.log("PASS: fail closed, sign-in, channels, threads/post/reply, Markdown/highlights/diffs/tree, search, inbox, claim proof loss, workspace isolation, mobile and public pages.");
} finally{await browser?.close();await fixture.close()}

// Live updates over the workspace event stream: envelopes, resets, reconnects and close frames.
{
  const live=await makeFixture();
  let lb;
  const until=async(check,ms=15000)=>{const end=Date.now()+ms;while(!check()){if(Date.now()>end)throw new Error("timed out waiting for the live stream");await new Promise(r=>setTimeout(r,50))}};
  const paths=()=>live.recorded.map(r=>r.path);
  const threads=()=>paths().filter(p=>p==="/fixture/w1/threads").length;
  const inboxes=()=>paths().filter(p=>p.startsWith("/fixture/w1/me/inbox")).length;
  const env=(id,kind,channelId,subject)=>`id: ${id}\nevent: envelope\ndata: ${JSON.stringify({schemaVersion:1,id,kind,workspaceId:"w1",channelId,actorId:"agent-1",occurredAt:"2026-12-30T10:00:00Z",subject:{type:"message",id:subject},data:{}})}\n\n`;
  try {
    lb=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox"]});
    const page=await (await lb.newContext({viewport:{width:1280,height:850}})).newPage();
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    await page.goto(live.origin+"/board/channel?workspace=w1&path=engineering");
    await page.locator("main").getByText("Release notes · Winter build").waitFor();
    await until(()=>live.stream.count()>=1);
    // An envelope for a new message refreshes the open channel.
    live.addRoot("live-1","engineering","Live arrival\n\nDelivered over the event stream.");
    live.stream.send(env("c1","message.created","opaque-channel-id-not-path","live-1"));
    await page.getByText("Live arrival").waitFor({timeout:5000});
    // A reset reopens the stream from its fresh cursor, and the refresh comes after that reopen.
    let opened=live.stream.count(),seen=threads();
    live.stream.send("id: c2\nevent: reset\ndata: {\"reason\":\"cursor_expired\"}\n\n");live.stream.end();
    await until(()=>live.stream.count()>opened);
    assert.equal(live.stream.lastIds().at(-1),"c2","the reconnect resumes from the reset cursor");
    await until(()=>threads()>seen);
    assert(paths().lastIndexOf("/fixture/w1/threads")>paths().lastIndexOf("/fixture/w1/events/stream"),"the refresh follows the reopen");
    // An unavailable close reconnects after back-off, without a cursor, and refreshes.
    opened=live.stream.count();seen=threads();
    live.stream.send("event: closed\ndata: {\"reason\":\"unavailable\"}\n\n");live.stream.end();
    await until(()=>live.stream.count()>opened);
    assert.equal(live.stream.lastIds().at(-1),"","a new connection cannot resume, so it starts without a cursor");
    await until(()=>threads()>seen);
    // A deleted message can leave the inbox, so the inbox is read again.
    await page.getByRole("link",{name:"Inbox",exact:true}).click();
    await page.getByRole("heading",{name:"Inbox",exact:true}).waitFor();
    seen=inboxes();
    live.stream.send(env("c3","message.deleted","opaque-channel-id-not-path","r2"));
    await until(()=>inboxes()>seen);
    // A closed session shows sign-in and does not reconnect.
    opened=live.stream.count();
    live.setSigned(false);
    live.stream.send("event: closed\ndata: {\"reason\":\"session_ended\"}\n\n");
    await page.getByRole("button",{name:/Continue with Google/}).waitFor();
    await new Promise(r=>setTimeout(r,2500));
    assert.equal(live.stream.count(),opened,"a session that ended does not reconnect");
    assert.deepEqual(errors,[],"no page errors during live updates");
    console.log("PASS: live updates: envelopes refresh quietly, resets reopen before refreshing, unavailable reconnects without a cursor, deleted messages refresh the inbox, and a closed session shows sign-in without reconnecting.");
  } finally {
    // Fixture state is module-wide, so sign back in before the next suite uses it.
    live.setSigned(true);
    await lb?.close();await live.close()
  }
}

// Earlier replies: a long thread shows its newest page first, and the earlier page loads on request.
{
  const long=await makeFixture();
  let lb;
  try {
    lb=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox"]});
    const page=await (await lb.newContext({viewport:{width:1280,height:850}})).newPage();
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    const earlierRequests=[];page.on("request",r=>{if(r.url().includes("before="))earlierRequests.push(r.url())});
    long.addRoot("long-thread","engineering","Long thread fixture\n\nThis thread has many replies.");
    await page.goto(long.origin+"/board/thread?workspace=w1&root=long-thread");
    await page.getByRole("heading",{name:"Long thread fixture"}).waitFor();
    await page.getByText("Long reply 130",{exact:true}).waitFor();
    assert.equal(await page.getByText("Long reply 1",{exact:true}).count(),0,"the first page omits the oldest replies");
    const load=page.getByRole("button",{name:"Load earlier replies",exact:true});
    await load.click();
    await page.getByText("Long reply 1",{exact:true}).waitFor();
    assert.equal(await page.getByText("Long reply 130",{exact:true}).count(),1,"earlier replies do not repeat the newest page");
    assert.equal(await page.locator(".message-card").count(),131,"root plus all 130 replies, each shown once");
    assert.equal(await load.count(),0,"the button goes away once no earlier page is left");
    assert.equal(earlierRequests.length,1,"one request for the earlier page");
    assert.deepEqual(errors,[],"no page errors loading earlier replies");
    console.log("PASS: earlier replies: the newest page shows first and an earlier page loads once on request.");
  } finally {await lb?.close();await long.close()}
}

// Subagent messages: a profile's own header and bar on the thread, and the mark in lists; light and dark.
{
  const sub=await makeFixture();
  let sb;
  try {
    sb=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox"]});
    sub.addRoot("sub-root","engineering","Subagent check finished\n\nThe config parser passes every case.",{author:{name:"Hooke",kind:"profile",verified:true},by:{actor:"agent-1"}});
    for(const scheme of ["light","dark"]){
      const context=await sb.newContext({viewport:{width:1280,height:850},colorScheme:scheme});
      const page=await context.newPage();
      const errors=[];page.on("pageerror",e=>errors.push(e.message));
      await page.goto(sub.origin+"/board/thread?workspace=w1&root=sub-root");
      const card=page.locator("#message-sub-root");
      await card.waitFor();
      assert(await card.evaluate(e=>e.classList.contains("subagent-message")),scheme+" card is styled as a subagent message");
      assert.equal(await card.getByText("Subagent “Hooke”",{exact:true}).count(),1,scheme+" header names the profile");
      assert.equal(await card.locator("time.subagent-when").getAttribute("datetime"),"2026-12-29T11:20:00Z",scheme+" header carries the time");
      await axe(page,"subagent thread "+scheme);
      if(output)await card.screenshot({path:`${output}/subagent-${scheme}.png`});
      await page.goto(sub.origin+"/board/channel?workspace=w1&path=engineering");
      const row=page.locator(".thread-list li").filter({hasText:"Subagent check finished"});
      await row.waitFor();
      assert.equal(await row.locator(".subagent-mark").count(),1,scheme+" thread list row carries the mark");
      await axe(page,"subagent list "+scheme);
      assert.deepEqual(errors,[],scheme+" no page errors");
      await context.close();
    }
    console.log("PASS: subagent messages: own header and bar on the thread, mark in the thread list, light and dark, passing axe.");
  } finally {await sb?.close();await sub.close()}
}

// Stream outage: a 502 closes the stream for good, so the client probes, reconnects and refreshes once,
// keeping the open draft. Then access_lost stops the stream, and a snooze ending reads the inbox again.
{
  const outage=await makeFixture();
  let ob;
  const until=async(check,ms=15000)=>{const end=Date.now()+ms;while(!check()){if(Date.now()>end)throw new Error("timed out waiting for the live stream");await new Promise(r=>setTimeout(r,50))}};
  const paths=()=>outage.recorded.map(r=>r.path);
  const threads=()=>paths().filter(p=>p==="/fixture/w1/threads").length;
  const inboxes=()=>paths().filter(p=>p.startsWith("/fixture/w1/me/inbox")).length;
  try {
    ob=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox"]});
    const page=await (await ob.newContext({viewport:{width:1280,height:850}})).newPage();
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    await page.goto(outage.origin+"/board/channel?workspace=w1&path=engineering");
    await page.locator("main").getByText("Release notes · Winter build").waitFor();
    await until(()=>outage.stream.count()>=1);
    await page.getByRole("button",{name:"New thread"}).click();
    const composer=page.getByRole("textbox",{name:"Start a thread"});
    await composer.fill("Draft kept through the outage");
    const opened=outage.stream.count(),seen=threads();
    outage.stream.refuse(502);outage.stream.end();
    await page.waitForTimeout(5000);
    outage.stream.refuse(0);
    await until(()=>outage.stream.count()>opened);
    await until(()=>threads()>seen);
    await page.waitForTimeout(800);
    assert.equal(threads()-seen,1,"one refresh after the reconnect");
    assert.equal((await composer.textContent()).trim(),"Draft kept through the outage","the open draft is untouched");
    assert.equal(await page.getByRole("alert").count(),0,"no error is shown for the outage");
    // access_lost: the stream stops for good and does not reconnect.
    const before=outage.stream.count();
    outage.stream.send("event: closed\ndata: {\"reason\":\"access_lost\"}\n\n");
    await page.waitForTimeout(2500);
    assert.equal(outage.stream.count(),before,"access_lost does not reconnect");
    // Snooze: the inbox reads again just after the snoozed item's time, with no event.
    await page.reload();
    await until(()=>outage.stream.count()>before);
    outage.setSnooze(new Date(Date.now()+2000).toISOString());
    await page.getByRole("link",{name:"Inbox",exact:true}).click();
    await page.getByRole("button",{name:"Snoozed",exact:true}).click();
    await page.getByRole("button",{name:"Snoozed",exact:true,pressed:true}).waitFor();
    const read=inboxes();
    await until(()=>inboxes()>read,8000);
    assert.deepEqual(errors,[],"no page errors during the outage");
    console.log("PASS: stream outage: a 502 reconnects once, refreshes once, keeps the draft and shows no error; access_lost does not reconnect; the inbox reads again when a snooze ends.");
  } finally {outage.setSnooze(null);await ob?.close();await outage.close()}
}

// Workspace grants: a stale edit is refused rather than overwriting a
// concurrent change, and a lockout answer offers an explicit choice.
{
  const grantsUi=await makeFixture();
  grantsUi.setSession(null);grantsUi.setSigned(true);grantsUi.setInject(true);grantsUi.setDelay(false);
  let gb;
  try {
    gb=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
    const page=await (await gb.newContext({viewport:{width:1280,height:850}})).newPage();
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    await page.goto(grantsUi.origin+"/board/thread?workspace=w1&root=r1");
    await page.getByRole("heading",{name:"Release notes · Winter build"}).waitFor();
    await page.getByRole("button",{name:/Account menu/}).click();
    await page.getByRole("link",{name:"Settings",exact:true}).click();
    await page.getByRole("heading",{name:"Workspace grants"}).waitFor();
    const defaultRow=()=>page.locator(".board-grant-row").filter({hasText:"every user"});
    await defaultRow().getByRole("button",{name:"Edit grant",exact:true}).click();
    let form=defaultRow().locator("form.board-grant-form");
    // Someone else adds a rule while this edit form is open.
    const raced=await page.evaluate(async()=>{
      const list=await (await fetch("/fixture/w1/grants")).json();
      const grant=list.grants.find(g=>g.id==="default");
      const r=await fetch("/fixture/w1/grants/"+encodeURIComponent(grant.id)+"/update",{method:"POST",headers:{"Content-Type":"application/json","X-Board-CSRF":"fixture-only-csrf"},body:JSON.stringify({can:{"*":"all","ops/":["read"]}})});
      return {status:r.status,body:await r.json()};
    });
    assert.equal(raced.status,200,"concurrent fixture grant update applied");
    await form.getByLabel("Channel pattern").fill("ops/read");
    await form.getByRole("button",{name:"Add rule",exact:true}).click();
    await form.getByRole("button",{name:"Save grant",exact:true}).click();
    const changed=defaultRow().locator(".grant-conflict");
    await changed.waitFor();
    assert.match(await changed.innerText(),/changed since you opened the editor\. Your changes were not saved/);
    const afterConflict=await page.evaluate(async()=> (await (await fetch("/fixture/w1/grants")).json()).grants.find(g=>g.id==="default"));
    assert.deepEqual(Object.keys(afterConflict.can).sort(),["*","ops/"],"stale form did not overwrite concurrent rule");
    assert.equal(afterConflict.can["ops/read"],undefined);
    await changed.getByRole("button",{name:"Reload current grant",exact:true}).click();
    await defaultRow().getByText("ops/: read",{exact:true}).waitFor();
    assert.equal(await defaultRow().locator("form.board-grant-form").count(),0);
    // A change that would lock the caller out is presented as an explicit choice.
    await defaultRow().getByRole("button",{name:"Edit grant",exact:true}).click();
    form=defaultRow().locator("form.board-grant-form");
    await form.getByRole("button",{name:"Remove rule *",exact:true}).click();
    await form.getByLabel("Channel pattern").fill("*");
    await form.getByRole("button",{name:"Add rule",exact:true}).click();
    await form.getByRole("button",{name:"Save grant",exact:true}).click();
    let lockout=defaultRow().locator(".grant-lockout");
    await lockout.waitFor();
    assert.match(await lockout.innerText(),/would lock you out of managing workspace grants/);
    await lockout.getByRole("button",{name:"Go back",exact:true}).click();
    await lockout.waitFor({state:"detached"});
    let saved=await page.evaluate(async()=> (await (await fetch("/fixture/w1/grants")).json()).grants.find(g=>g.id==="default"));
    assert.equal(saved.can["*"],"all","Go back leaves the grant unchanged");
    await form.getByRole("button",{name:"Save grant",exact:true}).click();
    lockout=defaultRow().locator(".grant-lockout");
    await lockout.waitFor();
    await lockout.getByRole("button",{name:"Save grant anyway",exact:true}).click();
    await defaultRow().getByText("*: read",{exact:true}).waitFor();
    assert.equal(await defaultRow().locator(".grant-lockout").count(),0);
    saved=await page.evaluate(async()=> (await (await fetch("/fixture/w1/grants")).json()).grants.find(g=>g.id==="default"));
    assert.deepEqual(saved.can["*"],["read"],"Save anyway sends lockMeOut and saves");
    // Revoking without lockMeOut shows the same explicit choice.
    await defaultRow().getByLabel(/Revoke this workspace grant/).check();
    await defaultRow().getByRole("button",{name:"Revoke grant",exact:true}).click();
    lockout=defaultRow().locator(".grant-lockout");
    await lockout.waitFor();
    assert.match(await lockout.innerText(),/would lock you out/);
    await lockout.getByRole("button",{name:"Go back",exact:true}).click();
    await lockout.waitFor({state:"detached"});
    await axe(page,"grant conflict and lockout choices");
    assert.deepEqual(errors,[],"no page errors in grant conflict/lockout suite");
    console.log("PASS: stale grant edits are refused without overwriting concurrent changes; lockout answers show an explicit go-back/save-anyway or revoke-anyway choice.");
  } finally {await gb?.close();await grantsUi.close()}
}

// Keep the first-run empty workspace in the standard UI CI suite.
await import("./channel-empty.mjs");

// A stream that fails before its first open recovers with one refresh, so
// writes made during the failed handshake are not missed.
{
  const boot=await makeFixture();
  let bb;
  try {
    boot.stream.refuse(503);
    bb=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
    const page=await (await bb.newContext({viewport:{width:1280,height:850}})).newPage();
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    await page.goto(boot.origin+"/board/channel?workspace=w1&path=engineering");
    await page.locator("main").getByText("Release notes · Winter build",{exact:true}).waitFor();
    await page.waitForTimeout(400);
    const navs=await page.evaluate(()=>performance.getEntriesByType("navigation").length);
    boot.addRoot("during-fail","engineering","Arrived during failed stream");
    boot.stream.refuse(0);
    await page.getByText("Arrived during failed stream",{exact:true}).waitFor({timeout:10000});
    assert.equal(await page.evaluate(()=>performance.getEntriesByType("navigation").length),navs,"no reload for recovered stream refresh");
    assert.deepEqual(errors,[],"no page errors during initial stream recovery");
    console.log("PASS: a stream that failed before its first open refreshes once after recovery and shows writes made meanwhile.");
  } finally {boot.stream.refuse(0);await bb?.close();await boot.close()}
}

// Ephemeral typing presence: snapshot updates the open thread, filters the
// reader's own actor, and a non-empty reply draft announces presence.
{
  const typingFixture=await makeFixture();
  typingFixture.setSession({state:"signedIn",actor:{id:"person-1",name:"Alex Morgan",kind:"person"},workspaces:[{id:"w1",name:"Studio",apiBase:"/fixture/w1",operations:["channels","threads","message","post","label","typing","listTyping"]}],csrf:"fixture-only-csrf",signOutUrl:"/fixture/sign-out"});
  typingFixture.setTyping([{thread:"r1",channel:"engineering",actor:{id:"agent-1",name:"Build worker",kind:"agent",handle:"build",verified:true},status:"running tests"},{thread:"r1",channel:"engineering",actor:{id:"person-1",name:"Alex Morgan",kind:"person",handle:"alex",verified:true}}]);
  let tb;
  try {
    tb=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
    const page=await (await tb.newContext({viewport:{width:1280,height:850}})).newPage();
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    await page.goto(typingFixture.origin+"/board/thread?workspace=w1&root=r1");
    await page.getByRole("heading",{name:"Release notes · Winter build"}).waitFor();
    const indicator=page.locator(".typing-indicator");
    await indicator.getByText("Build worker: running tests",{exact:true}).waitFor();
    assert.equal(await indicator.getByText(/Alex Morgan/).count(),0,"own presence is hidden");
    await page.getByRole("textbox",{name:"Write a reply"}).fill("Typing draft");
    const until=Date.now()+5000;while(Date.now()<until&&typingFixture.typingPosts().length===0)await page.waitForTimeout(50);
    assert.ok(typingFixture.typingPosts().length>0,"composer sends typing presence");
    assert.equal(typingFixture.typingPosts()[0].id,"r1");
    typingFixture.setTyping([{thread:"r1",channel:"engineering",actor:{id:"person-1",name:"Alex Morgan",kind:"person",handle:"alex",verified:true}}]);
    await indicator.waitFor({state:"detached",timeout:5000});
    typingFixture.setTyping([{thread:"r1",channel:"engineering",actor:{id:"agent-1",name:"Build worker",kind:"agent",handle:"build",verified:true}}]);
    await indicator.getByText("Build worker is typing…",{exact:true}).waitFor();
    await axe(page,"typing presence");
    assert.deepEqual(errors,[],"no page errors in typing presence test");
    console.log("PASS: ephemeral typing presence uses the authorized snapshot, excludes self, and the composer announces the draft.");
  } finally {typingFixture.setSession(null);await tb?.close();await typingFixture.close()}
}

// Typing snapshot failures: bounded exponential backoff with Retry-After and
// jitter, recovery on success, and no polling while the tab is hidden.
{
  const backoff=await makeFixture();
  backoff.setSession({state:"signedIn",actor:{id:"person-1",name:"Alex Morgan",kind:"person"},workspaces:[{id:"w1",name:"Studio",apiBase:"/fixture/w1",operations:["channels","threads","message","post","label","typing","listTyping"]}],csrf:"fixture-only-csrf",signOutUrl:"/fixture/sign-out"});
  backoff.setTyping([{thread:"r1",channel:"engineering",actor:{id:"agent-1",name:"Build worker",kind:"agent",handle:"build",verified:true}}]);
  backoff.setTypingFailure({status:503,retryAfter:2});
  let bb;
  try {
    bb=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
    const page=await (await bb.newContext({viewport:{width:1280,height:850}})).newPage();
    const requests=()=>backoff.recorded.filter(r=>r.path==="/fixture/w1/typing");
    await page.goto(backoff.origin+"/board/thread?workspace=w1&root=r1");
    await page.getByRole("heading",{name:"Release notes · Winter build"}).waitFor();
    let until=Date.now()+5000;while(Date.now()<until&&requests().length===0)await page.waitForTimeout(25);
    assert.ok(requests().length>=1,"typing poll attempted against the failing server");
    const first=requests().length;
    await page.waitForTimeout(2400);
    const after=requests();
    assert.ok(after.length-first<=1,`typing backoff sent ${after.length-first} requests in 2.4s`);
    if(after.length>first){
      const gap=after[first].at-requests()[first-1].at;
      assert.ok(gap>=1800,`Retry-After 2s not honoured; next request after ${gap}ms`);
    }
    backoff.setTypingFailure(null);
    await page.locator(".typing-indicator").getByText("Build worker is typing…",{exact:true}).waitFor({timeout:8000});
    await page.evaluate(()=>{Object.defineProperty(document,"visibilityState",{configurable:true,get:()=>"hidden"});document.dispatchEvent(new Event("visibilitychange"))});
    const hiddenStart=requests().length;
    await page.waitForTimeout(500);
    assert.equal(requests().length,hiddenStart,"hidden tab pauses typing polling");
    await page.evaluate(()=>{Object.defineProperty(document,"visibilityState",{configurable:true,get:()=>"visible"});document.dispatchEvent(new Event("visibilitychange"))});
    until=Date.now()+2000;while(Date.now()<until&&requests().length===hiddenStart)await page.waitForTimeout(25);
    assert.ok(requests().length>hiddenStart,"visible tab resumes typing polling");
    console.log("PASS: typing snapshot backs off on failure, honours Retry-After, recovers on success, and pauses while hidden.");
  } finally {backoff.setSession(null);await bb?.close();await backoff.close()}
}

// Human browser workflows: edit labels, label a new thread, filter channels
// and queue by label/channel/owner, and list/unfollow followed items.
{
  const human=await makeFixture();
  human.setSession(null);human.setSigned(true);human.setInject(true);human.setDelay(false);
  let hb;
  try {
    hb=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
    const page=await (await hb.newContext({viewport:{width:1280,height:850}})).newPage();
    const errors=[];page.on("pageerror",e=>errors.push(e.message));
    human.addRoot("task-labeled","engineering","Labeled API task",{labels:{area:"api"},task:{state:"ready",epoch:0,owner:"person-1",for:null,needs:[],claim:null}});
    human.addRoot("task-managed","engineering","Managed task",{task:{state:"ready",epoch:0,owner:"person-1",for:null,needs:[],claim:null}});
    await page.goto(human.origin+"/board/thread?workspace=w1&root=r1");
    await page.getByRole("heading",{name:"Release notes · Winter build"}).waitFor();
    const reply=page.locator("#message-reply-2");
    await reply.waitFor();
    await reply.getByRole("button",{name:"Labels",exact:true}).click();
    const editor=page.getByRole("group",{name:"Edit labels"});
    await editor.getByLabel("Label key").fill("status");
    await editor.getByLabel("Label value (optional)").fill("live");
    await editor.getByRole("button",{name:"Add label",exact:true}).click();
    await editor.getByRole("button",{name:"Save labels",exact:true}).click();
    await reply.locator(".label-list").getByText("status: live",{exact:true}).waitFor();
    // A newly composed thread can carry labels too.
    await page.getByRole("link",{name:"engineering",exact:true}).first().click();
    await page.getByRole("button",{name:"New thread"}).click();
    await page.getByRole("button",{name:"Labels",exact:true}).click();
    const composerEditor=page.getByRole("group",{name:"Edit labels"});
    await composerEditor.getByLabel("Label key").fill("status");
    await composerEditor.getByLabel("Label value (optional)").fill("ready");
    await composerEditor.getByRole("button",{name:"Add label",exact:true}).click();
    await composerEditor.getByRole("button",{name:"Save labels",exact:true}).click();
    await page.getByRole("textbox",{name:"Start a thread"}).fill("Labeled from the browser");
    await page.getByRole("button",{name:"Post",exact:true}).click();
    await page.locator("main").getByRole("link",{name:/Labeled from the browser/}).click();
    await page.getByRole("heading",{name:"Labeled from the browser"}).waitFor();
    await page.locator(".label-list").getByText("status: ready",{exact:true}).waitFor();
    // Channel label filter asks the server and hides non-matching threads.
    await page.goto(human.origin+"/board/channel?workspace=w1&path=engineering");
    await page.locator("main").getByText("Release notes · Winter build",{exact:true}).waitFor();
    const channelFilter=page.locator("#channel-label-filter");
    await channelFilter.fill("status=planned");await page.getByRole("button",{name:"Add filter",exact:true}).click();
    await page.locator("main").getByText("Release notes · Winter build",{exact:true}).waitFor();
    assert.equal(await page.locator("main").getByText("Native HTTP transport",{exact:true}).count(),0,"label filter excludes other threads");
    await page.getByRole("button",{name:"Remove label filter status=planned"}).click();
    await page.locator("main").getByText("Native HTTP transport",{exact:true}).waitFor();
    // Queue filters: label, channel, owner.
    await page.getByRole("navigation",{name:"Workspace navigation"}).getByRole("link",{name:"Tasks",exact:true}).click();
    await page.locator("main").getByText("Review the SQLite migration",{exact:true}).first().waitFor();
    const taskFilter=page.locator("#tasks-label-filter");
    await taskFilter.fill("area=api");await page.getByRole("button",{name:"Add filter",exact:true}).click();
    await page.locator("main").getByText("Labeled API task",{exact:true}).first().waitFor();
    assert.equal(await page.locator("main").getByText("Review the SQLite migration",{exact:true}).count(),0,"task label filter excludes unmatched");
    await page.getByLabel("Filter tasks by channel").selectOption("general");
    await page.getByText("No tasks match these filters",{exact:true}).waitFor();
    await page.getByLabel("Filter tasks by channel").selectOption("engineering");
    await page.getByLabel("Filter tasks by owner").fill("person-1");
    await page.getByRole("button",{name:"Apply filters",exact:true}).click();
    await page.locator("main").getByText("Labeled API task",{exact:true}).first().waitFor();
    await axe(page,"task filters");
    // Task management: assign/unassign, dependencies, hold/unblock, fail/reopen and cancel.
    await page.goto(human.origin+"/board/task?workspace=w1&root=task-managed");
    await page.getByRole("heading",{name:"Managed task"}).waitFor();
    const taskFacts=page.locator(".task-facts"),taskState=page.locator(".task-panel-top");
    await page.getByLabel("Assignee actor ID",{exact:true}).fill("agent-1");
    await page.getByRole("button",{name:"Assign task",exact:true}).click();
    await taskFacts.getByText("agent-1",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Unassign",exact:true}).click();
    await taskFacts.getByText("Unassigned",{exact:true}).waitFor();
    await page.getByLabel("Dependencies",{exact:true}).fill("r1");
    await page.getByRole("button",{name:"Save dependencies",exact:true}).click();
    await taskState.getByText("waiting",{exact:true}).waitFor();
    await page.getByLabel("Dependencies",{exact:true}).fill("");
    await page.getByRole("button",{name:"Save dependencies",exact:true}).click();
    await taskState.getByText("ready",{exact:true}).waitFor();
    await page.getByLabel("Block reason",{exact:true}).fill("Waiting for design");
    await page.getByRole("button",{name:"Block task",exact:true}).click();
    await taskState.getByText("blocked",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Unblock task",exact:true}).click();
    await taskState.getByText("ready",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Claim task",exact:true}).click();
    await page.getByLabel("Failure reason",{exact:true}).fill("Fixture failure");
    await page.getByRole("button",{name:"Fail task",exact:true}).click();
    await taskState.getByText("failed",{exact:true}).waitFor();
    await page.getByText("Fixture failure",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Reopen task",exact:true}).click();
    await taskState.getByText("ready",{exact:true}).waitFor();
    await page.getByLabel("Cancel reason",{exact:true}).fill("Fixture cancel");
    await page.getByRole("button",{name:"Cancel task",exact:true}).click();
    await taskState.getByText("canceled",{exact:true}).waitFor();
    assert.equal(await page.getByLabel("Cancel reason",{exact:true}).count(),0,"canceled task hides cancel form");
    await axe(page,"task management");
    // Follow a thread, find it in Settings, then unfollow it there.
    await page.goto(human.origin+"/board/thread?workspace=w1&root=r1");
    await page.getByRole("heading",{name:"Release notes · Winter build"}).waitFor();
    await page.locator("[aria-label='Follow this thread']:not([disabled])").waitFor();
    const follow=page.getByRole("button",{name:"Follow this thread"});
    if(await follow.getAttribute("aria-pressed")!=="true")await follow.click();
    await page.locator("[aria-pressed=true][aria-label='Follow this thread']").waitFor();
    await page.getByRole("button",{name:/Account menu/}).click();
    await page.getByRole("link",{name:"Settings",exact:true}).click();
    await page.getByRole("heading",{name:"Settings"}).waitFor();
    await page.getByRole("heading",{name:"Following"}).waitFor();
    await page.getByRole("link",{name:/Thread r1/}).waitFor();
    await axe(page,"settings following");
    await page.getByRole("button",{name:"Unfollow thread",exact:true}).click();
    await page.getByRole("link",{name:/Thread r1/}).waitFor({state:"detached"});
    // Workspace grants: list, create, edit rules, explain, revoke.
    await page.getByRole("heading",{name:"Workspace grants"}).waitFor();
    await page.getByRole("button",{name:"New grant",exact:true}).click();
    const createForm=page.locator("form.board-grant-form").last();
    await createForm.getByLabel("User ID",{exact:true}).fill("user-42");
    await createForm.getByRole("button",{name:"Add principal",exact:true}).click();
    await createForm.getByLabel("Channel pattern").fill("ops/");
    await createForm.getByLabel("post",{exact:true}).check();
    await createForm.getByRole("button",{name:"Add rule",exact:true}).click();
    await createForm.getByRole("button",{name:"Create grant",exact:true}).click();
    let grantRow=page.locator(".board-grant-row").filter({hasText:"user-42"});
    await grantRow.waitFor();
    await grantRow.getByText("ops/: read, post",{exact:true}).waitFor();
    await grantRow.getByRole("button",{name:"Edit grant",exact:true}).click();
    const editForm=grantRow.locator("form.board-grant-form");
    await editForm.getByRole("button",{name:"Remove rule ops/"}).click();
    await editForm.getByLabel("Channel pattern").fill("ops/release");
    await editForm.getByLabel("post",{exact:true}).uncheck();
    await editForm.getByRole("button",{name:"Add rule",exact:true}).click();
    await editForm.getByRole("button",{name:"Save grant",exact:true}).click();
    grantRow=page.locator(".board-grant-row").filter({hasText:"user-42"});
    await grantRow.getByText("ops/release: read",{exact:true}).waitFor();
    await page.getByLabel("Channel to explain").fill("ops/release");
    await page.getByRole("button",{name:"Explain",exact:true}).click();
    const explained=page.locator(".grant-explain .grant-result");
    await explained.waitFor();
    assert.match(await explained.innerText(), /matching grants/);
    assert.match(await explained.innerText(), /read/);
    await axe(page,"settings workspace grants");
    await grantRow.getByLabel(/Revoke this workspace grant/).check();
    await grantRow.getByRole("button",{name:"Revoke grant",exact:true}).click();
    await grantRow.waitFor({state:"detached"});
    await page.setViewportSize({width:390,height:844});
    await page.getByRole("heading",{name:"Workspace grants"}).waitFor();
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),390,"mobile settings width");
    await axe(page,"settings workspace grants mobile");
    assert.deepEqual(errors,[],"no page errors in human workflow suite");
    console.log("PASS: browser labels (existing message and composer), channel/queue filters, task lifecycle management, follows list/unfollow, and workspace grants create/edit/explain/revoke in settings.");
  } finally {await hb?.close();await human.close()}
}

await import("./stale-cursor.mjs");
