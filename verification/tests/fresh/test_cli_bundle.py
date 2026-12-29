"""Synthetic source-only boundary controls; no real release artifact or private CI claim."""
import pathlib,sys,tempfile,unittest,os
P=pathlib.Path;ROOT=P(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'Capture/Clients'));sys.path.insert(0,str(ROOT/'fresh'))
from cli_bundle import inspect,digest,marker
import gate as g
class CliBundle(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=P(self.tmp.name).resolve();self.repo=self.root/'repo';self.cli=self.repo/'cli';self.cli.mkdir(parents=True)
  self.helper=self.root/'helper';self.helper.mkdir();(self.helper/'bin').mkdir();sdk=self.helper/'node_modules/@modelcontextprotocol/client';sdk.mkdir(parents=True)
  for n,b in [('client.mjs','fixture source'),('package.json','{}'),('package-lock.json','{"lock":true}')]:
   (self.cli/n).write_text(b);(self.helper/n).write_text(b)
  self.node=self.helper/'bin/node';self.node.write_text('#!/bin/sh\nprintf "v24.24.0\\n"\n');self.node.chmod(0o700)
  (sdk/'package.json').write_text('{"version":"2.6.0"}')
  for p in (self.helper,*self.helper.rglob('*')):p.chmod(0o700 if p.is_dir() or p==self.node else 0o600)
  self.node_sha=digest(self.node)
 def tearDown(self):self.tmp.cleanup()
 def verified(self):return inspect(self.repo,self.helper,True,self.node_sha)
 def test_exact_unit_fixture_marker_and_recheck(self):
  a=self.verified();self.assertEqual(a,self.verified());g.verify_cli_release_marker('prefix'+marker(a))
  g.verify_cli_release_marker('prefix'+marker(a)+'; verified native libpq SHA256='+'3'*64+'; libpqVersion=190000')
  (self.helper/'node_modules/changed').write_text('mutation');self.assertNotEqual(a,self.verified())
 def test_missing_node_pin(self):
  with self.assertRaises(AssertionError):inspect(self.repo,self.helper,True,None)
 def test_wrong_node_pin(self):
  with self.assertRaises(AssertionError):inspect(self.repo,self.helper,True,'0'*64)
 def test_wrong_source_helper(self):
  (self.helper/'client.mjs').write_text('not reviewed source')
  with self.assertRaises(AssertionError):self.verified()
 def test_wrong_installed_lock(self):
  (self.helper/'package-lock.json').write_text('wrong lock')
  with self.assertRaises(AssertionError):self.verified()
 def test_manual_diagnostic_never_release(self):
  (self.helper/'package-lock.json').unlink();a=inspect(self.repo,self.helper)
  self.assertEqual(marker(a),'')
  with self.assertRaises(AssertionError):self.verified()
  with self.assertRaises(g.GateError):g.verify_cli_release_marker('diagnostic')
 def test_symlink(self):
  (self.helper/'node_modules/link').symlink_to(self.cli/'client.mjs')
  with self.assertRaises(AssertionError):self.verified()
 def test_unsafe_write_mode(self):
  (self.helper/'client.mjs').chmod(0o666)
  with self.assertRaises(AssertionError):self.verified()
 def test_reject_incomplete_or_duplicate_marker(self):
  m=marker(self.verified())
  for bad in [m.replace('release','diagnostic'),m.replace('Node binary SHA256=','wrong='), m+' trailing',m+m]:
   with self.assertRaises(g.GateError):g.verify_cli_release_marker(bad)
if __name__=='__main__':unittest.main()
