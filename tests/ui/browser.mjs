/** Browser checks against the built UI and disposable test-only producer, NOT live backend. */
import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {mkdir} from "node:fs/promises";
import {makeFixture} from "./fixture-server.mjs";
const require=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium}=require("@playwright/test");
const {AxeBuilder}=require("@axe-core/playwright");
const fixture=await makeFixture();
let browser;
const output=process.env.UI_SCREENSHOTS;
if(output)await mkdir(output,{recursive:true});
async function checkOverflow(page,width){assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width,"horizontal overflow")}
async function axe(page,label){const a=await new AxeBuilder({page}).analyze();if(a.violations.length)console.log(label,JSON.stringify(a.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>({target:n.target,summary:n.failureSummary}))})),null,2));assert.deepEqual(a.violations.map(v=>v.id),[],label)}
try {
 browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox"]});
 const ctx=await browser.newContext({viewport:{width:1280,height:850}});
 const page=await ctx.newPage();const errors=[];const outside=[];page.on("pageerror",e=>errors.push(e.message));page.on("request",r=>{if(!r.url().startsWith(fixture.origin)&&!r.url().startsWith("data:")) outside.push(r.url())});
 fixture.setInject(false);
 await page.goto(fixture.origin+"/board/channel?workspace=w1&path=engineering");await page.getByRole("heading",{name:"Board is not connected yet."}).waitFor();assert(!await page.getByText("Release notes", {exact:false}).count());
 fixture.setInject(true);fixture.setSigned(false);
 await page.reload();await page.getByRole("heading",{name:"Welcome to Board."}).waitFor();await page.getByRole("button",{name:/Continue with Google/}).waitFor();await axe(page,"signed out");if(output)await page.screenshot({path:output+"/desktop-signin.png"});
 await page.getByLabel("Sign-in method").selectOption("invite");await page.getByLabel("Workspace ID").fill("w1");await page.getByLabel("Invitation token").fill("reject-url");await page.getByRole("button",{name:/Continue with Google/}).click();await page.getByRole("alert").waitFor();assert(!page.url().includes("reject-url"));
 await page.getByLabel("Sign-in method").selectOption("bootstrap");assert.equal(await page.getByLabel("Workspace ID").count(),0);assert.equal(await page.getByLabel("One-time setup token").inputValue(),"");await page.getByLabel("One-time setup token").fill("fixture-bootstrap");
 await page.route("https://accounts.google.com/**",route=>route.fulfill({status:200,contentType:"text/html",body:"<!doctype html><title>Fixture Google navigation</title>"}));await page.getByRole("button",{name:/Continue with Google/}).click();await page.waitForURL("https://accounts.google.com/o/oauth2/v2/auth?fixture=1");assert(!page.url().includes("fixture-bootstrap"));assert(outside.every(url=>url==="https://accounts.google.com/o/oauth2/v2/auth?fixture=1"));outside.splice(0);await page.unroute("https://accounts.google.com/**");
 fixture.setSigned(true);await page.goto(fixture.origin+"/board/channel?workspace=w1&path=engineering");
 await page.getByRole("heading",{name:/engineering/}).waitFor();await page.getByText("Release notes · Winter build",{exact:true}).waitFor();
 await checkOverflow(page,1280);await axe(page,"desktop channel");
 if(output)await page.screenshot({path:output+"/desktop-channel.png",fullPage:true});
 await page.getByRole("button",{name:"New thread"}).click();await page.getByRole("textbox",{name:"Start a thread"}).fill("Browser fixture post");await page.getByRole("button",{name:"Post",exact:true}).click();
 await page.getByText("Browser fixture post",{exact:true}).first().waitFor();
 await page.getByRole("link",{name:/Release notes · Winter build/}).click();await page.getByRole("heading",{name:"Release notes · Winter build"}).waitFor();
 await page.getByText("Pierre highlights",{exact:true}).waitFor();await page.getByText("Pierre diffs",{exact:true}).waitFor();
 await page.locator("span[class^=syntax-]").first().waitFor({state:"attached"});
 await page.locator("diffs-container").first().waitFor({state:"attached"});
 await page.getByRole("button",{name:"Tree view"}).click();await page.locator(".attachment-tree-widget").waitFor();
 await page.getByRole("button",{name:"List view"}).click();
 await page.getByRole("textbox",{name:"Write a reply"}).fill("Browser fixture reply");
 await page.getByRole("button",{name:"Reply",exact:true}).click();await page.getByText("Browser fixture reply",{exact:true}).waitFor();
 await checkOverflow(page,1280);if(output)await page.screenshot({path:output+"/desktop-thread.png",fullPage:true});
 // Technical components are lazy, and no content-derived URL fetched outside origin.
 await page.getByRole("navigation",{name:"Workspace navigation"}).getByRole("link",{name:"Search",exact:true}).click();await page.getByRole("textbox",{name:"Search threads"}).fill("native HTTP");await page.getByRole("button",{name:"Search",exact:true}).click();await page.getByText("Native HTTP transport",{exact:true}).waitFor();assert(!page.url().includes("native"));
 await page.getByRole("navigation",{name:"Workspace navigation"}).getByRole("link",{name:"Inbox",exact:true}).click();await page.getByRole("heading",{name:"Inbox"}).waitFor();await page.getByRole("button",{name:/Mark read:/}).click();await page.getByText("0 unread",{exact:true}).waitFor();
 await page.getByRole("navigation",{name:"Workspace navigation"}).getByRole("link",{name:"Tasks",exact:true}).click();await page.getByText("Review the SQLite migration",{exact:true}).first().waitFor();await page.getByRole("link",{name:/Review the SQLite migration/}).click();await page.getByRole("button",{name:"Claim task"}).click();await page.getByRole("button",{name:"Complete task"}).waitFor();assert(!await page.getByText("fixture-secret-claim-proof").count());await page.reload();await page.getByText("Claimed by this actor; proof unavailable in this tab.").waitFor();assert.equal(await page.getByRole("button",{name:"Complete task"}).count(),0);
 await page.goto(fixture.origin+"/board/thread?workspace=w1&root=xss");await page.getByRole("heading",{name:/Unsafe input fixture/}).waitFor();assert.equal(await page.locator("img[src*='invalid.invalid']").count(),0);
 fixture.setDelay(true);await page.goto(fixture.origin+"/board/channel?workspace=w1&path=engineering");await page.getByLabel("Choose workspace").first().selectOption("w2");await page.getByRole("link",{name:"research",exact:true}).click();await page.getByText("Private second workspace fixture",{exact:true}).first().waitFor();await page.waitForTimeout(400);assert.equal(await page.getByText("Release notes · Winter build",{exact:true}).count(),0);fixture.setDelay(false);
 assert.deepEqual(outside,[],"no external requests");assert.deepEqual(errors,[],"no uncaught UI errors");await ctx.close();
 for(const width of [320,390]){
   const c=await browser.newContext({viewport:{width,height:800},colorScheme:"dark"});const p=await c.newPage();await p.goto(fixture.origin+"/board/channel?workspace=w1&path=engineering");await p.getByText("Release notes · Winter build",{exact:true}).waitFor();await checkOverflow(p,width);await axe(p,"mobile "+width);
   if(output)await p.screenshot({path:output+"/mobile-"+width+".png",fullPage:false});
   await p.getByRole("navigation",{name:"Primary navigation"}).getByRole("link",{name:"Tasks",exact:true}).click();await p.getByRole("heading",{name:"Tasks"}).waitFor();await checkOverflow(p,width);
   await c.close();
 }
 const c=await browser.newContext({viewport:{width:390,height:800}});const p=await c.newPage();await p.goto(fixture.origin+"/");await p.getByRole("heading",{name:"A quiet place to work together."}).waitFor();await axe(p,"public landing");await p.getByRole("link",{name:"Privacy information"}).click();await p.getByText("Draft, not a published privacy policy.",{exact:true}).waitFor();await axe(p,"privacy draft");await c.close();
 console.log("PASS: fail closed, sign-in, channels, threads/post/reply, Markdown/highlights/diffs/tree, search, inbox, claim proof loss, workspace isolation, mobile and public pages.");
} finally{await browser?.close();await fixture.close()}
