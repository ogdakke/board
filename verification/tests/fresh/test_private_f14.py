#!/usr/bin/env python3
"""Synthetic orchestration boundary controls only; no actual capture claim."""
import os,pathlib,sys,tempfile,unittest
from types import SimpleNamespace
from unittest.mock import patch,Mock
P=pathlib.Path;ROOT=P(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT/'verification/fresh'))
import gate as g
import private_f14 as f

class Controls(unittest.TestCase):
 def test_only_reviewed_f14_cases_selected(self):
  p={'requiredCaptures':{'a':{'captureJob':'f14','handler':{}},'b':{'captureJob':'f14','handler':None},'c':{'captureJob':'f13','handler':{}}}}
  self.assertEqual(set(f.selected(p)),{'a'})
 def test_explicit_mappings_and_unknown_client(self):
  for client,scenario,expected in [('http','task-lifecycle','task_capture.py'),('browser','message-roundtrip','capture.py'),('mcp-http','message-roundtrip','mcp_message_capture.py'),('stdio','message-roundtrip','stdio_message_capture.py'),('cli','message-roundtrip','cli_message_capture.py'),('cli','restart-readback','cli_message_capture.py'),('cli','task-lifecycle','cli_task_capture.py')]:
   self.assertEqual(f.script_for({'client':client,'scenario':scenario})[0],expected)
  with self.assertRaises(g.GateError):f.script_for({'client':'unknown','scenario':'message-roundtrip'})
 def test_cli_selected_requires_external_reviewed_bundle_and_node_sha(self):
  with tempfile.TemporaryDirectory() as d:
   tmp=P(d);scratch=tmp/'scratch';scratch.mkdir();policy={'requiredCaptures':{'cli':{'captureJob':'f14','handler':{},'client':'cli'}}}
   for bundle,sha in ((None,None),(ROOT,'a'*64),(scratch,'bad')):
    with self.subTest(bundle=bundle,sha=sha),patch.object(f,'load_build',return_value=(SimpleNamespace(trusted={}),{},policy,{})),self.assertRaises(g.GateError):
     f.capture(ROOT,{},Mock(),tmp/'build',tmp/'out',scratch,tmp/'venv',tmp/'pg',tmp/'sdk',bundle,sha)
   self.assertFalse((tmp/'out').exists())
 def test_wrapper_only_metadata_env(self):
  with patch.dict(os.environ,{'PATH':'/usr/bin','GITHUB_TOKEN':'synthetic-test-token','GITHUB_SHA':'b'*40,'AWS_SECRET_ACCESS_KEY':'fixture-denied','BOARD_AUTH_SESSION_KEY':'fixture-denied','PLASMA_SOURCE_SHA':'a'*40},clear=True):
   e=f.environment();self.assertEqual(e['GITHUB_TOKEN'],'synthetic-test-token');self.assertEqual(e['PLASMA_SOURCE_SHA'],'a'*40);self.assertNotIn('AWS_SECRET_ACCESS_KEY',e);self.assertNotIn('BOARD_AUTH_SESSION_KEY',e)
 def test_only_trace_and_manifest_copy(self):
  with tempfile.TemporaryDirectory() as d:
   tmp=P(d);scratch=tmp/'scratch';scratch.mkdir();out=tmp/'out';trace=tmp/'actual.synthetic.jsonl';trace.write_text('fixture\n');(tmp/'fixture-private.db').write_text('must not copy');(tmp/'debug.log').write_text('must not copy')
   ctx={'schemaVersion':2,'productSha':'a'*40};policy={'requiredCaptures':{'f14.one':{'captureJob':'f14','handler':{},'client':'http'}}};row={'traceRunId':'run-1','traceSha256':g.digest(trace),'trace':'old.jsonl','id':'f14.one'}
   with patch.object(f,'load_build',return_value=(SimpleNamespace(trusted={}),{},policy,{})),patch.object(f,'capture_one',return_value=(row,trace)),patch.object(g,'check_private_source'):
    verifier=Mock();f.capture(ROOT,ctx,verifier,tmp/'build',out,scratch,tmp/'venv',tmp/'pg',tmp/'sdk');self.assertEqual({p.name for p in out.iterdir()},{'manifest.json','f14.one.jsonl'});self.assertEqual(g.digest(out/'f14.one.jsonl'),row['traceSha256']);verifier.verify_private_repo.assert_called_once()
 def test_duplicate_run_refused(self):
  with tempfile.TemporaryDirectory() as d:
   tmp=P(d);scratch=tmp/'scratch';scratch.mkdir();trace=tmp/'trace';trace.write_text('fixture\n')
   ctx={'schemaVersion':2,'productSha':'a'*40};policy={'requiredCaptures':{i:{'captureJob':'f14','handler':{},'client':'http'} for i in ('a','b')}};row={'traceRunId':'same-run','traceSha256':g.digest(trace),'trace':'old.jsonl'}
   with patch.object(f,'load_build',return_value=(SimpleNamespace(trusted={}),{},policy,{})),patch.object(f,'capture_one',return_value=(row,trace)),patch.object(g,'check_private_source'),self.assertRaises(g.GateError):
    f.capture(ROOT,ctx,Mock(),tmp/'build',tmp/'out',scratch,tmp/'venv',tmp/'pg',tmp/'sdk')
   self.assertFalse((tmp/'out/manifest.json').exists())
 def test_bounds_derived_observed_intervals(self):
  with tempfile.TemporaryDirectory() as d:
   p=P(d)/'trace';p.write_text('{"decisionTime":null}\n{"decisionTime":{"lower":5,"upper":7}}\n{"decisionTime":{"lower":9,"upper":10}}\n')
   row=f.bounds_for(p,{'invocation':1,'response':1,'durableReadback':1});self.assertEqual(row['recordCount'],3);self.assertEqual(row['decisionIntervalsObserved'],2);self.assertEqual((row['decisionIntervalLower'],row['decisionIntervalUpper']),(5,10))
if __name__=='__main__':unittest.main()
