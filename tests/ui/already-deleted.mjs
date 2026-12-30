/** A delete sent for a message someone else already deleted: the stale-revision answer is read back and the message shows deleted. */
import assert from "node:assert/strict";import {createRequire} from "node:module";import {makeFixture} from "./fixture-server.mjs";
const require=createRequire(new URL("../../web/package.json",import.meta.url));const {chromium}=require("@playwright/test");
const fixture=await makeFixture(),browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
try{
 const p=await browser.newPage({viewport:{width:1280,height:850}});
 await p.goto(fixture.origin+"/board/thread?workspace=w1&root=r1");await p.getByRole("heading",{name:"Release notes · Winter build"}).waitFor();
 const article=p.locator("#message-reply-2");await article.hover();await article.getByRole("button",{name:"Delete",exact:true}).click();
 // Someone else deletes it first, so this delete carries a revision that is no longer current.
 fixture.changeMessage("reply-2",{deleted:true,text:""});
 await article.getByRole("button",{name:"Delete message"}).click();
 await article.getByText("Message deleted",{exact:true}).waitFor();
 assert.equal(await article.getByRole("button",{name:"Delete message"}).count(),0);
 console.log("PASS: a delete of a message already deleted by someone else closes with the message shown deleted");
}finally{await browser.close();await fixture.close()}
