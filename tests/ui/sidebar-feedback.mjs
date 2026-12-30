import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {makeFixture} from "./fixture-server.mjs";
const require=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium}=require("@playwright/test");
const fixture=await makeFixture();
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox"]});
try{
 const page=await browser.newPage({viewport:{width:1280,height:850}});
 await page.goto(fixture.origin+"/board/channel?workspace=w1&path=engineering");
 await page.getByRole("heading",{name:/engineering/}).waitFor();
 const sidebar=page.locator(".app-frame>.sidebar");
 assert.equal(await sidebar.getByRole("link",{name:"Settings"}).count(),0);
 const channel=sidebar.locator(".channel-item").first();await channel.waitFor();
 assert.equal(await channel.locator("svg").evaluate(e=>e.getBoundingClientRect().width),12);
 assert(await channel.evaluate(e=>e.getBoundingClientRect().height>=30));
 await sidebar.getByRole("button",{name:/Account menu/}).click();
 await page.locator(".account-popup").getByRole("link",{name:"Settings"}).click();
 await page.getByRole("heading",{name:"Settings"}).waitFor();
 // The menu fades out, so it can outlive the heading by a moment.
 await page.locator(".account-popup").waitFor({state:"detached",timeout:2000});
 console.log("Settings inside account menu; 12px channel glyph preserves row PASS");
}finally{await browser.close();await fixture.close()}
