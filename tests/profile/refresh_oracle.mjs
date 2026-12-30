// Expected behavior comes from the actual pinned upstream, not a local
// reimplementation. Run with a verified checkout and its installed modules
// (or a directory containing the pinned Zod dependency).
import { execFileSync } from 'node:child_process'
import { cpSync, mkdtempSync, symlinkSync, rmSync, writeFileSync, readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { tmpdir } from 'node:os'
import { pathToFileURL } from 'node:url'

const rev='b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478'
const checkout=resolve(process.argv[2])
const modules=resolve(process.argv[3]??join(checkout,'node_modules'))
if(execFileSync('git',['-C',checkout,'rev-parse','HEAD'],{encoding:'utf8'}).trim()!==rev)
  throw new Error('wrong upstream commit')
const tmp=mkdtempSync(join(tmpdir(),'plasma-profile-oracle-'))
try {
  cpSync(join(checkout,'packages/board/src'),join(tmp,'src'),{recursive:true})
  symlinkSync(modules,join(tmp,'node_modules'),'dir')
  const load=(p)=>import(pathToFileURL(join(tmp,'src',p)))
  const {isProfileName,profileAbove,profileShownName,nameOrUnder}=await load('contract/profiles.ts')
  const {parseProfileHeader}=await load('contract/profile-header.ts')
  const {resolveActor}=await load('server/actors.ts')
  const {wroteAs}=await load('server/auth.ts')
  const {actorDirectory,actorsPage}=await load('server/actors-page.ts')
  // The actual upstream author operation imports unrelated store/sync
  // runtime packages. Extract its exact function and exact error factory
  // text into this disposable module; wire only its real pure dependencies.
  // This executes unchanged upstream code, not a local semantic oracle.
  const writes=readFileSync(join(tmp,'src/server/writes.ts'),'utf8')
  const factoryStart=writes.indexOf('const messageNotFound = ')
  const factoryEnd=writes.indexOf('\n\n/**',factoryStart)
  const ownStart=writes.indexOf('export async function authorizeOwn(')
  const ownEnd=writes.indexOf('\n\n/**',ownStart)
  if([factoryStart,factoryEnd,ownStart,ownEnd].some(n=>n<0))throw Error('pinned source layout')
  writeFileSync(join(tmp,'src/server/profile-own-oracle.ts'),[
    "import { wroteAs } from './auth.ts'",
    "import { authorize } from './access.ts'",
    "import { forbidden, notFound } from './errors.ts'",
    writes.slice(factoryStart,factoryEnd),
    writes.slice(ownStart,ownEnd),
  ].join('\n'))
  const {authorizeOwn}=await load('server/profile-own-oracle.ts')
  const {compileAccess}=await load('server/access.ts')
  const names=[
    '', 'a','A','claude','Claude/W-7K','claude/812','claude/812/sub',
    'ink/w-7k3p2q/msg_0e6d3fc9-1565-4293-8ba9-f3bea4d3f4d4_1',
    'a/1/2/3/4','a-','a-/b','a-/b-c','a_','a_/b','a_1','1a',
    'claude/','claude//812','812/claude','claude/_x','claude/run_',
    'claude/812-','claude/run_/a','claude/8.12','cl_aude/812',
    'a/0','a/0-1','a/0_1','a/0__1','a/-x','a/_x','a/x--y',
    'a/0/1_2','a /b','a/b c','a:b','a+b','a/b:c','a/b+c',
    'claude/'+ 'a'.repeat(121),'claude/'+ 'a'.repeat(122),
    'A'.repeat(128),'A'.repeat(129),'á','é','K','ſ','a/💬','a\n',
    'a\r','a\t','a\u0000','a\u2028','a\u2029',
  ]
  // Deterministic generated whole-boundary controls, including mixed case.
  let state=0x5c3810
  const next=()=>{state^=state<<13;state^=state>>>17;state^=state<<5;return state>>>0}
  const alphabet='AaZz09_-/ .:+'
  for(let n=0;n<128;n++){
    let word='';const len=1+next()%20;for(let i=0;i<len;i++)word+=alphabet[next()%alphabet.length]
    names.push(word)
  }
  const nameTests=[...new Set(names)].map(name=>{
    const valid=isProfileName(name)
    return {name,valid,canonical:valid?name.toLowerCase():null,above:valid?profileAbove(name.toLowerCase()):null,shown:valid?profileShownName(name):null}
  })
  const rawHeaders=[
    '', ' ', 'fixer','FIXER','"fixer"','"Claude/812"',' fixer ',
    'fixer;avatar="https://example.test/a.png"',
    'fixer; avatar="https://example.test/a.png"',
    'fixer;avatar="a\\\"b"','fixer;avatar="a\\\\b"','fixer;avatar=""',
    'fixer;avatar="one";avatar="two"','fixer;foo;bar=?1;avatar="url"',
    'fixer;flag;skip=foo;decimal=123.456;binary=:a+/=:;negative=-1',
    'fixer;abc=123456789012345','fixer;abc=1234567890123456',
    'fixer;abc=123456789012.123','fixer;abc=1234567890123.1',
    'fixer;abc=123.1234','fixer;abc=-0.1','fixer;abc=?0','fixer;abc=?2',
    'fixer;abc=::','fixer;abc=:@@@@:','fixer;abc=:a:=','fixer;abc=',
    'fixer;abc=foo:bar','fixer;avatar=token','fixer;avatar',
    'fixer;AVATAR="x"','fixer;avatar ="x"','fixer;avatar= "x"',
    'fixer ;avatar="x"','fixer; avatar="x"  ','fixer, other',
    'fixer;','fixer;;x','fixer;  x','fixer;1a=x','fixer;*=x',
    '"fixer\\q"','"fixer','"fixer\n"','"ä"','"foo";avatar="a\u007f"',
    '?1','123','123.4','-1',':abc:', '*', 'fixer/123', 'fixer+codec',
    'fixer;foo=foo-bar_abc:1/2','fixer;foo=abc@x',
    'fixer;*._-x=abc','fixer;*._-x=?1;avatar="final"',
    'fixer\t','\tfixer','fixer;avatar="https:\\/x"'
  ]
  const headers=rawHeaders.map(raw=>{
    try{return {raw,parsed:parseProfileHeader(raw)}}catch{return {raw,parsed:null}}
  })
  const claims=[]
  const roots=['local:user:ada','x'.repeat(247),'x'.repeat(248),'x'.repeat(249),'💡'.repeat(123)]
  const selected=[null,'',' ','Claude/812','"Claude/812"','claude/run_','a','a-','a/123456789','x'.repeat(128),'fixer;avatar="https://example.test/a"']
  for(const principal of roots)for(const raw of selected){
    try{
      const parsed=raw===null||raw.trim()===''?{name:null,avatar:null}:parseProfileHeader(raw)
      if(parsed.name!==null&&!isProfileName(parsed.name))throw Error('invalid name')
      // resolveActor consumes checked header facts; this fixture deliberately
      // does not claim WHATWG avatar-URL equivalence from another URL parser.
      const resolved=resolveActor({id:principal,kind:'person',handle:'Ada',expiresAt:null},{profile:parsed.name,avatar:parsed.avatar,scope:null})
      claims.push({principal,raw,result:{profile:resolved.author.profile,handle:resolved.actor.handle,name:resolved.actor.name,avatar:resolved.actor.avatar}})
    }catch{claims.push({principal,raw,result:null})}
  }
  const profiles=[null,'claude','claude/812','claude/812/sub','claude/790','claude/81','claude/812x','claud','codex','a-','a-/9']
  const rows=[]
  for(const principal of ['local:user:ada','local:user:bob','local:app:worker'])for(const profile of profiles){
    const base=principal.endsWith(':ada')?'aDa':principal.endsWith(':bob')?'bob':'worker'
    rows.push({principal,profile,id:profile===null?principal:principal+'+'+profile,handle:profile===null?base:base+'/'+profile})
  }
  const owned=[]
  for(let i=0;i<rows.length;i++)for(let j=0;j<rows.length;j++){
    const a=rows[i],b=rows[j]
    owned.push([i,j,wroteAs({principal:{id:a.principal},actor:{id:a.id}},{principal:b.principal,actor:b.id})])
  }

  const changes=[]
  for(const [i,j] of [[0,3],[1,3],[3,1],[2,4],[7,2],[5,2],[2,2],[1,12],[0,11]]) {
    const caller=rows[i],author=rows[j]
    for(const exists of [false,true])for(const read of [false,true])for(const blind of [false,true])for(const post of [false,true])for(const verb of ['edit','delete']){
      const access=compileAccess({'*':[...(read?['read']:[]),...(post?['post']:[])]})
      const identity={principal:{id:caller.principal,access},actor:{id:caller.id}}
      const ctx={reads:{message:async()=>exists?{id:1,channel:'dev',by:{actor:author.id,principal:author.principal,profile:author.profile},blind}:undefined}}
      let status
      try{await authorizeOwn(ctx,identity,1,verb);status=200}catch(error){status=error.status;if(![403,404].includes(status))throw error}
      changes.push({i,j,exists,read,blind,post,verb,status})
    }
  }
  const dir=actorDirectory(rows)
  const directory=[]
  for(const prefix of [undefined,'','A','ADA','Ada/','ada/c','ada/claude','ada/claude/','ada/claude/8','ada/claude/812','ada/claude/812/','ada/claude/812/s','bob/claud','worker/','missing/'])
    for(const named of [false,true])for(const hide of [false,true]){
      const shown=(a)=>!hide||(!a.id.endsWith('/812')&&!a.id.endsWith('+claude'))
      const actual=actorsPage(dir,{prefix,named,limit:500,shown}).actors
      directory.push({prefix:prefix??null,named,hide,ids:actual.map(a=>a.id)})
    }
  const filters=['','/','a/','claude/','claude/812/','claude','julian/claude//',' x/','💡/'].map(value=>({value,...nameOrUnder(value)}))
  writeFileSync(new URL('./vectors.json',import.meta.url),JSON.stringify({rev,names:nameTests,headers,claims,rows,owned,changes,directory,filters})+'\n')
  console.log(JSON.stringify({names:nameTests.length,headers:headers.length,claims:claims.length,ownership:owned.length,changes:changes.length,directory:directory.length,filters:filters.length}))
} finally {rmSync(tmp,{recursive:true,force:true})}
