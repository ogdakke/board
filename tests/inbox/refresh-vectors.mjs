// Generate offline differential fixtures from the actual pinned upstream
// reducer/changes/wake/candidate source fragments. No Plasma implementation
// computes any expected result. Usage: node tests/inbox/refresh-vectors.mjs /path/to/board [output]
import {writeFileSync} from 'node:fs';
import {oracle,plain,fold,E,state,revision} from './upstream-oracle.mjs';
const actor='owner/child',base=1700000000000;
const paths=['ci','ci/build','ci/build/next','ci-other','future/path','future/path/new','work/build','sec','sec/private','012/a'];
const events=[],followCases=[];
const e=(i,kind,p={})=>E(i,`item.${kind}`,{reader:actor,thread:10,message:null,channel:'ci/build',...p});
const a=(i,source,reasons=['mention'],p={})=>e(i,'arrived',{arrived:source,reasons,...p});
const f=(i,type,p={})=>E(i,type,{reader:actor,...p});
let seed=0x5eeda013;
const next=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed};
const choose=xs=>xs[next()%xs.length];
const wireReader=ev=>{
 const p=ev.payload;
 return {i:ev.index,kind:ev.type,at:Date.parse(ev.createdAt),reader:p.reader,thread:p.thread,msg:p.message,ch:p.channel,
   source:p.arrived,reasons:p.reasons,news:p.task,written:p.at,last:p.last,through:p.through,from:p.from,ids:p.unread,until:p.until,
   old_path:ev.type==='channel.renamed'?p.from:undefined,new_path:p.to,
   ...(ev.type==='channel.renamed'?{from:undefined}:{})};
};
const wireFollow=ev=>{const p=ev.payload;return {i:ev.index,kind:ev.type,at:Date.parse(ev.createdAt),reader:p.reader,path:p.channel,thread:p.thread,by:p.by,when:p.when,posted:p.at,through:p.through}};
const notice=ev=>ev.type==='inbox.item'?{cursor:Number(ev.cursor),reader:ev.item.reader,thread:ev.item.thread,message:ev.item.message,version:ev.item.version,change:ev.change,item:ev.item}:
 {cursor:Number(ev.cursor),reader:ev.reader,thread:Number(ev.thread),message:ev.message===null?null:Number(ev.message),version:ev.version,change:null,item:null};
async function readerCase(name,history){
 const folded=state(history),head=history.at(-1)?.index??0;
 const polls=[];
 for(const from of [...new Set([0,Math.min(1,head),Math.floor(head/2),Math.max(0,head-1),head])]){
   for(const visible of [paths,['ci/build','future/path','work/build'],[]]){
     const page=plain(await oracle.changes(history,folded,actor,path=>visible.includes(path),from));
     polls.push({from,visible,want:{cursor:page.cursor,full:page.full,events:page.events.map(notice)}});
   }
 }
 const wakes=[];
 for(const now of [base,base+head,base+head+10000]){
   const due=plain(await oracle.due(folded,actor,now));
   wakes.push({now,want:due.map(({payload:p})=>({key:{thread:p.thread,message:p.message},channel:folded.items[oracle.keyOf(p)].channel,until:p.until}))});
 }
 events.push({name,reader:actor,events:history.map(wireReader),head,items:Object.values(folded.items),polls,wakes});
}
await readerCase('empty',[]);
// Short prefix scenarios deliberately expose intermediate differences that a
// later explicit unread/re-add/rename might mask in a longer history.
await readerCase('partial read retains actual arrival 12',[a(1,10),a(2,12),e(3,'read',{through:10})]);
await readerCase('same summary retains different actual arrival 13',[a(1,10),a(2,13),e(3,'read',{through:10})]);
await readerCase('task news survives read before its own arrival position',[a(1,10),a(2,12,['task'],{task:'assigned'}),a(3,15,['thread']),e(4,'read',{through:11})]);
await readerCase('task news clears exactly at its own position',[a(1,10),a(2,12,['task'],{task:'assigned'}),a(3,15,['thread']),e(4,'read',{through:12})]);
await readerCase('manual unsnooze does not create passive wake or reorder',[a(1,10),e(2,'snoozed',{until:base+100}),e(3,'read',{through:10}),e(4,'snoozed',{until:null})]);
await readerCase('old wake does not end a replacement snooze',[a(1,10),e(2,'snoozed',{until:base+3}),e(3,'snoozed',{until:base+9}),e(4,'woke',{until:base+3})]);
await readerCase('passive wake survives newer manual read in coalescing',[a(1,10),e(2,'snoozed',{until:base+3}),e(3,'woke',{until:base+3}),e(4,'read',{through:10})]);
await readerCase('visible removal supersedes earlier passive arrival',[a(1,10),e(2,'read',{through:10}),e(3,'removed')]);
await readerCase('quiet gaps and partial read',[
 a(1,10,['channel']),a(2,14,['mention','thread']),e(3,'read',{through:10}),e(4,'read',{through:11}),a(5,16,['task'],{task:'assigned'}),
 e(6,'read',{through:14}),a(7,18,['thread']),e(8,'read',{through:16}),e(9,'read',{through:12}),e(10,'unread',{from:11,unread:[11,13,18]})
]);
await readerCase('standalone reply and existing add',[
 a(1,10),e(2,'read',{through:20}),e(3,'added',{last:22}),e(4,'added',{message:23,last:23}),e(5,'read',{message:23,through:23}),
 e(6,'added',{message:23,last:23}),e(7,'removed',{message:23}),a(8,24,['thread','channel']),e(9,'added',{last:24})
]);
await readerCase('stale wake after resnooze and manual wake',[
 a(1,10),e(2,'snoozed',{until:base+3}),e(3,'snoozed',{until:base+8}),e(4,'woke',{until:base+3}),
 e(5,'read',{through:10}),e(6,'snoozed',{until:null}),e(7,'snoozed',{until:base+8}),e(8,'woke',{until:base+8}),
 e(9,'woke',{until:base+8}),e(10,'snoozed',{until:base+13}),a(11,12,['thread'],{at:base}),e(12,'woke',{until:base+13})
]);
await readerCase('current hidden item and removal coalescing',[
 a(1,10,['mention']),a(2,11,['channel']),e(3,'read',{through:11}),E(4,'channel.renamed',{reader:actor,from:'ci/build',to:'sec/private'}),
 e(5,'arrived',{thread:20,arrived:20,channel:'future/path',reasons:['channel']}),e(6,'removed',{channel:'sec/private'}),
 e(7,'read',{thread:20,through:20,channel:'future/path'}),e(8,'arrived',{thread:20,arrived:21,channel:'future/path',reasons:['thread']}),
 e(9,'snoozed',{thread:20,channel:'future/path',until:base+12})
]);
await readerCase('duplicate edge and read-through fence',[
 a(1,10),a(2,10,['thread']),e(3,'read',{through:12}),a(4,10,['mention','channel']),a(5,12,['task'],{task:'ready'}),a(6,13,['thread']),
 e(7,'removed'),a(8,20,['channel'])
]);
await readerCase('newest thousand cap with later read',[
 ...Array.from({length:1005},(_,i)=>a(i+1,i+10,['thread'])),e(1006,'read',{through:16}),a(1007,1200,['channel']),e(1008,'snoozed',{until:base+1020})
]);
let long=[];
for(let i=1;i<=425;i++){
 const thread=[10,20,30,40][i%4],channel=paths[i%paths.length];
 if(i%11===0)long.push(e(i,'removed',{thread,channel}));
 else if(i%7===0)long.push(e(i,'read',{thread,through:100+i-3,channel}));
 else long.push(a(i,100+i,['thread','channel'],{thread,channel}));
}
await readerCase('exact page horizon 200 and current-state coalescing',long);
for(let sample=0;sample<32;sample++){
 let history=[],current={items:{}},source=200;
 const count=30+next()%50;
 for(let i=1;i<=count;i++){
   const thread=choose([10,20,30,40]),msg=next()%4===0?thread+1:null,channel=choose(paths),kind=next()%11;
   const p={thread,message:msg,channel},key=oracle.keyOf(p),old=current.items[key];let event;
   if(kind<=2){source+=1+next()%4;const reasons=choose([['channel'],['thread','mention'],['channel','mention','thread'],['task']]);
      const task=reasons.includes('task')?choose(['assigned','ready']):undefined;
      event=a(i,next()%13===0?source-1:source,reasons,{thread,message:null,channel,task,at:next()%3===0?base+i-10:undefined});}
   else if(kind===3)event=e(i,'added',{...p,last:msg??source});
   else if(kind===4)event=e(i,'removed',p);
   else if(kind===5)event=e(i,'read',{...p,through:Math.max(thread,source-next()%16)});
   else if(kind===6){const from=source-5;event=e(i,'unread',{...p,from,unread:next()%4===0?[]:[from,from+2]});}
   else if(kind===7)event=e(i,'snoozed',{...p,until:next()%4===0?null:base+i+10});
   else if(kind===8)event=e(i,'woke',{...p,until:old?.snoozed??base+i-3});
   else if(kind===9)event=E(i,'channel.renamed',{reader:actor,from:choose(paths),to:choose(paths)});
   else event=e(i,'read',{...p,through:thread});
   history.push(event);current=plain(oracle.readerReducer.f(current,event));
 }
 await readerCase(`mixed committed reader history ${sample}`,history);
}
const followPaths=['ci','ci/','ci/build/','future/path/','ci-other','sec/private','012/'];
function followCase(name,history){
 const state=fold(oracle.followingReducer,history);
 const snapshot={taken:state.taken,
  channels:Object.keys(state.channels).sort().map(channel=>({channel,...state.channels[channel]})),
  threads:Object.keys(state.threads).map(Number).sort((a,b)=>a-b).map(thread=>({thread,posted:null,...state.threads[thread]})),
  left:Object.keys(state.left).map(Number).sort((a,b)=>a-b)};
 const checks=[];
 for(const thread of [10,20,30])for(const path of paths){
   const writer=choose([actor,'owner','owner/child/under','elsewhere']),mentioned=choose([[],['owner'],[actor],['owner/child/under'],[actor,'owner']]);
   const assigned=choose([null,'owner',actor,'owner/child/under']),ownChange=next()%5===0;
   checks.push({thread,path,writer,mentioned,assigned,ownChange,
      covers:oracle.channelBrings(state,thread,path),post:plain(oracle.candidatePost(state,actor,writer,thread,path,mentioned)),ready:plain(oracle.candidateReady(state,actor,thread,path,assigned,ownChange))});
 }
 followCases.push({name,reader:actor,events:history.map(wireFollow),want:snapshot,checks});
}
followCase('future path and leaf exclusions',[
 f(1,'channel.followed',{channel:'future/path/'}),f(2,'channel.followed',{channel:'ci'}),f(3,'thread.unfollowed',{thread:10}),
 f(4,'thread.followed',{thread:20,by:'mentioned',when:base}),f(5,'thread.posted',{thread:20,at:99,when:base+4}),
 f(6,'log.taken',{through:100}),f(7,'log.taken',{through:90})
]);
followCase('leave then mention then post',[
 f(1,'channel.followed',{channel:'ci/'}),f(2,'thread.followed',{thread:10}),f(3,'thread.unfollowed',{thread:10}),
 f(4,'thread.followed',{thread:10,by:'mentioned',when:base}),f(5,'thread.posted',{thread:10,at:99,when:base+3}),
 f(6,'channel.unfollowed',{channel:'ci/'}),f(7,'channel.followed',{channel:'ci/build/'})
]);
for(let sample=0;sample<36;sample++){
 const history=[];
 for(let i=1;i<=30+next()%30;i++){
   const thread=choose([10,20,30]),channel=choose(followPaths),k=next()%6;
   if(k===0)history.push(f(i,'channel.followed',{channel}));
   if(k===1)history.push(f(i,'channel.unfollowed',{channel}));
   if(k===2)history.push(f(i,'thread.followed',{thread,by:next()%2?'mentioned':undefined,when:next()%2?base+i-5:undefined}));
   if(k===3)history.push(f(i,'thread.unfollowed',{thread}));
   if(k===4)history.push(f(i,'thread.posted',{thread,at:100+i,when:base+i-3}));
   if(k===5)history.push(f(i,'log.taken',{through:next()%400}));
 }
 followCase(`mixed committed following history ${sample}`,history);
}
const coverage=followPaths.flatMap(followed=>paths.map(path=>({followed,path,want:oracle.covers(followed,path)})));
const vector={rev:revision,readers:events,following:followCases,coverage};
writeFileSync(process.argv[3]??new URL('./vectors.json',import.meta.url),JSON.stringify(vector)+'\n');
console.log(`inbox vectors: reader histories=${events.length}, committed reader events=${events.reduce((a,x)=>a+x.events.length,0)}, polls=${events.reduce((a,x)=>a+x.polls.length,0)}, wake checks=${events.reduce((a,x)=>a+x.wakes.length,0)}, follow histories=${followCases.length}, committed follow events=${followCases.reduce((a,x)=>a+x.events.length,0)}, candidate checks=${followCases.reduce((a,x)=>a+x.checks.length,0)}, path coverage=${coverage.length}`);
