/** Synthetic fixture browser stress, not real Q6 backend acceptance. */
import {createRequire} from "node:module";
import {makeFixture} from "../ui/fixture-server.mjs";
const require=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium}=require("@playwright/test");
const fixture=await makeFixture();
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
let failed=0;
const check=(label,ok,details)=>{console.log(ok?"PASS":"FAIL",label,JSON.stringify(details??""));if(!ok)failed++};
const go=(page,path)=>page.goto(fixture.origin+path,{waitUntil:"domcontentloaded"});
try {
 const c=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:2});
 const p=await c.newPage();await go(p,"/board/channel?workspace=w1&path=engineering");await p.getByText("Release notes · Winter build",{exact:true}).waitFor();
 await p.getByRole("button",{name:"New thread"}).click();
 const input=p.getByRole("textbox",{name:"Start a thread"});
 await input.fill("Uncertain write fixture");
 let writes=[],reads=0;
 await p.route("**/fixture/w1/messages",async r=>{if(r.request().method()==="POST"){writes.push(r.request().postDataJSON());await r.abort("connectionreset")}else await r.continue()});
 await p.getByRole("button",{name:"Post",exact:true}).click();
 await p.getByText(/Couldn’t reach Plasma/).waitFor();
 check("Draft stays editable after a lost answer",await input.getAttribute("aria-readonly")!=="true");
 check("Lost answer is retried by itself with the identical body, then stops",writes.length===3&&writes.every(w=>JSON.stringify(w)===JSON.stringify(writes[0])),{writes:writes.length});
 await p.unroute("**/fixture/w1/messages");
 await go(p,"/board/task?workspace=w1&root=r3");await p.getByRole("button",{name:"Claim task"}).waitFor();
 let claims=0;
 await p.route("**/fixture/w1/tasks/r3/claim",async r=>{claims++;await r.abort("connectionreset")});
 await p.getByRole("button",{name:"Claim task"}).click();await p.getByText(/result is uncertain/i).waitFor();
 check("Unknown claim prevents immediate second claim",await p.getByRole("button",{name:"Claim task"}).isDisabled());
 if(await p.getByRole("button",{name:"Claim task"}).isEnabled()){await p.getByRole("button",{name:"Claim task"}).click();await p.waitForTimeout(100)}
 check("Unknown claim no second mutation",claims===1,{claims});
 await p.unroute("**/fixture/w1/tasks/r3/claim");
 await p.getByRole("button",{name:"Refresh task"}).click();await p.getByRole("button",{name:"Claim task"}).click();
 await p.getByRole("button",{name:"Complete task"}).waitFor();
 await p.getByRole("button",{name:"Renew lease"}).click();
 await p.getByRole("button",{name:"Complete task"}).waitFor();
 await p.getByRole("button",{name:"Release claim"}).click();
 await p.getByRole("button",{name:"Claim task"}).click();
 await p.getByRole("button",{name:"Renew lease"}).click();
 await p.getByRole("button",{name:"Complete task"}).click();await p.getByText("completed",{exact:true}).waitFor();
 check("Claim-renew-release; claim-renew-complete on touch",true);
 await go(p,"/board/thread?workspace=w1&root=r1");await p.getByRole("heading",{name:"Release notes · Winter build"}).waitFor();
 await p.getByRole("textbox",{name:"Write a reply"}).fill("Private reply fixture");
 await p.route("**/fixture/w1/messages",async r=>{await r.abort("connectionreset")});
 await p.getByRole("button",{name:"Reply",exact:true}).click();await p.getByText(/Couldn’t reach Plasma/).waitFor();
 check("Reply draft stays editable after a lost answer",await p.getByRole("textbox",{name:"Write a reply"}).getAttribute("aria-readonly")!=="true");
 await c.close();
 const d=await browser.newContext({viewport:{width:768,height:900}});
 const tablet=await d.newPage();await go(tablet,"/board/channel?workspace=w1&path=engineering");await tablet.getByText("Release notes · Winter build",{exact:true}).waitFor();
 const drawer=tablet.getByRole("button",{name:/Open workspace menu/i});
 if(await drawer.count()){
  await drawer.focus();await tablet.keyboard.press("Enter");
  await tablet.getByRole("dialog").waitFor();await tablet.keyboard.press("Escape");
  check("Tablet drawer Escape returns focus",await drawer.evaluate(e=>document.activeElement===e));
 }
 await d.close();
}catch(e){console.error(e);failed++}finally{await browser.close();await fixture.close()}
process.exitCode=failed?1:0;
