// The agent guide must name exactly the tools and commands that exist, in both directions.
import {test} from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import {source} from '../../skills/build.mjs';
const read=p=>fs.readFileSync(new URL('../../'+p,import.meta.url),'utf8');
const guide=read('skills/plasma/SKILL.md'),tools=read('src/mcp/tools/tools.blood'),launcher=read('src/cli/cli.blood'),client=read('cli/client.mjs');
test('server carries exactly this guide',()=>assert.equal(read('src/mcp/guide/guide.blood'),source(guide)));
const uniq=x=>[...new Set(x)].sort(),all=(s,re)=>uniq([...s.matchAll(re)].map(m=>m[1]));
const section=name=>{const s=guide.split('\n## ').find(x=>x.startsWith(name+'\n'));assert.ok(s,name);return s};
const specs=all(tools,/Spec\{name:"([a-z_]+)"/g);
const commands=JSON.parse(launcher.match(/\{\\"commands\\":.*?\}(?=\\n)/)[0].replaceAll('\\"','"')).commands;
const flags=new Set(all(client.match(/const ALL_FLAGS = new Set\(\[([\s\S]*?)\]\)/)[1],/"([a-z-]+)"/g));
test('guide lists every advertised tool and no other',()=>{assert.ok(specs.length>=32);assert.deepEqual(all(section('MCP tools'),/`(board_[a-z_]+)`/g),specs);for(const t of all(guide,/`(board_[a-z_]+)`/g))assert.ok(specs.includes(t),t)});
test('guide lists every CLI command and no other',()=>assert.deepEqual(all(section('CLI commands').split('\n').filter(l=>l.startsWith('| ')&&!l.startsWith('| Goal')).join('\n'),/`([a-z -]+)`/g),uniq(commands)));
test('guide examples use real commands and flags',()=>{const lines=all(guide,/`(board client [a-z][^`]*)`/g);assert.ok(lines.length>=7);for(const l of lines){const rest=l.slice(13);assert.ok(commands.some(c=>rest===c||rest.startsWith(c+' ')),l);for(const f of all(l,/ --([a-z-]+)/g))assert.ok(flags.has(f),f)}});
test('launcher accepts every client flag',()=>{for(const f of flags)if(f!=='json')assert.ok(launcher.includes(`"--${f}"`),f)});
test('guide scopes exist and every tool scope is explained',()=>{const table=section('Connect');for(const s of all(tools,/scope:"([a-z:]+)"/g))assert.ok(table.includes('`'+s+'`'),s)});
// The fast contract gate runs in CI without installing the SDK. It catches
// descriptor drift even when a synthetic CLI fixture has not been updated.
test('all typed CLI fields match actual native tool declarations',()=>{
  const literal=client.match(/const SHAPE = (\{[\s\S]*?\n\});\nfunction catalog/)[1];
  const entries=[...literal.matchAll(/^\s*(board_[a-z_]+):\s*(\[\s*\[[^\]]*\]\s*,\s*\[[^\]]*\]\s*,\s*\[[^\]]*\]\s*,?\s*\])\s*,/gm)];
  assert.equal(entries.length,[...literal.matchAll(/^\s*board_[a-z_]+:/gm)].length);
  assert.ok(entries.length>=30);
  const declarations=new Map(tools.split('\n').filter(line=>line.includes('Spec{name:"')).map(line=>{
    const name=line.match(/Spec\{name:"([a-z_]+)"/)[1];
    const fields=[...line.matchAll(/f\("([A-Za-z0-9_]+)",\.[A-Za-z0-9_]+,(true|false)\)/g)];
    const output=line.match(/output:\[([^\]]*)\]/)[1].match(/"[A-Za-z0-9_]+"/g).map(JSON.parse);
    return [name,[fields.map(f=>f[1]),fields.filter(f=>f[2]==='true').map(f=>f[1]),output]];
  }));
  const normalize=shape=>shape.map(part=>[...part].sort());
  for(const [,name,shape] of entries){
    assert.ok(declarations.has(name),name);
    assert.deepEqual(normalize(JSON.parse(shape.replace(/,\s*\]/g,']'))),normalize(declarations.get(name)),name);
  }
});
