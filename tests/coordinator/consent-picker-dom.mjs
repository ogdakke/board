/** Supplemental native HTTP check; DOM-only, not a layout or accessibility substitute. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
const { default: { JSDOM } } = await import(pathToFileURL(process.argv[2]));
const { html, script, url, session, count, existing, expires } = JSON.parse(readFileSync(0, "utf8"));
const { window: w } = new JSDOM(html, {url, runScripts: "outside-only"});
const d = w.document;
let posts = [], fetches = 0;
w.fetch = async (path, opts) => {
  assert.equal(path, "/api/session");assert.equal(opts.credentials, "same-origin");fetches++;
  return {ok:true,json:async()=>session};
};
w.HTMLFormElement.prototype.submit = function() { posts.push(Object.fromEntries(new w.FormData(this))) };
w.eval(script);
const f = d.querySelector("form#consent");
assert(f);
const pick = f.querySelector("[data-select-step]"), review = f.querySelector("[data-review-step]");
const next = f.querySelector("[data-next]"), approve = f.querySelector('[value=approve]'), deny = f.querySelector('[value=deny]'), back = f.querySelector("[data-back]");
const q = (s,p=f) => {const e=p.querySelector(s);assert(e,s);return e;};
const change = e => e.dispatchEvent(new w.Event("change",{bubbles:true}));
const toggle = (e,v)=>{assert(!e.disabled);e.checked=v;change(e)};
const submit = el => f.dispatchEvent(new w.SubmitEvent("submit",{submitter:el,bubbles:true,cancelable:true}));
const drain = () => new Promise(resolve=>setImmediate(resolve));
assert(!pick.hidden && review.hidden && approve.hidden && !deny.disabled);
assert(!d.querySelector("#grant-confirm"));
if(existing) {
  assert(!f.dataset.enrollment);next.click();
  assert.match(q("[data-existing-card]", review).textContent, /team-00/);
  assert(!review.hidden && !approve.disabled && posts.length===0 && fetches===0);
  const lifetime=q("[data-existing-expiry]",review);
  if(expires){
    assert.equal(q("time",lifetime).dateTime,new Date(expires).toISOString());
    assert.match(lifetime.textContent,/expires on.*unless you revoke it sooner/);
    submit(approve);
  }else{
    assert.match(lifetime.textContent,/until you revoke it/);
    assert.equal(lifetime.querySelector("time"),null);
    submit(deny);
  }
  await drain();assert.equal(posts.length,1);assert.equal(fetches,1);
  process.stdout.write(JSON.stringify(posts[0]));w.close();process.exit(0);
}
const group = q("[data-workspace]:not([hidden])"), search=q("[data-channel-search]",group), add=q("[data-add-visible]",group);
const setSearch = s => {search.value=s;search.dispatchEvent(new w.Event("input",{bubbles:true}));};
const visible = () => group.querySelectorAll("[data-channel]:not([hidden])").length;
const groupChecked = () => group.querySelectorAll("[data-can-selected]:checked").length;
const row = (path, kind) => q('[data-channel][data-path="'+path+'"] [data-rule-kind='+kind+']',group);
const exact = row("team-00","exact"), branch = row("team-00","subtree"), global=q("[data-rule-kind=global]",group);
const select = r => q("[data-can-selected]",r), bit=(r,v)=>q('[data-bit="'+v+'"]',r);
assert.equal(visible(),count);assert(next.disabled);
if(count===100){
  assert(add.disabled);
  setSearch("team-02");assert.equal(visible(),10);assert(!add.disabled);
  add.click();assert.equal(groupChecked(),10);
  assert(!select(global).checked && group.querySelectorAll("[data-rule-kind=subtree] [data-can-selected]:checked").length===0);
  q("[data-clear]",group).click();assert.equal(groupChecked(),0);assert(next.disabled);
}
setSearch("team-00");assert.equal(visible(),10);
toggle(select(global),true);toggle(bit(global,1),false);toggle(bit(global,2),false);
toggle(select(exact),true);toggle(bit(exact,1),false);
toggle(select(branch),true);toggle(bit(branch,2),false);
assert.match(q("[data-rule-summary]",exact).textContent,/This: Post.*Branch: Read/);
const selected=q("[data-filter-selected]",group);selected.click();assert.equal(visible(),1);selected.click();assert.equal(visible(),10);
next.click();assert(review.hidden===false && pick.inert===true && approve.hidden===false && !approve.disabled);
assert.equal(posts.length,0);assert.equal(fetches,0);
const rows=[...q("[data-review-rules]",review).querySelectorAll("li")].map(e=>e.textContent);
assert.equal(rows.length,3);
assert.match(rows[0],/All channels.*No access/);assert.match(rows[1],/This channel only.*Post/);assert.match(rows[2],/Channel and descendants.*Read/);
assert.match(q("[data-review-count]",review).textContent,/3 rules · 10 current channels with access/);
assert.match(review.textContent,/Access lasts until you revoke it[\s\S]*up to one hour/);
assert(!review.textContent.includes("30 days"));
if(count !== 100) {
  back.click();assert(!pick.hidden && review.hidden);assert(select(exact).checked && !bit(exact,1).checked);
  assert.equal(posts.length,0);assert.equal(fetches,0);submit(deny);
} else {
  bit(exact,1).checked=true;
  submit(approve);await drain();assert.equal(posts.length,0);assert.equal(fetches,0);
  assert(!pick.hidden&&review.hidden);
  assert.match(q("[role=status]").textContent,/selection changed/);
  toggle(bit(exact,1),false);
  next.click();assert(!review.hidden&&pick.inert);
  submit(approve);
}
await drain();assert.equal(posts.length,1);assert.equal(fetches,1);
process.stdout.write(JSON.stringify(posts[0]));w.close();
