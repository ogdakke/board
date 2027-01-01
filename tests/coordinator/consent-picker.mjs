/** Real native consent page, synthetic signed IdP and loopback client only. */
import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {randomBytes,createHash} from "node:crypto";
import {join} from "node:path";
import {settleFiniteAnimations} from "../axe-settle.mjs";
const require=createRequire(new URL("../../web/package.json",import.meta.url));
const {chromium}=require("@playwright/test");
const {AxeBuilder}=require("@axe-core/playwright");
const origin=process.argv[2],count=Number(process.argv[3]);
assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(origin));
assert([10,50,100].includes(count));
const callback="http://127.0.0.1:38080/callback",scope="board:read message:write";
const reg=await fetch(origin+"/oauth/register",{method:"POST",headers:{"Content-Type":"application/json"},
  body:JSON.stringify({client_name:"Fixture assistant",redirect_uris:[callback],scope})});
assert.equal(reg.status,201);const client=(await reg.json()).client_id;assert(client);
function request(){
  const verifier=randomBytes(48).toString("base64url");
  const q=new URLSearchParams({response_type:"code",client_id:client,redirect_uri:callback,scope,
    state:randomBytes(32).toString("base64url"),resource:origin+"/mcp",code_challenge_method:"S256",
    code_challenge:createHash("sha256").update(verifier).digest("base64url")});
  return {q,verifier};
}
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined,args:["--no-sandbox","--disable-dev-shm-usage"]});
let context,page;
try{
  const viewport=count===50?{width:390,height:844}:{width:1280,height:840};
  context=await browser.newContext({viewport,colorScheme:count===50?"dark":"light"});
  page=await context.newPage();
  const errors=[],posts=[];let returned;
  page.on("pageerror",e=>errors.push(e.message));
  page.on("request",r=>{if(r.url()===origin+"/oauth/authorize"&&r.method()==="POST")posts.push(new URLSearchParams(r.postData()))});
  await page.route("https://accounts.google.com/**",route=>{
    const url=new URL(route.request().url()),q=url.searchParams;
    assert.equal(q.get("redirect_uri"),origin+"/auth/google/callback");assert(q.get("nonce"));
    return route.fulfill({status:302,headers:{location:origin+"/auth/google/callback?"+new URLSearchParams({state:q.get("state"),code:"owner"})}});
  });
  await page.route(callback+"?*",route=>{
    returned=new URL(route.request().url()).searchParams;
    return route.fulfill({status:200,contentType:"text/plain",body:"Synthetic callback"});
  });
  const {q,verifier}=request();
  assert.equal((await page.goto(origin+"/oauth/authorize?"+q)).status(),401);
  await page.locator("#oauth-signin").click();
  const form=page.locator("form#consent");
  await form.waitFor({timeout:30000});
  const forward=form.getByRole("button",{name:"Review permissions"});
  const approve=form.getByRole("button",{name:"Approve access"});
  const review=form.locator("[data-review-step]");
  const group=form.locator("[data-workspace]:not([hidden])");
  const filter=group.getByRole("searchbox",{name:"Search channels"});
  const add=group.locator("[data-add-visible]");
  const exact=path=>group.locator('[data-channel][data-path="'+path+'"] [data-rule-kind=exact]');
  const branch=path=>group.locator('[data-channel][data-path="'+path+'"] [data-rule-kind=subtree]');
  const global=group.locator("[data-rule-kind=global]");
  const choose=row=>row.locator("[data-can-selected]");
  const bit=(row,v)=>row.locator('[data-bit="'+v+'"]');
  const currentGrants=async()=>page.evaluate(async()=>{
    const s=await(await fetch("/api/session",{credentials:"same-origin",cache:"no-store"})).json();
    const r=await fetch("/api/grants/manage/"+s.workspaces[0].id,{credentials:"same-origin",cache:"no-store"});
    if(!r.ok)throw Error("grant read failed");
    const j=await r.json();return [j.clients.length,j.grants.length];
  });
  const bounds=()=>page.evaluate(()=>({viewport:innerWidth,html:document.documentElement.scrollWidth}));
  async function checkLayout(){
    const x=await bounds();assert(x.html<=x.viewport,"horizontal overflow");
    const box=await group.locator(".channel-list").boundingBox();assert(box.height<=300,"unbounded channel list");
    await settleFiniteAnimations(page,"oauth consent "+count+" channels");
    assert.deepEqual((await new AxeBuilder({page}).analyze()).violations.map(v=>v.id),[]);
  }
  assert.equal(await group.locator("[data-channel]").count(),count);
  assert(await forward.isDisabled());assert(!(await approve.isVisible()));
  assert.equal(await page.locator("#grant-confirm").count(),0);
  assert.deepEqual(await currentGrants(),[0,0]);assert.equal(posts.length,0);
  if(process.env.CONSENT_SCREENSHOTS)await page.screenshot({path:join(process.env.CONSENT_SCREENSHOTS,"initial-"+count+".png"),fullPage:true,animations:"disabled"});
  await checkLayout();
  if(count===100){
    // 100 channels cannot exceed the server's 64-rule cap with bulk exact
    // additions. A filtered set can be added without wildcard expansion.
    assert(await add.isDisabled());
    await filter.fill("team-02");
    assert.equal(await group.locator("[data-channel]:not([hidden])").count(),10);
    await add.click();
    assert.equal(await group.locator("[data-can-selected]:checked").count(),10);
    assert.equal(await group.locator("[data-rule-kind=global] [data-can-selected]:checked").count(),0);
    assert.equal(await group.locator("[data-rule-kind=subtree] [data-can-selected]:checked").count(),0);
    await group.getByRole("button",{name:"Clear",exact:true}).click();
    assert(await forward.isDisabled());
  }
  await filter.fill("team-00");
  assert.equal(await group.locator("[data-channel]:not([hidden])").count(),10);
  // Global explicit zero-mask denial, a branch read rule and an exact
  // post-only override. These must remain distinct in the review and wire.
  await choose(global).check();
  await bit(global,1).uncheck();await bit(global,2).uncheck();
  await choose(exact("team-00")).check();await bit(exact("team-00"),1).uncheck();
  await choose(branch("team-00")).check();await bit(branch("team-00"),2).uncheck();
  const editor=exact("team-00").locator("[data-edit-toggle]");
  await editor.click();
  assert.match(await exact("team-00").locator("[data-rule-summary]").textContent(),/This: Post.*Branch: Read/);
  await group.getByRole("button",{name:"Selected",exact:true}).click();
  assert.equal(await group.locator("[data-channel]:not([hidden])").count(),1);
  await group.getByRole("button",{name:"Selected",exact:true}).click();
  if(count===100)await filter.fill("");
  if(process.env.CONSENT_SCREENSHOTS)await page.screenshot({path:join(process.env.CONSENT_SCREENSHOTS,"selection-"+count+".png"),fullPage:true,animations:"disabled"});
  await forward.click();
  assert(await review.isVisible());assert(!(await forward.isVisible()));assert(await approve.isEnabled());
  assert.equal(await review.locator("[data-review-rules] li").count(),3);
  assert.match(await review.locator("[data-review-count]").textContent(),/3 rules · 10 current channels with access/);
  assert.match(await review.innerText(),/Access lasts until you revoke it[\s\S]*up to one hour/);
  assert(!(await review.innerText()).includes("30 days"));
  const reviewText=await review.locator("[data-review-rules]").innerText();
  assert.match(reviewText,/All channels[\s\S]*No access/);
  assert.match(reviewText,/This channel only[\s\S]*Post/);
  assert.match(reviewText,/Channel and descendants[\s\S]*Read/);
  assert.deepEqual(await currentGrants(),[0,0]);assert.equal(posts.length,0);
  await settleFiniteAnimations(page,"oauth consent review "+count+" channels");
  assert.deepEqual((await new AxeBuilder({page}).analyze()).violations.map(v=>v.id),[]);
  assert((await bounds()).html<=(await bounds()).viewport);
  if(process.env.CONSENT_SCREENSHOTS)await page.screenshot({path:join(process.env.CONSENT_SCREENSHOTS,"review-"+count+".png"),fullPage:true,animations:"disabled"});
  if(count!==100){
    // Back preserves exact edits but no approval or grant exists.
    await form.getByRole("button",{name:"Back",exact:true}).click();
    assert(await choose(exact("team-00")).isChecked());
    assert(!(await bit(exact("team-00"),1).isChecked()));
    await form.getByRole("button",{name:"Deny",exact:true}).click();
    await page.waitForURL(callback+"?*");
    assert.equal(returned.get("state"),q.get("state"));assert.equal(returned.get("error"),"access_denied");
    assert.equal(posts.length,1);assert.equal(posts[0].get("confirm"),"no");
  }else{
    // Change a hidden control without emitting a change event. Approving a
    // stale review returns to selection; nothing is sent to OAuth.
    await bit(exact("team-00"),1).evaluate(el=>{el.checked=true});
    await approve.click();
    await forward.waitFor();
    assert.equal(posts.length,0);
    assert.match(await form.locator("[role=status]").innerText(),/selection changed/);
    await editor.click();await bit(exact("team-00"),1).uncheck();
    await forward.click();
    assert.deepEqual(await currentGrants(),[0,0]);
    await approve.click();
    await page.waitForURL(callback+"?*");
    assert.equal(returned.get("state"),q.get("state"));assert(returned.get("code"));
    assert.equal(posts.length,1);assert.equal(posts[0].get("confirm"),"yes");
    const selected=posts[0].get("channels").split(",");assert.equal(selected.length,3);
    assert(selected.includes("x:0"));assert(selected.some(s=>/^e\d+:2$/.test(s)));assert(selected.some(s=>/^s\d+:1$/.test(s)));
    const token=await fetch(origin+"/oauth/token",{method:"POST",headers:{"Content-Type":"application/x-www-form-urlencoded"},
      body:new URLSearchParams({grant_type:"authorization_code",client_id:client,redirect_uri:callback,code:returned.get("code"),code_verifier:verifier,resource:origin+"/mcp"})});
    assert.equal(token.status,200);assert((await token.json()).access_token);
    // Existing grant path also requires separate review and keeps current
    // access when denied. No accidental replacement from review or back.
    const again=request();await page.goto(origin+"/oauth/authorize?"+again.q);
    const existing=page.locator("form#consent:not([data-enrollment])");
    await existing.waitFor();await existing.getByRole("button",{name:"Review permissions"}).click();
    assert.match(await existing.locator("[data-existing-card]").textContent(),/team-00/);
    assert.match(await existing.locator("[data-existing-expiry]").textContent(),/until you revoke it/);
    assert.equal(posts.length,1);
    await existing.getByRole("button",{name:"Deny",exact:true}).click();
    await page.waitForURL(callback+"?*");
    assert.equal(returned.get("error"),"access_denied");assert.equal(posts.length,2);
  }
  assert.deepEqual(errors,[]);
  console.log("Actual signed OAuth "+count+" channels: selection, filtering, exact review, "+(count===100?"approval/tamper/PKCE":"back/deny")+", responsive/axe PASS");
}catch(error){
  if(page&&process.env.CONSENT_SCREENSHOTS){
    await page.screenshot({path:join(process.env.CONSENT_SCREENSHOTS,"failure-"+count+".png"),fullPage:true,animations:"disabled",timeout:5000}).catch(()=>{});
  }
  throw error;
}finally{try{if(context)await context.close()}finally{await browser.close()}}
