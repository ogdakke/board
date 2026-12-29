/** Local synthetic production-bundle Chromium timing; not actual network/backend SLA. */
import {createRequire} from "node:module";
import {makeFixture} from "../ui/fixture-server.mjs";
import {readdir,readFile} from "node:fs/promises";
import {gzipSync} from "node:zlib";
const require=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium}=require("@playwright/test");
const fixture=await makeFixture();
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage","--enable-precise-memory-info"]});
const round=x=>Math.round(x*10)/10;
const stats=values=>({min:round(Math.min(...values)),median:round([...values].sort((a,b)=>a-b)[Math.floor(values.length/2)]),max:round(Math.max(...values))});
try {
 const rows=[];
 for(const [name,opts] of [["desktop",{viewport:{width:1280,height:850}}],["mobile",{viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:2}]]){
  for(let i=0;i<5;i++){
   const ctx=await browser.newContext(opts);const p=await ctx.newPage();
   await p.addInitScript(()=>{window.qaLong=[];try{new PerformanceObserver(list=>window.qaLong.push(...list.getEntries().map(e=>e.duration))).observe({type:"longtask",buffered:true})}catch{}});
   const start=performance.now();
   await p.goto(fixture.origin+"/board/channel?workspace=w1&path=engineering",{waitUntil:"domcontentloaded"});
   await p.getByText("Release notes · Winter build",{exact:true}).waitFor();
   const channel=performance.now()-start;
   await p.getByRole("button",{name:"New thread"}).click();await p.getByRole("textbox",{name:"Start a thread"}).waitFor();
   const composer=performance.now()-start-channel;
   await p.getByRole("button",{name:"Cancel"}).click();
   const t=performance.now();
   await p.getByRole("link",{name:/Release notes · Winter build/}).click();await p.getByRole("heading",{name:"Release notes · Winter build"}).waitFor();
   const thread=performance.now()-t;
   await p.locator("span[class^=syntax-]").first().waitFor({state:"attached"});
   await p.locator("diffs-container").first().waitFor({state:"attached"});
   const technical=performance.now()-t;
   const dom=await p.evaluate(()=>({nodes:document.querySelectorAll("*").length,heap:performance.memory?.usedJSHeapSize??null,longTasks:window.qaLong,transferSize:performance.getEntriesByType("resource").reduce((n,e)=>n+e.transferSize,0),fcp:performance.getEntriesByName("first-contentful-paint")[0]?.startTime??null,dcl:performance.getEntriesByType("navigation")[0]?.domContentLoadedEventEnd??null}));
   const cdp=await ctx.newCDPSession(p);await cdp.send("Performance.enable");
   const mm=await cdp.send("Performance.getMetrics"),metrics=Object.fromEntries(mm.metrics.map(v=>[v.name,v.value]));
   rows.push({name,trial:i+1,channel:round(channel),composer:round(composer),thread:round(thread),technical:round(technical),fcp:dom.fcp,dcl:dom.dcl,domNodes:dom.nodes,cdpNodes:metrics.Nodes,jsHeapBytes:metrics.JSHeapUsedSize??dom.heap,longTasks:dom.longTasks,resourceTransferBytes:dom.transferSize});
   await ctx.close();
  }
 }
 for(const name of ["desktop","mobile"]){
   const a=rows.filter(x=>x.name===name),aggregate={};
   for(const k of ["channel","composer","thread","technical","fcp","dcl","domNodes","cdpNodes","jsHeapBytes","resourceTransferBytes"])if(a.every(r=>typeof r[k]==="number"))aggregate[k]=stats(a.map(r=>r[k]));
   aggregate.longTaskCount=stats(a.map(r=>r.longTasks.length));aggregate.longTaskDurationsMs=a.flatMap(r=>r.longTasks);
   console.log(name,JSON.stringify(aggregate));
 }
 console.log("TRIALS",JSON.stringify(rows));
 const dir=new URL("../../web/dist/",import.meta.url),manifest=JSON.parse(await readFile(new URL(".vite/manifest.json",dir),"utf8"));
 for(const [key,entry] of Object.entries(manifest).filter(([,v])=>v.isEntry)){
  const assets=[entry.file,...(entry.css??[])];console.log("entry",key,JSON.stringify(await Promise.all(assets.map(async name=>{const bytes=await readFile(new URL(name,dir));return {name,bytes:bytes.length,gzip:gzipSync(bytes).length}}))));
 }
}finally{await browser.close();await fixture.close()}
