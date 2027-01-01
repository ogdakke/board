/** Empty workspace UI regression: real built React app, disposable HTTP test double.
 * Actual native bootstrap/channel creation is separately covered by live-web.mjs. */
import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {mkdir} from "node:fs/promises";
import {makeFixture} from "./fixture-server.mjs";
import {settleFiniteAnimations} from "../axe-settle.mjs";
const require=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium,expect}=require("@playwright/test"),{AxeBuilder}=require("@axe-core/playwright");
const output=process.env.UI_SCREENSHOTS;
if(output)await mkdir(output,{recursive:true});
const fixture=await makeFixture();
function session(canCreate=true){return {state:"signedIn",actor:{id:"fixture-1",name:"Test user",kind:"person"},workspaces:[{id:"w1",name:"Studio",apiBase:"/fixture/w1",operations:["channels","threads",...(canCreate?["createChannel"]:[])]}],csrf:"fixture-only-csrf",signOutUrl:"/fixture/sign-out"}}
let browser;
async function axe(page,label){await settleFiniteAnimations(page,label);const a=await new AxeBuilder({page}).analyze();assert.deepEqual(a.violations.map(v=>({id:v.id,targets:v.nodes.map(n=>({target:n.target,summary:n.failureSummary}))})),[],label)}
try{
 browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox"]});
 for(const width of [2048,390,320]){
  const context=await browser.newContext({viewport:{width,height:width===2048?1250:800},colorScheme:"dark"});
  const page=await context.newPage(),errors=[];page.on("pageerror",e=>errors.push(e.message));
  let channels=[],writes=0,failNext=false,losingReply="";
  fixture.setSession(session());
  await page.route("**/fixture/w1/channels*",async route=>{
   if(route.request().method()==="POST"){
    const {path}=route.request().postDataJSON();writes++;assert(!channels.includes(path));
    // "before": the server never stored the channel. "after": it stored it, then the answer was lost.
    const lost=losingReply;losingReply=false;
    if(lost!=="before")channels.push(path);
    if(lost)return route.abort("connectionreset");
    return route.fulfill({json:{channel:{path}}});
   }
   if(failNext){failNext=false;return route.fulfill({status:503,json:{error:{code:"unavailable"}}})}
   return route.fulfill({json:{channels:channels.map(path=>({path})),next:null}});
  });
  await page.goto(fixture.origin+"/board/channel?workspace=w1");
  const empty=page.locator(".channel-empty-state"),cta=empty.getByRole("button",{name:"Create channel",exact:true});
  await empty.getByRole("heading",{name:"No channels yet"}).waitFor();
  const bounds=await cta.boundingBox(),area=await empty.boundingBox();
  assert(bounds.width<180&&bounds.height>=(width===2048?30:44),`compact CTA ${width} ${JSON.stringify(bounds)}`);
  assert(Math.abs(bounds.x+bounds.width/2-(area.x+area.width/2))<3,"CTA centered");
  const group=await empty.locator(".empty").boundingBox(),main=await page.locator(".main-content").boundingBox();assert(Math.abs(group.y+group.height/2-(area.y+area.height/2))<4,"empty group centered vertically");assert(Math.abs(group.y+group.height/2-(main.y+main.height/2))<50,"empty group centered in main viewport");
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
  await axe(page,`empty ${width}`);if(output)await page.screenshot({path:`${output}/empty-${width}.png`});
  if(width===2048){
   const add=page.locator(".app-frame>.sidebar").getByRole("button",{name:"Add channel"});
   await page.locator(".app-frame>.sidebar").getByRole("link",{name:"Channels"}).focus();await page.keyboard.press("Tab");assert(await add.evaluate(e=>document.activeElement===e));await page.locator(".channel-tooltip").waitFor({timeout:3000});assert.equal(await page.locator(".channel-tooltip").textContent(),"Add channel");
   await add.press("Enter");const dialog=page.getByRole("dialog",{name:"Create channel"});await dialog.waitFor();
   await page.keyboard.press("Escape");await dialog.waitFor({state:"hidden"});await expect(add).toBeFocused();
  }else{
   const menu=page.getByRole("button",{name:"Open workspace menu"});await menu.click();
   await page.locator(".mobile-drawer").getByRole("button",{name:"Add channel"}).click();
   const dialog=page.getByRole("dialog",{name:"Create channel"});await dialog.waitFor();
   await dialog.getByRole("button",{name:"Cancel"}).click();await dialog.waitFor({state:"hidden"});await expect(menu).toBeFocused();
  }
  await cta.click();const dialog=page.getByRole("dialog",{name:"Create channel"}),input=dialog.getByRole("textbox",{name:"Channel path"}),submit=dialog.getByRole("button",{name:"Create channel",exact:true});
  await input.waitFor();await expect(input).toBeFocused();assert(await submit.isDisabled());
  await input.fill("bad/path/..");assert(await submit.isDisabled());await input.fill("engineering");assert(await submit.isEnabled());
  await page.waitForTimeout(200);await axe(page,`dialog ${width}`);if(output)await page.screenshot({path:`${output}/dialog-${width}.png`});
  // Not stored: the typed path stays, nothing is sent again, and the person sends it again.
  if(width===2048){losingReply="before";await submit.click();await dialog.getByRole("alert").waitFor();await expect(input).toHaveValue("engineering");assert(await submit.isEnabled());assert.equal(writes,1);await submit.click()}
  else{
   // Stored but the answer was lost: the list is read back and the channel opens by itself.
   if(width===390)losingReply="after";
   await submit.click();
  }
  await dialog.waitFor({state:"hidden"});await page.getByRole("heading",{name:/engineering/}).waitFor();assert.equal(writes,width===2048?2:1);
  await page.goto(fixture.origin+"/board/channel?workspace=w1");await empty.getByRole("heading",{name:"Select a channel"}).waitFor();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
  await page.getByRole("button",{name:"Refresh channels"}).click();await empty.getByRole("heading",{name:"Select a channel"}).waitFor();
  failNext=true;await page.getByRole("button",{name:"Refresh channels"}).click();await empty.getByRole("alert").waitFor();await empty.getByRole("button",{name:"Retry"}).click();await empty.getByRole("heading",{name:"Select a channel"}).waitFor();
  channels=[];fixture.setSession(session(false));await page.reload();await empty.getByRole("heading",{name:"No channels yet"}).waitFor();assert.equal(await page.getByRole("button",{name:"Add channel"}).count(),0);assert.equal(await cta.count(),0);
  assert.deepEqual(errors,[]);await context.close();
 }
 console.log("PASS: empty channel view 2048/390/320 dark; centered compact CTA, desktop/mobile create dialog, keyboard, focus, axe, unknown outcome reconciliation, refresh and read-only.");
}finally{await browser?.close();await fixture.close()}
