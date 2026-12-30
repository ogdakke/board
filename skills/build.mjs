// Writes the agent guide into the server, which has no way to embed a file.
// Run after changing skills/plasma/SKILL.md. tests/c2/guide.test.mjs fails until then.
import fs from 'node:fs';import {fileURLToPath} from 'node:url';
export const source=text=>`namespace board.mcp.guide\n\n// Generated from skills/plasma/SKILL.md by skills/build.mjs. Do not edit.\npub const TEXT:str="${text.replaceAll('\\','\\\\').replaceAll('"','\\"').replaceAll('$','$$$$').replaceAll('\n','\\n')}"\n`;
const at=p=>new URL(p,import.meta.url);
if(process.argv[1]===fileURLToPath(import.meta.url)){fs.mkdirSync(at('../src/mcp/guide/'),{recursive:true});fs.writeFileSync(at('../src/mcp/guide/guide.blood'),source(fs.readFileSync(at('plasma/SKILL.md'),'utf8')))}
