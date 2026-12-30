// Differential oracle for the production native fold implementation.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
assert.equal(process.versions.unicode,'17.0');
const cases=['','Deploy FAILED at 100% on a_b','Crème Brûlée','e\u0301','é','\u0130','Straße','K','ΟΣ','ΟΣΑ','AΣ\u0345','\u0345Σ','AΣ\u0345B','AΣ\u02B0','\u02B0Σ','AΣ\u0301','AΣ\u0301B','𐐒𐐧'];
for(let cp=0;cp<=0x10ffff;cp++){
  if(cp>=0xd800&&cp<=0xdfff)continue;
  const s=String.fromCodePoint(cp);
  if(s!==s.toLowerCase())cases.push(s);
  // Check every property member in both left/right sigma contexts, including
  // cased AND case-ignorable overlap and case-ignorable-only strings.
  if(/\p{Cased}|\p{Case_Ignorable}/u.test(s))cases.push(s+'Σ','AΣ'+s,'AΣ'+s+'Z');
  if(cp%997===0)cases.push(s+'ABC'+s+'Σ');
}
const result=spawnSync(process.argv[2],[],{input:JSON.stringify(cases),encoding:'utf8',maxBuffer:16*1024*1024,timeout:120_000});
assert.equal(result.status,0,result.stderr);
const actual=JSON.parse(result.stdout);
assert.equal(actual.length,cases.length);
for(let i=0;i<cases.length;i++)assert.equal(actual[i],cases[i].toLowerCase(),[...cases[i]].map(x=>x.codePointAt(0).toString(16)).join(' '));
console.log(`native Unicode 17 lowercasing matches ECMAScript in ${cases.length} cases`);
