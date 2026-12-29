#!/usr/bin/env python3
"""Synthetic boundary controls for the genuine fresh proof and build wrappers.
They do not construct release manifests or claim actual producer evidence.
"""
import json,os,pathlib,subprocess,sys,tempfile,unittest
from unittest.mock import patch
P=pathlib.Path;ROOT=P(__file__).resolve().parents[2];FRESH=ROOT/'fresh';sys.path.insert(0,str(FRESH))
import gate as g
import proof,pack_oracles,producer_common as c
MARK='Verification quick checks pass (model evidence; native adapter replay checked separately; release gates open)'
COUNT='7/7 independent v3 binding/negative witness controls passed (MODEL ONLY)'
class ProducerTests(unittest.TestCase):
 def test_model_count_actual_line(self):self.assertEqual(proof.challenge_count(COUNT+'\n'+MARK+'\n'),7)
 def test_model_count_missing_or_ambiguous(self):
  for s in (MARK,COUNT,COUNT+'\n'+COUNT+'\n'+MARK,COUNT.replace('7/7','6/7')+'\n'+MARK,COUNT.replace('7/7','0/0')+'\n'+MARK,COUNT+'\n'+MARK+'\nmore'):
   with self.subTest(s=s),self.assertRaises(g.GateError):proof.challenge_count(s)
 def test_dynamic_oracle_targets(self):
  with tempfile.TemporaryDirectory() as d:
   root=P(d);v=root/'verification';(v/'fresh').mkdir(parents=True)
   (v/'fresh/policy.json').write_text(json.dumps({'requiredBuildProducts':{'x':'lean-oracle','y':'native-release','next':'lean-oracle'}}))
   p=v/'lakefile.toml';p.write_text('[[lean_exe]]\nname="x"\n[[lean_exe]]\nname="next"\n')
   self.assertEqual(pack_oracles.targets(root),['next','x'])
   p.write_text('[[lean_exe]]\nname="x"\n')
   with self.assertRaises(g.GateError):pack_oracles.targets(root)
   p.write_text('[[lean_exe]]\nname="x"\n[[lean_exe]]\nname="next"\n[[lean_exe]]\nname="next"\n')
   with self.assertRaises(g.GateError):pack_oracles.targets(root)
 def test_no_secret_environment(self):
  with patch.dict(os.environ,{'GITHUB_TOKEN':'synthetic-test-secret','BOARD_AUTH_SESSION_KEY':'synthetic-test-secret','PATH':'/usr/bin'},clear=True):
   self.assertEqual(c.env(),{'PATH':'/usr/bin','PYTHONDONTWRITEBYTECODE':'1'})
 def test_checkout_path_output_rejected(self):
  with self.assertRaises(g.GateError):c.outside(ROOT.parent,ROOT/'forbidden-output')
 def test_output_symlink_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   target=P(d)/'elsewhere';target.mkdir();symlink=P(d)/'link';symlink.symlink_to(target,target_is_directory=True)
   with self.assertRaises(g.GateError):c.outside(ROOT.parent,symlink)
 def test_no_local_release_producers(self):
  with tempfile.TemporaryDirectory() as d:
   root=P(d);sha=g.git(ROOT.parent,'rev-parse','HEAD')
   for name in ('proof.py','pack_oracles.py'):
    dest=root/name
    p=subprocess.run([sys.executable,str(FRESH/name),'--checkout',str(ROOT.parent),'--candidate',sha,'--out',str(dest)],env=c.env(),capture_output=True,timeout=20)
    self.assertNotEqual(p.returncode,0);self.assertFalse(dest.exists())
    self.assertIn(b'not exact main CI context',p.stderr)
if __name__=='__main__':unittest.main(verbosity=2)
