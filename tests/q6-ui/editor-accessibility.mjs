import {createRequire} from "node:module";
import {makeFixture} from "../ui/fixture-server.mjs";
const req=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium}=req("@playwright/test"),{AxeBuilder}=req("@axe-core/playwright");
const fixture=await makeFixture();
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
let failed=0;
try{
 for(const width of [195,390,1280]){
  const c=await browser.newContext({viewport:{width,height:850},colorScheme:"dark",isMobile:width<600,hasTouch:width<600,reducedMotion:"reduce"});
  const p=await c.newPage();await p.goto(fixture.origin+"/board/channel?workspace=w1&path=engineering");await p.getByRole("button",{name:"New thread"}).click();
  const e=p.getByRole("textbox",{name:"Start a thread"});await e.pressSequentially("@al");await p.getByRole("option",{name:/Alex Morgan/}).waitFor();
  const ax=await new AxeBuilder({page:p}).analyze();
  console.log("AXE",width,JSON.stringify(ax.violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>({target:n.target,summary:n.failureSummary}))}))));
  let w=await p.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth,main:document.querySelector("main").scrollWidth,mainClient:document.querySelector("main").clientWidth}));
  console.log("width",width,w);if(ax.violations.length||w.viewport!==w.document||w.main>w.mainClient)failed++;
  if(process.env.QA_SCREENSHOTS)await p.screenshot({path:process.env.QA_SCREENSHOTS+"/editor-"+width+".png"});
  await e.press("Escape");await p.getByRole("listbox").waitFor({state:"hidden"});
  await p.getByRole("button",{name:"Cancel"}).click();await p.getByRole("button",{name:"New thread"}).waitFor();
  console.log("cancel focus",width,await p.getByRole("button",{name:"New thread"}).evaluate(n=>n===document.activeElement));
  await c.close();
 }
}finally{await browser.close();await fixture.close()}
process.exitCode=failed?1:0;
