import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {makeFixture} from "./fixture-server.mjs";
const require=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium}=require("@playwright/test");
const fixture=await makeFixture();
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox"]});
try{
 fixture.setStaleChannelCursor(true);
 const page=await browser.newPage({viewport:{width:1280,height:850}});
 const errors=[];page.on("pageerror",e=>errors.push(e.message));
 await page.goto(fixture.origin+"/board/channel?workspace=w1&path=engineering");
 await page.getByRole("heading",{name:/engineering/}).waitFor();
 const load=page.getByRole("button",{name:"Load more channels"});
 await load.waitFor();
 await load.click();
 const initial=()=>fixture.recorded.filter(r=>r.path==="/fixture/w1/channels"&&r.method==="GET"&&!r.query.includes("after=")).length;
 for(let i=0;i<100&&initial()<2;i++)await page.waitForTimeout(50);
 assert.ok(fixture.recorded.some(r=>r.path==="/fixture/w1/channels"&&r.query.includes("after=stale-cursor")),"stale cursor was attempted");
 assert.ok(initial()>=2,"invalid cursor re-read the first channel page");
 await load.waitFor({state:"detached"});
 assert.ok(await page.locator(".channel-item").count()>=4);
 assert.deepEqual(errors,[]);
 console.log("PASS: stale channel cursor is refused, then re-read from the first page without wedging");
}finally{await browser.close();await fixture.close()}
