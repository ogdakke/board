// Rebuild offline vectors from the public upstream implementation, not a local
// reimplementation. Usage: node tests/a3/refresh_can_oracle.mjs /path/to/board
import {execFileSync} from "node:child_process";
import {resolve,join} from "node:path";
import {pathToFileURL} from "node:url";
import {writeFileSync} from "node:fs";
const checkout=resolve(process.argv[2]), rev="b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478";
if (execFileSync("git",["-C",checkout,"rev-parse","HEAD"],{encoding:"utf8"}).trim()!==rev) throw Error("wrong upstream");
const {grantAccess}=await import(pathToFileURL(join(checkout,"packages/board/src/server/grants.ts")));
const {PERMISSIONS}=await import(pathToFileURL(join(checkout,"packages/board/src/server/access.ts")));
const names=["*","ci/","ci","ci/test/","ci/test","ci/test/nightly","ci-other","sec/"];
const paths=["ci","ci/test","ci/test/nightly","ci/test/nightly/a","ci-other","ci-others","sec","sec/build","other"];
const perms=[["read"],["post"],["label"],["sync"],[],["react"],["read","post"],["manage"]];
const grants=[], vectors=[];
const principal=level=>level===3?{kind:"app",clientId:"a"}:level===2?{kind:"all-apps"}:{kind:"everyone"};
const verbMask=verbs=>PERMISSIONS.reduce((a,p,i)=>a|(verbs.includes(p)?(1<<i):0),0);
const asMask=(access,path)=>PERMISSIONS.reduce((a,p,i)=>a|(access?.can(p,path)?(1<<i):0),0);
for(let sample=0;sample<32;sample++){
  const group=[];const rows=[];
  for(let i=0;i<8;i++){
    const pattern=names[(i+(sample>>2))%names.length];
    const level=sample%8===0?1:1+((sample+i)%3);
    const verbs=perms[(sample+3*i)%perms.length];
    group.push({principals:[principal(level)],can:{[pattern]:verbs}});
    rows.push([level,pattern,verbMask(verbs)]);
    if((i+sample)%3===0) {
      group.push({principals:[principal(level)],can:{[pattern]:["post"]}});rows.push([level,pattern,2]);
    }
  }
  const cap=perms[sample%perms.length], effective=grantAccess({caller:{kind:"app",clientId:"a"},teamApp:true,grants:group,cap});
  grants.push(rows);vectors.push([verbMask(cap),paths.map(path=>asMask(effective?.caller,path))]);
}
writeFileSync(new URL("./can-vectors.json",import.meta.url),JSON.stringify({rev,paths,grants,vectors})+"\n");
