/** Test-only visual matrix: actual built assets, loopback fixture, no live data. */
import {createRequire} from "node:module";
import {mkdir} from "node:fs/promises";
import {makeFixture} from "./fixture-server.mjs";
import assert from "node:assert/strict";
const require=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium}=require("@playwright/test");
const output=process.env.UI_SCREENSHOTS||"./visual-screens";
await mkdir(output,{recursive:true});
const fixture=await makeFixture();
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
try {
 for(const colorScheme of ["light","dark"])for(const width of [195,320,390,768,1024,1440]){
  const ctx=await browser.newContext({viewport:{width,height:width<500?800:900},colorScheme,reducedMotion:"reduce"});
  const page=await ctx.newPage();
  for(const [name,url,heading] of [["channel","channel?workspace=w1&path=engineering",/engineering/],["thread","thread?workspace=w1&root=r1",/Release notes/],["tasks","tasks?workspace=w1",/^Tasks$/],["task","task?workspace=w1&root=r3",/Review the SQLite migration/],["inbox","inbox?workspace=w1",/^Inbox$/]]){
    await page.goto(fixture.origin+"/board/"+url);await page.getByRole("heading",{name:heading}).first().waitFor();await page.waitForTimeout(100);
    if(name==="thread")await page.locator("diffs-container").first().waitFor({state:"attached"});
    const dimensions=await page.evaluate(()=>({width:innerWidth,document:document.documentElement.scrollWidth,main:document.querySelector("main").scrollWidth,mainClient:document.querySelector("main").clientWidth,firstRow:Math.round(document.querySelector(".thread-row")?.getBoundingClientRect().y??0),claimWidth:Math.round(document.querySelector(".claim-button")?.getBoundingClientRect().width??0)}));
    assert.equal(dimensions.document,width,`${colorScheme} ${width} ${name} overflow`);assert(dimensions.main<=dimensions.mainClient,`${colorScheme} ${width} ${name} main overflow`);
    await page.screenshot({path:`${output}/${colorScheme}-${width}-${name}.png`});
    if(name==="channel"&&width===768){const opener=page.getByRole("button",{name:"Open workspace menu"});await opener.focus();await page.keyboard.press("Enter");const menu=page.getByRole("dialog",{name:"Workspace menu"});await menu.waitFor();await page.screenshot({path:`${output}/${colorScheme}-${width}-drawer.png`});await page.keyboard.press("Escape");await menu.waitFor({state:"hidden"});assert(await opener.evaluate(el=>document.activeElement===el));}
    if(name==="thread"){await page.getByRole("textbox",{name:"Write a reply"}).scrollIntoViewIfNeeded();await page.screenshot({path:`${output}/${colorScheme}-${width}-composer.png`});}
    console.log(colorScheme,width,name,JSON.stringify(dimensions));
  }
  await ctx.close();
 }
}finally{await browser.close();await fixture.close()}
