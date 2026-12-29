"""Actual installed CLI bundle provenance. Release uses fresh cli/install.sh
with independently verified official Node binary/hash and exact npm lock.
No diagnostic bundle may be relabeled as release. No external credential.
"""
import hashlib,json,os,pathlib,re,stat,subprocess
P=pathlib.Path
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def inspect(repo,helper,release=False,node_sha=None):
 repo=repo.resolve();assert helper.is_dir() and not helper.is_symlink() and helper.resolve()==helper and not helper.is_relative_to(repo),'external installed CLI bundle required'
 cli=repo/'cli';assert digest(helper/'client.mjs')==digest(cli/'client.mjs'),'CLI helper source pin mismatch'
 assert json.loads((helper/'node_modules/@modelcontextprotocol/client/package.json').read_text())['version']=='2.6.0','CLI SDK pin mismatch'
 node=helper/'bin/node';assert node.is_file() and not node.is_symlink() and os.access(node,os.X_OK),'CLI executable missing/unsafe'
 node_digest=digest(node);assert subprocess.check_output([node,'--version'],text=True,timeout=10).strip()=='v24.24.0','CLI Node version pin mismatch'
 lock=digest(cli/'package-lock.json');package=digest(cli/'package.json')
 if release:
  assert type(node_sha) is str and re.fullmatch('[a-f0-9]{64}',node_sha) and node_digest==node_sha,'independently verified official Node digest required'
  assert all((helper/f).is_file() and not (helper/f).is_symlink() and digest(helper/f)==digest(cli/f) for f in ('package.json','package-lock.json')),'installed package/lock bytes mismatch'
 h=hashlib.sha256();count=total=0
 for p in sorted(helper.rglob('*')):
  mode=p.lstat().st_mode;assert stat.S_ISDIR(mode) or stat.S_ISREG(mode),'CLI bundle nonregular node/symlink'
  assert not mode&0o6022,'unsafe CLI bundle mode'
  if stat.S_ISREG(mode):
   count+=1;total+=p.stat().st_size;assert count<=20_000 and total<=512*1024*1024,'CLI runtime bundle bound'
   h.update((p.relative_to(helper).as_posix()+'\0'+digest(p)+'\n').encode())
 return {'helper':digest(helper/'client.mjs'),'lock':lock,'package':package,'node':node_digest,'tree':h.hexdigest(),'nodeVersion':'v24.24.0','release':release}
def marker(b):
 if not b['release']:return ''
 return '; CLI bundle mode=release; CLI package SHA256='+b['package']+'; Node binary SHA256='+b['node']+'; CLI bundle tree SHA256='+b['tree']
