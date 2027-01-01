/** Independent browser regression checks against disposable UI fixture, not H1/H2.
 *
 * Not run in CI. These expectations are stale, not product regressions:
 * - "Workspace operations read-only" expects workspace w2 to be read-only, but
 *   the current fixture grants w2 "post".
 * - "Private storage absent" expects no stored draft, but drafts now persist in
 *   sessionStorage under the key board.draft-actor.
 * On main cd13fe9 the 195px layout checks for the technical thread and long
 * content also failed; the window-4 animation-settle fix addresses those two,
 * leaving the two stale expectations above. Repair these before adding it to CI.
 */
import {createRequire} from "node:module";
import {makeFixture} from "../ui/fixture-server.mjs";
import {settleFiniteAnimations} from "../axe-settle.mjs";
import {mkdir} from "node:fs/promises";
const require=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium}=require("@playwright/test");
const {AxeBuilder}=require("@axe-core/playwright");
const fixture=await makeFixture();
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
const out=process.env.QA_SCREENSHOTS;
if(out)await mkdir(out,{recursive:true});
let failed=0;
const check=(label,ok,details)=>{console.log(ok?"PASS":"FAIL",label,JSON.stringify(details??""));if(!ok)failed++};
const go=(page,path)=>page.goto(fixture.origin+path,{waitUntil:"domcontentloaded"});
const base="/board/channel?workspace=w1&path=engineering";
async function shot(p,n){if(out)await p.screenshot({path:out+"/"+n+".png"})}
async function axe(p,label){await settleFiniteAnimations(p,label);let result=await new AxeBuilder({page:p}).analyze();check(label,result.violations.length===0,result.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>n.target)})))}
try {
 const c=await browser.newContext({viewport:{width:1280,height:850},reducedMotion:"reduce"});
 const p=await c.newPage(); const errors=[];const outside=[];
 p.on("pageerror",e=>errors.push(e.message));p.on("request",r=>{if(!r.url().startsWith(fixture.origin)&&!r.url().startsWith("data:"))outside.push(r.url())});
 await go(p,base);await p.locator("main").getByText("Release notes · Winter build",{exact:true}).waitFor();
 await p.getByRole("button",{name:/Account menu/}).first().click();await p.getByLabel("Appearance").first().selectOption("dark");await p.waitForTimeout(100);check("Theme toggle sets dark",await p.evaluate(()=>document.documentElement.classList.contains("dark")));await p.getByLabel("Appearance").first().selectOption("light");await p.keyboard.press("Escape");await p.waitForTimeout(100);check("Theme toggle sets light",await p.evaluate(()=>!document.documentElement.classList.contains("dark")));
 await p.getByRole("navigation",{name:"Workspace navigation"}).getByRole("link",{name:"general",exact:true}).focus();
 await p.keyboard.press("Enter");await p.waitForTimeout(100);
 check("Route keyboard navigation focus main",await p.evaluate(()=>document.activeElement?.id==="main-content"),await p.evaluate(()=>document.activeElement?.outerHTML.slice(0,200)));
 await p.getByRole("navigation",{name:"Workspace navigation"}).getByRole("link",{name:"engineering",exact:true}).click();await p.locator("main").getByText("Release notes · Winter build",{exact:true}).waitFor();
 await p.getByRole("button",{name:"New thread"}).focus();await p.keyboard.press("Enter");
 const composer=p.getByRole("textbox",{name:"Start a thread"});
 await composer.waitFor();
 check("Opening composer focuses textarea",await composer.evaluate(e=>document.activeElement===e),await p.evaluate(()=>document.activeElement?.outerHTML.slice(0,100)));
 await composer.fill("Independent fixture draft");
 let posts=0;
 await p.route("**/fixture/w1/messages",async route=>{if(route.request().method()==="POST"){posts++;await route.abort("connectionreset")}else await route.continue()});
 await composer.press("ControlOrMeta+Enter");await p.locator("main").getByText(/Couldn’t reach Plasma/).waitFor();
 check("Lost answer is retried by itself with the same key, then stops",posts===3,{posts});
 check("Draft stays editable after a lost answer",await composer.getAttribute("aria-readonly")!=="true");
 await p.unroute("**/fixture/w1/messages");
 await p.getByRole("button",{name:"Post",exact:true}).click();
 await p.locator("main").getByText("Independent fixture draft",{exact:true}).waitFor();
 await go(p,"/board/task?workspace=w1&root=r3");await p.getByRole("button",{name:"Claim task"}).click();
 await p.getByRole("button",{name:"Complete task"}).waitFor();
 await p.getByRole("button",{name:"Renew lease"}).click();await p.waitForTimeout(300);
 check("Successful renewal retains task completion/release controls",await p.getByRole("button",{name:"Complete task"}).count()===1,await p.locator(".task-panel").innerText());
 check("Task proof not in rendered DOM",!(await p.locator("body").innerText()).includes("fixture-secret-claim-proof"));
 await go(p,base);await p.locator("main").getByText("Release notes · Winter build",{exact:true}).waitFor();
 await p.getByRole("button",{name:"New thread"}).click();await composer.fill("Private draft A");
 await p.getByLabel("Choose workspace").first().selectOption("w2");await p.getByRole("link",{name:"research",exact:true}).click();await p.locator("main").getByText("Private second workspace fixture",{exact:true}).waitFor();
 check("Workspace switch clears draft and old title",!(await p.locator("body").innerText()).includes("Release notes")&&!(await p.locator("body").innerText()).includes("Private draft A"));
 check("Workspace operations read-only",await p.getByRole("button",{name:"New thread"}).count()===0);
 check("Private storage absent",await p.evaluate(()=>JSON.stringify(Object.keys(localStorage))==='["board-theme"]'&&sessionStorage.length===0));
 await go(p,base);await p.locator("main").getByText("Release notes · Winter build",{exact:true}).waitFor();
 await p.route("**/fixture/w1/threads?**",r=>r.abort("internetdisconnected"));
 await p.getByRole("button",{name:"Refresh",exact:true}).click();await p.getByRole("alert").waitFor();
 check("Offline hides stale threads and displays Retry",await p.getByRole("button",{name:"Retry",exact:true}).count()===1&&await p.locator("main").getByText("Release notes · Winter build",{exact:true}).count()===0);
 await p.unroute("**/fixture/w1/threads?**");await p.getByRole("button",{name:"Retry"}).click();await p.locator("main").getByText("Release notes · Winter build",{exact:true}).waitFor();
 await p.getByRole("link",{name:"ops",exact:true}).click();await p.locator("main").getByText("No threads yet",{exact:true}).waitFor();
 check("Empty state on authorized empty channel",true);
 fixture.setSigned(false);await p.getByRole("button",{name:"Refresh",exact:true}).click();await p.getByRole("heading",{name:"Welcome to Plasma."}).waitFor();
 check("401 resets entire authenticated view",await p.getByRole("navigation",{name:"Workspace navigation"}).count()===0);
 await axe(p,"signed-out axe");await shot(p,"signed-out");
 await p.getByLabel("Sign-in method").selectOption("invite");check("Invitation required",await p.getByRole("button",{name:"Continue with Google"}).isDisabled());
 await p.getByLabel("Workspace ID").fill("w1");await p.getByLabel("Invitation token").fill("reject-url");await p.getByRole("button",{name:"Continue with Google"}).click();
 await p.getByRole("alert").waitFor();check("Malicious OAuth URL rejected",p.url().startsWith(fixture.origin));
 fixture.setSigned(true);await c.close();
 for(const width of [195,320,390,768,1280]){
  const cx=await browser.newContext({viewport:{width,height:800},colorScheme:"dark",reducedMotion:"reduce"});
  const page=await cx.newPage();await go(page,base);await page.locator("main").getByText("Release notes · Winter build",{exact:true}).waitFor();
  const widths=async()=>page.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth,main:document.querySelector("main")?.scrollWidth,mainClient:document.querySelector("main")?.clientWidth}));
  let w=await widths();check("Channel viewport "+width,w.viewport===w.document&&w.main<=w.mainClient,w);
  await shot(page,"channel-"+width);
  if(width!==195)await axe(page,"channel dark axe "+width);
  await go(page,"/board/thread?workspace=w1&root=r1");await page.getByRole("heading",{name:"Release notes · Winter build"}).waitFor();
  await page.locator("main").getByText("Pierre diffs",{exact:true}).waitFor();await page.waitForTimeout(150);
  w=await widths();check("Technical thread viewport "+width,w.viewport===w.document&&w.main<=w.mainClient,w);await shot(page,"thread-"+width);
  if(width===390||width===1280)await axe(page,"technical thread dark axe "+width);
  if(width===390||width===195){
    await page.route("**/fixture/w1/messages/r1?**",async route=>{
      const original=await route.fetch();const body=await original.json();
      body.message.text="Long fixture: "+"W".repeat(220)+"\n\n"+("UnbrokenWord".repeat(70)+"\n").repeat(11);
      body.message.attachments[0].name="Long-file-name-"+("x".repeat(120))+".txt";
      body.message.author.name="Actor"+"x".repeat(120);
      await route.fulfill({response:original,json:body});
    });
    await page.reload();await page.getByRole("heading",{name:/Long fixture/}).waitFor();
    w=await widths();check("Long unbroken content viewport "+width,w.viewport===w.document&&w.main<=w.mainClient,w);
    await shot(page,"long-"+width);
  }
  await cx.close();
 }
 check("No uncaught exceptions",errors.length===0,errors);check("No external requests",outside.length===0,outside)
} catch(e){console.error(e);failed++}finally{await browser.close();await fixture.close()}
process.exitCode=failed?1:0;
