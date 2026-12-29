#!/usr/bin/env python3
"""Deterministic archive and strict browser fragment controls (synthetic only)."""
import copy,json,os,pathlib,subprocess,sys,tempfile,unittest
P=pathlib.Path;ROOT=P(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'fresh'));import browser_static as b;import gate as g

def fixture(root):
 root.mkdir();(root/'assets').mkdir();(root/'.vite').mkdir()
 for name,data in {'index.html':b'html','landing.html':b'public','privacy.html':b'private','assets/app.js':b'js','.vite/manifest.json':b'{}'}.items():(root/name).write_bytes(data)
 return root
class BrowserStaticTests(unittest.TestCase):
 def test_deterministic_tar(self):
  with tempfile.TemporaryDirectory() as d:
   root=P(d);dist=fixture(root/'dist');first,t1,c1,s1=b.pack(dist,root/'first.tar')
   for p in dist.rglob('*'):
    if p.is_file():p.chmod(0o600);os.utime(p,(123456,123456))
   second,t2,c2,s2=b.pack(dist,root/'second.tar');self.assertEqual((t1,c1,s1),(t2,c2,s2));self.assertEqual(first['sha256'],second['sha256']);self.assertEqual(g.browser_static_tree_sha(root/'first.tar'),t1)
 def test_refuse_stale_pack(self):
  with tempfile.TemporaryDirectory() as d:
   root=P(d);dist=fixture(root/'dist');archive=root/'web.tar';b.pack(dist,archive)
   with self.assertRaises(g.GateError):b.pack(dist,archive)
 def test_refuse_symlink(self):
  with tempfile.TemporaryDirectory() as d:
   root=P(d);dist=fixture(root/'dist');(dist/'unsafe').symlink_to(root/'other')
   with self.assertRaises(g.GateError):b.pack(dist,root/'web.tar')
 def test_refuse_incomplete_static(self):
  with tempfile.TemporaryDirectory() as d:
   root=P(d);dist=fixture(root/'dist');(dist/'privacy.html').unlink()
   with self.assertRaises(g.GateError):b.pack(dist,root/'web.tar')
 def test_fragment_binding(self):
  with tempfile.TemporaryDirectory() as d:
   root=P(d);dist=fixture(root/'dist');archive=root/'web.tar';product,tree,count,size=b.pack(dist,archive);fragment=root/'fragment.json'
   ctx={'schemaVersion':1,'productSha':'1'*40,'verificationSha':'1'*40,'checkoutSha':'1'*40,'repository':'ogdakke/plasma','contracts':{},'pins':{'webPackage':'2'*64,'webLock':'3'*64},'toolchain':{},'status':'pass','runId':17,'runAttempt':1}
   runtime={'nodeVersion':'v24.24.0','npmVersion':'11.21.3','playwrightVersion':'1.66.1','chromiumVersion':'161.0.8219.4','chromiumRevision':'1260','webPackageSha256':'2'*64,'webLockSha256':'3'*64,'staticTreeSha256':tree,'fileCount':count,'staticBytes':size}
   data={**ctx,'kind':'browser-build-fragment','products':{'browser-static':product},'browserRuntime':runtime};fragment.write_text(json.dumps(data));self.assertEqual(b.verify_fragment(fragment,archive,ctx),product)
   for key,value in [('chromiumVersion','158.0.8127.0'),('playwrightVersion','1.65.0'),('chromiumRevision','1250'),('staticTreeSha256','f'*64),('webLockSha256','4'*64),('nodeVersion','v22.1.1'),('fileCount',999),('staticBytes',999)]:
    row=copy.deepcopy(data);row['browserRuntime'][key]=value;fragment.write_text(json.dumps(row))
    with self.assertRaises(g.GateError,msg=key):b.verify_fragment(fragment,archive,ctx)
   for key,value in [('runId',18),('runAttempt',2),('productSha','4'*40),('evidenceClass','local-browser-diagnostic')]:
    row=copy.deepcopy(data);row[key]=value;fragment.write_text(json.dumps(row))
    with self.assertRaises(g.GateError,msg=key):b.verify_fragment(fragment,archive,ctx)
   row=copy.deepcopy(data);row['products']['browser-static']['sha256']='f'*64;fragment.write_text(json.dumps(row))
   with self.assertRaises(g.GateError):b.verify_fragment(fragment,archive,ctx)
 def test_secret_env_not_inherited(self):
  keys={'VITE_SECRET','GITHUB_TOKEN','AWS_SECRET_ACCESS_KEY','NODE_AUTH_TOKEN'};old={k:os.environ.get(k) for k in keys}
  try:
   for k in keys:os.environ[k]='private-synthetic-test'
   self.assertTrue(keys.isdisjoint(b.clean_web_env()))
  finally:
   for k,v in old.items():
    if v is None:os.environ.pop(k,None)
    else:os.environ[k]=v
if __name__=='__main__':unittest.main(verbosity=2)
