#!/usr/bin/env python3
"""Synthetic negative controls only; no forged provider or release result."""
import os,pathlib,subprocess,sys,unittest
from unittest.mock import patch,Mock
P=pathlib.Path;ROOT=P(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'verification/fresh'))
import gate as g
import producer_common as c
import browser_static as b
import private_partial_join as j
import native_challenge_producer as n
import oci_inputs as oi

class PrivateProducerTests(unittest.TestCase):
 def ctx(self):
  return {'schemaVersion':2,'productSha':'a'*40,'verificationSha':'a'*40,'checkoutSha':'a'*40,'repository':'ogdakke/plasma','status':'pass','contracts':{},'pins':{},'toolchain':{},'runId':123,'runAttempt':1,'runnerRepository':g.PRIVATE_REPOSITORY,'runnerRepositoryId':1516849799,'runnerSha':'b'*40,'runnerWorkflowPath':g.PRIVATE_WORKFLOW,'fixtureScope':g.PRIVATE_SCOPE}
 def test_no_silent_public_context(self):
  with patch.dict(os.environ,{'GITHUB_REPOSITORY':g.PRIVATE_REPOSITORY},clear=True):
   self.assertTrue(c.is_private_runner())
   with self.assertRaises(g.GateError):c.private_context(ROOT,'a'*40)
 def test_explicit_private_context_rechecks_visibility(self):
  ctx=self.ctx();verifier=Mock()
  with patch('private_context.context',return_value=(ROOT,ctx,verifier)):
   self.assertEqual(c.private_context(ROOT,'a'*40),(ROOT,ctx));verifier.verify_private_repo.assert_called_once()
 def test_context_mix_rejected(self):
  ctx=self.ctx();new=dict(ctx,runnerSha='c'*40)
  with patch.object(c,'private_context',return_value=(ROOT,new)),self.assertRaises(g.GateError):c.trust_for_context(ROOT,ctx)
 def test_distinct_source_and_runner(self):
  ctx=self.ctx()
  with patch.object(c,'private_context',return_value=(ROOT,ctx)):
   trust=c.trust_for_context(ROOT,ctx);self.assertEqual(trust['candidate'],'a'*40);self.assertEqual(trust['runnerSha'],'b'*40);self.assertEqual(trust['schemaVersion'],2)
 def test_direct_needs_name_and_digest(self):
  with patch.dict(os.environ,{'PROOF_ID':'3','PROOF_ARCHIVE':'sha256:'+'1'*64,'PROOF_MANIFEST':'2'*64},clear=True):
   desc=j.descriptor(self.ctx(),'proof','fresh-proof','PROOF');self.assertEqual(desc['name'],'plasma-private-fresh-proof-'+'a'*40+'-123-1');self.assertEqual(desc['artifactId'],3)
 def test_bad_needs_descriptor(self):
  with patch.dict(os.environ,{'PROOF_ID':'0','PROOF_ARCHIVE':'sha256:'+'1'*64,'PROOF_MANIFEST':'2'*64},clear=True),self.assertRaises(g.GateError):j.descriptor(self.ctx(),'proof','fresh-proof','PROOF')
 def test_private_browser_context_no_downgrade(self):
  with patch.dict(os.environ,{'GITHUB_REPOSITORY':g.PRIVATE_REPOSITORY},clear=True),patch.object(c,'private_context',return_value=(ROOT,self.ctx())) as p:
   sha=g.git(ROOT,'rev-parse','HEAD');self.assertEqual(b.context(ROOT,sha,False)[1]['schemaVersion'],2);p.assert_called_once_with(ROOT,sha)
 def test_private_native_candidate_and_common(self):
  ctx=self.ctx();trust={'schemaVersion':2,'candidate':ctx['productSha'],'repository':ctx['repository'],'runId':ctx['runId'],'runAttempt':ctx['runAttempt'],**{k:ctx[k] for k in g.PRIVATE_FIELDS},'artifacts':{}}
  with patch.dict(os.environ,{'GITHUB_REPOSITORY':g.PRIVATE_REPOSITORY,'PLASMA_SOURCE_SHA':ctx['productSha'],'GITHUB_SHA':ctx['runnerSha']},clear=True),patch('private_context.derive',return_value=dict(trust)):
   derived=n.candidate();self.assertEqual(derived['candidate'],ctx['productSha']);self.assertEqual(derived['runnerSha'],ctx['runnerSha']);self.assertNotIn('artifacts',derived)
   row=n.common(ROOT,'build',derived);self.assertEqual(row['schemaVersion'],2);self.assertEqual(row['productSha'],ctx['productSha']);self.assertEqual(row['runnerSha'],ctx['runnerSha'])
 def test_native_fragment_and_verifier_no_public_downgrade(self):
  ctx=self.ctx();trust={'schemaVersion':2,'candidate':ctx['productSha'],'repository':ctx['repository'],'runId':ctx['runId'],'runAttempt':ctx['runAttempt'],**{k:ctx[k] for k in g.PRIVATE_FIELDS}}
  with patch.object(g,'PrivateGitHubRun') as private,patch.object(g,'GitHubRun') as public:
   n.verifier_for(trust);private.assert_called_once_with(dict(trust,artifacts={}));public.assert_not_called()
  self.assertEqual(n.fragment_name(trust,'oci-products','plasma-oci-products'),'plasma-private-fresh-oci-products-'+'a'*40+'-123-1')
 def test_private_oci_metadata_uses_source_not_runner(self):
  ctx=self.ctx();trust={'schemaVersion':2,'candidate':ctx['productSha'],'repository':ctx['repository'],'runId':ctx['runId'],'runAttempt':ctx['runAttempt'],**{k:ctx[k] for k in g.PRIVATE_FIELDS},'artifacts':{}}
  env={'GITHUB_REPOSITORY':g.PRIVATE_REPOSITORY,'GITHUB_RUN_ID':'123','GITHUB_RUN_ATTEMPT':'1','ROOT_ID':'3','ROOT_ARCHIVE':'sha256:'+'1'*64,'BROWSER_ID':'4','BROWSER_ARCHIVE':'2'*64}
  with patch.object(g,'check_checkout'),patch.object(g,'check_private_source'),patch('private_context.derive',return_value=trust),patch.object(g,'PrivateGitHubRun') as private,patch.object(g,'GitHubRun') as public:
   oi.verify(ROOT,ctx['productSha'],env);private.assert_called_once_with(trust);public.assert_not_called()
   seen=[c.args[0]['name'] for c in private.return_value.verify.call_args_list];self.assertEqual(seen,['plasma-private-fresh-root-'+'a'*40+'-123-1','plasma-private-fresh-browser-products-'+'a'*40+'-123-1'])
if __name__=='__main__':unittest.main()
