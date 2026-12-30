// Run pinned upstream's actual pure reducers and coalescing function, with a
// minimal in-memory session adapter. No server, F0 runner, network or credentials.
// Usage: node tests/inbox/upstream-oracle.mjs /path/to/board
// Apache-2.0 reference code is loaded only from the verified checkout.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { stripTypeScriptTypes } from 'node:module';
import { runInNewContext } from 'node:vm';

const revision = 'b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478';
const checkout = resolve(process.argv[2] ?? '');
assert.equal(execFileSync('git',['-C',checkout,'rev-parse','HEAD'],{encoding:'utf8'}).trim(), revision);
const file = 'packages/board/src/server/inbox.ts';
const raw = readFileSync(join(checkout,file),'utf8');
assert.equal(createHash('sha256').update(raw).digest('hex'),'a2b1b9c3b503756de3fa59526248e199c3294ca33bf353be1687c0aa990b1461');
const part = (from, to) => {
  const a = raw.indexOf(from), b = raw.indexOf(to, a + from.length);
  assert(a >= 0 && b > a, `${from} .. ${to}`);
  return raw.slice(a,b);
};
// Extract only the pinned pure functions, retaining their exact implementation.
// `experimental-a2` normally provides reducer registration/session storage.
// Here `fold` exposes the callback; event history is a supplied literal array.
const reducers = [
  part('const followingReducer = reducer(', '/** An item as the fold keeps it.'),
  part('const keyOf = ', '/** An append that holds an event ID'),
  part('  async function changes(identity:', '\n  return {\n    server,'),
  part('  async function wake(identity:', '  /** Who the board knows of now:'),
].join('\n');
// These exact source fragments are the candidate-reason decisions inside
// takeIn. Its transaction/history/authorization remain outside this oracle.
const followCoverage = part('      const follows = (root: number)', '      const brought =');
const postStart = raw.indexOf('const reasons = withReasons(', raw.indexOf("if (event.type !== 'message.posted')"));
const postEnd = raw.indexOf('if (reasons.length === 0) continue', postStart);
const readyStart = raw.indexOf('const reasons = withReasons(', raw.indexOf("if (event.type === 'task.ready')"));
const readyEnd = raw.indexOf('if (reasons.length === 0 ||', readyStart);
assert(postStart>=0 && postEnd>postStart && readyStart>=0 && readyEnd>readyStart);
const source = `
const UNREAD_MAX = 1000, PAGE = 200, readersContract = null;
const reducer = ({ initialState }) => ({ fold: (f) => ({ initialState, f }) });
const own = (map, key) => Object.hasOwn(map,key) ? map[key] : undefined;
const setOwn = (map,key,value) => {Object.defineProperty(map,key,{value,writable:true,enumerable:true,configurable:true});return value};
const ref = String;
let sessionHistory = [], readerState = null, wakeNow = 0, wakeEvents = [];
class Date extends HostDate { static now() { return wakeNow } }
const sessionOf = (actor) => ({ history: async ({gte,lte}) => sessionHistory.filter(e => e.index>=gte && e.index<=lte && e.payload.reader===actor) });
const stateOf = async () => ({state:readerState});
const shown = async (_identity,item) => ({view:item});
const idempotentId = async (...parts) => JSON.stringify(parts);
const once = async (_session,events) => wakeEvents.push(...events);
${reducers}
({ followingReducer, readerReducer, covers, named, withReasons, keyOf,
  changes: (history,state,actor,readable,from) => {
    sessionHistory=history;readerState=state;
    return changes({actor:{id:actor},principal:{access:{readable}}},from);
  },
  due: async (state,actor,now) => {
    readerState=state;wakeNow=now;wakeEvents=[];
    await wake({actor:{id:actor}});return wakeEvents;
  },
  channelBrings: (state,root,channel) => {
    const followed=new Map();${followCoverage};return channelBrings(root,channel);
  },
  candidatePost: (state,me,writer,root,channel,mentions) => {
    if(writer===me)return [];
    const followed=new Map();${followCoverage};
    const payload={text:''}, mentionedActors = () => mentions;
    ${raw.slice(postStart,postEnd)}return reasons;
  },
  candidateReady: (state,me,root,channel,assigned,ownChange) => {
    if(ownChange)return [];
    const followed=new Map();${followCoverage};
    const payload={for:assigned},task={id:root};
    ${raw.slice(readyStart,readyEnd)}return reasons;
  },
})`;
const oracle = runInNewContext(stripTypeScriptTypes(source), {HostDate: Date}, {timeout:1000});
const plain = x => JSON.parse(JSON.stringify(x));
const ms = n => new Date(1700000000000+n).toISOString();
const E = (index,type,payload) => ({index,type,createdAt:ms(index),payload});
const itemEvent = (index,type,payload={}) => E(index,`item.${type}`,{reader:'owner/child',thread:10,message:null,channel:'ci/build',...payload});
const arrived = (i,id,reasons=['mention'],extra={}) => itemEvent(i,'arrived',{arrived:id,reasons,...extra});
const fold = (reducer,events) => {
  let state=plain(reducer.initialState);
  for(const event of events) state=reducer.f(state,event);
  return plain(state);
};
const state = xs => fold(oracle.readerReducer,xs);
const item = xs => state(xs).items.t10;
let checks = 0;
const test = async (name,f) => {await f();checks++;console.log(`ok ${checks} - ${name}`)};

await test('path-only exact or subtree, never a lookalike sibling',()=>{
  const paths=['ci','ci/build','ci/build/next','ci-other','c','ci2/build'];
  assert.deepEqual(paths.map(x=>oracle.covers('ci/',x)),[true,true,true,false,false,false]);
  assert.deepEqual(paths.map(x=>oracle.covers('ci',x)),[true,false,false,false,false,false]);
  assert.equal(oracle.named('ci/'),'ci');
});
await test('thread reasons canonical union, no task unread message increment',()=>{
  const a=item([arrived(1,10,['channel','mention']),arrived(2,12,['thread','mention']),arrived(3,14,['task'],{task:'assigned'})]);
  assert.deepEqual(a.reasons,['mention','task','thread','channel']);
  assert.deepEqual(a.unread,[10,12]); assert.deepEqual(a.task,{news:'assigned',at:14});
});
await test('two indistinguishable summaries require different unread edges',()=>{
  // Quiet gaps are not arrivals; summary count/from alone loses information.
  const a=[arrived(1,10),arrived(2,12)], b=[arrived(1,10),arrived(2,13)];
  const summary=x=>[item(x).unread.length,item(x).unread[0],item(x).version,item(x).order];
  assert.deepEqual(summary(a),summary(b));
  assert.deepEqual(item([...a,itemEvent(3,'read',{through:10})]).unread,[12]);
  assert.deepEqual(item([...b,itemEvent(3,'read',{through:10})]).unread,[13]);
});
await test('duplicate arrived ID is one unread message and read-through fences it',()=>{
  const a=item([arrived(1,10),arrived(2,10),itemEvent(3,'read',{through:10}),arrived(4,10)]);
  assert.deepEqual(a.unread,[]);
});
await test('upstream cap retains newest 1000 arrivals, not oldest',()=>{
  const a=item(Array.from({length:1005},(_,i)=>arrived(i+1,i+10)));
  assert.equal(a.unread.length,1000); assert.equal(a.unread[0],15); assert.equal(a.unread.at(-1),1014);
});
await test('manual mark unread can repopulate explicit earlier visible messages',()=>{
  const a=item([arrived(1,10),itemEvent(2,'read',{through:20}),itemEvent(3,'unread',{from:11,unread:[11,13,16]})]);
  assert.equal(a.read,10); assert.deepEqual(a.unread,[11,13,16]); assert.equal(a.change,'unread');
});
await test('task news uses own arrival index, not latest message timestamp',()=>{
  const a=[arrived(1,10),arrived(2,12,['task'],{task:'assigned'}),arrived(3,15,['thread'])];
  assert.equal(item([...a,itemEvent(4,'read',{through:11})]).task.news,'assigned');
  const read=item([...a,itemEvent(4,'read',{through:12})]);
  assert.equal(read.task,null); assert.deepEqual(read.unread,[15]);
});
await test('explicit add to existing item preserves order and unread, standalone reply separate',()=>{
  const a=[arrived(1,10),itemEvent(2,'read',{through:15}),itemEvent(3,'added',{last:16}),itemEvent(4,'added',{message:16,last:16})];
  const s=state(a).items; assert.deepEqual(Object.keys(s).sort(),['m16','t10']);
  assert.deepEqual(s.t10.unread,[]); assert.deepEqual(s.t10.reasons,['mention','added']);
  assert.equal(s.t10.order,1); assert.equal(s.t10.version,3); assert.deepEqual(s.m16.unread,[16]);
});
await test('remove and new arrival produce fresh item, not resurrect old unread state',()=>{
  const a=item([arrived(1,10),itemEvent(2,'removed'),arrived(3,15,['thread'])]);
  assert.deepEqual(a.reasons,['thread']); assert.deepEqual(a.unread,[15]); assert.equal(a.version,3);
});
await test('read, manual snooze and manual unsnooze do not move order',()=>{
  const a=item([arrived(1,10),itemEvent(2,'snoozed',{until:99}),itemEvent(3,'read',{through:10}),itemEvent(4,'snoozed',{until:null})]);
  assert.equal(a.snoozed,null); assert.equal(a.order,1); assert.equal(a.at,Date.parse(ms(1))); assert.equal(a.change,'woke');
});
await test('wake only expected snooze, advances order/version at durable wake',()=>{
  const a=[arrived(1,10),itemEvent(2,'snoozed',{until:99}),itemEvent(3,'snoozed',{until:100}),itemEvent(4,'woke',{until:99})];
  assert.equal(item(a).snoozed,100); assert.equal(item(a).version,3);
  const wake=item([...a,itemEvent(5,'woke',{until:100})]);
  assert.equal(wake.snoozed,null); assert.equal(wake.order,5); assert.equal(wake.version,5);
  assert.deepEqual(wake.came,{version:5,change:'woke'});
});
await test('arrival disarms old snooze and wakes at arrival order',()=>{
  const a=item([arrived(1,10),itemEvent(2,'snoozed',{until:99}),arrived(3,12),itemEvent(4,'woke',{until:99})]);
  assert.equal(a.snoozed,null);assert.equal(a.order,3);assert.equal(a.version,3);assert.equal(a.came.change,'arrived');
});
await test('follow provenance, own post refresh, left and later mentioned',()=>{
  const e=(i,type,p={})=>E(i,type,{reader:'owner/child',thread:10,...p});
  const a=[e(1,'thread.followed',{by:'asked'}),e(2,'thread.posted',{at:20,when:120}),e(3,'thread.unfollowed')];
  let s=fold(oracle.followingReducer,a);assert.equal(s.threads['10'],undefined);assert.equal(s.left['10'],true);
  s=fold(oracle.followingReducer,[...a,e(4,'thread.followed',{by:'mentioned',when:130})]);
  assert.equal(s.left['10'],undefined);assert.deepEqual(s.threads['10'],{by:'mentioned',when:130,order:4});
  s=fold(oracle.followingReducer,[...a,e(4,'thread.followed',{by:'mentioned'}),e(5,'thread.posted',{at:22,when:150})]);
  assert.deepEqual(s.threads['10'],{by:'posted',posted:22,when:150,order:5});
});
await test('channel rename moves item but path follow remains at old path',()=>{
  const ren=E(2,'channel.renamed',{reader:'owner/child',from:'ci/build',to:'work/build'});
  assert.equal(item([arrived(1,10),ren]).channel,'work/build');
  const s=fold(oracle.followingReducer,[E(1,'channel.followed',{reader:'owner/child',channel:'ci/'})]);
  assert.deepEqual(Object.keys(s.channels),['ci/']); assert(!oracle.covers('ci/','work/build'));
});
await test('coalesced arrival survives later read, subsequent cursor sees read only',async()=>{
  const xs=[arrived(1,10),itemEvent(2,'read',{through:10})];
  let r=plain(await oracle.changes(xs,state(xs),'owner/child',()=>true,0));
  assert.equal(r.cursor,2);assert.equal(r.events.length,1);assert.equal(r.events[0].change,'arrived');assert.equal(r.events[0].cursor,'1');assert.equal(r.events[0].item.version,2);assert.deepEqual(r.events[0].item.unread,[]);
  r=plain(await oracle.changes(xs,state(xs),'owner/child',()=>true,1));
  assert.equal(r.events[0].change,'read');assert.equal(r.events[0].cursor,'2');
});
await test('removed item coalesces to removal only, future page is empty',async()=>{
  const xs=[arrived(1,10),itemEvent(2,'removed')];
  let r=plain(await oracle.changes(xs,state(xs),'owner/child',()=>true,0));
  assert.deepEqual(r.events,[{type:'inbox.removed',cursor:'2',version:2,thread:'10',message:null,reader:'owner/child'}]);
  r=plain(await oracle.changes(xs,state(xs),'owner/child',()=>true,2));assert.deepEqual(r.events,[]);
});
await test('narrow caller cannot learn hidden item or removal, another profile no news',async()=>{
  const a=[arrived(1,10),itemEvent(2,'read',{through:10})];
  const denied=path=>path==='other';
  assert.deepEqual(plain(await oracle.changes(a,state(a),'owner/child',denied,0)).events,[]);
  const removed=[arrived(1,10),itemEvent(2,'removed')];
  assert.deepEqual(plain(await oracle.changes(removed,state(removed),'owner/child',denied,0)).events,[]);
  assert.deepEqual(plain(await oracle.changes(a,{items:{}},'owner',()=>true,0)).events,[]);
  assert.deepEqual(plain(await oracle.changes(a,{items:{}},'owner/child/under',()=>true,0)).events,[]);
});
console.log(`Pinned upstream inbox model: ${checks}/${checks} checks passed (${revision.slice(0,7)})`);

export {oracle,plain,fold,E,itemEvent,arrived,state,revision};
