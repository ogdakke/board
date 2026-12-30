"""Authored producer provenance controls. Mock provider calls, never create
a real CI identity or claim fresh capture. Actual private preflight is external."""
import hashlib,json,os,pathlib,sys,tempfile,unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'Capture/Clients'))
import release_build as r
P=pathlib.Path
S='1'*40;PRIVATE_P='2'*40
class Verifier:
 def __init__(self):self.direct=[];self.visibility=0
 def verify(self,t):self.direct.append(t.copy())
 def verify_private_repo(self):self.visibility+=1
class Gate(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.root=P(self.temp.name);self.repo=self.root/'source';self.repo.mkdir();self.build=self.root/'build';self.build.mkdir()
  self.ctx={'schemaVersion':2,'productSha':S,'verificationSha':S,'checkoutSha':S,'repository':'ogdakke/plasma','runId':7,'runAttempt':1,'runnerRepository':'ogdakke/plasma-verification','runnerRepositoryId':42,'runnerSha':PRIVATE_P,'runnerWorkflowPath':'.github/workflows/plasma-verification.yml','fixtureScope':'synthetic-only','contracts':{'C2':'b'*64},'pins':{'policy':'c'*64},'toolchain':{'lean':'pin'},'status':'pass'}
  self.ver=Verifier();self.bin=self.build/'board';self.bin.write_bytes(b'actual fixture placeholder, no release claim')
  self.record={**self.ctx,'kind':'build','jobName':'fresh-build','products':{'native-release':{'kind':'native-release','path':'board','sha256':r.g.digest(self.bin)}}}
  self.runtime=self.build/'libpq.so.5';self.runtime.write_bytes(b'authored synthetic runtime, not actual libpq');self.record['products']['native-expiry-fixture-runtime']={'kind':'native-fixture-runtime','path':'libpq.so.5','sha256':r.g.digest(self.runtime),'libpqVersion':190000}
  self.manifest=self.build/'manifest.json';self.trust=self.root/'direct-needs.json'
  self.meta={'jobName':'fresh-build','artifactId':19,'name':f'plasma-private-fresh-build-{S}-7-1','archiveSha256':'a'*64,'manifestSha256':''}
  self.write()
  self.env={'GITHUB_REPOSITORY':'ogdakke/plasma-verification','GITHUB_SHA':PRIVATE_P,'GITHUB_TOKEN':'synthetic-placeholder-do-not-inherit','AWS_SECRET_ACCESS_KEY':'fixture','PYTHONPATH':'fixture','BOARD_LOCAL_CREDENTIAL':'fixture','PATH':os.environ.get('PATH','/usr/bin:/bin'),'LD_LIBRARY_PATH':'/tmp/fixture-lib','PLAYWRIGHT_BROWSERS_PATH':'/tmp/fixture-browser'}
  self.p1=patch.object(r,'ROOT',self.repo);self.p1.start();self.addCleanup(self.p1.stop)
  self.p2=patch.object(r.pc,'context',return_value=(self.repo,self.ctx,self.ver));self.p2.start();self.addCleanup(self.p2.stop)
 def write(self):
  self.manifest.write_text(json.dumps(self.record))
  self.meta['manifestSha256']=r.g.digest(self.manifest);self.trust.write_text(json.dumps(self.meta))
 def load(self,trust=True,env=None):
  with patch.dict(os.environ,self.env if env is None else env,clear=True):
   rc=r.load(self.repo,S,self.build,self.trust if trust else None)
   self.after=dict(os.environ)
   return rc
 def rejected(self):
  with self.assertRaises((r.g.GateError,KeyError,ValueError,TypeError,OSError)):self.load()
 def test_success_and_sanitized_child_env(self):
  rc=self.load();self.assertEqual(self.ver.direct,[self.meta]);self.assertEqual(self.ver.visibility,1)
  self.assertEqual(rc.product('native-release','native-release')[1],self.bin)
  self.bind(rc)
  out=rc.finish([{'id':'synthetic-control'}]);self.assertEqual(self.ver.visibility,2)
  self.assertEqual(out['productSha'],S);self.assertEqual(out['runnerSha'],PRIVATE_P);self.assertEqual(out['kind'],'f14')
  for k in ('GITHUB_TOKEN','AWS_SECRET_ACCESS_KEY','PYTHONPATH','BOARD_LOCAL_CREDENTIAL','GITHUB_SHA'):self.assertNotIn(k,self.after)
  self.assertEqual(self.after['LD_LIBRARY_PATH'],'/tmp/fixture-lib')
 def bind(self,rc,mode='ok'):
  def ldd(*a,**kw):
   from types import SimpleNamespace
   path=P(rc.runtime_dir.name)/'libpq.so.5';return SimpleNamespace(returncode=0,stdout='libpq.so.5 => '+(str(path) if mode=='ok' else '/tmp/unverified/libpq.so.5')+' (address)\n')
  with patch.dict(os.environ,{},clear=True),patch.object(r.ctypes,'CDLL') as cd,patch.object(r.subprocess,'run',side_effect=ldd):
   cd.return_value.PQlibVersion.return_value=190000
   result=rc.bind_native_runtime(self.bin,self.root)
   self.addCleanup(rc.runtime_dir.cleanup)
   return result
 def test_private_runtime_relation_and_wrong_loader(self):
  rc=self.load();relation=self.bind(rc);self.assertEqual(relation,[{'artifact':'native-expiry-fixture-runtime','sha256':r.g.digest(self.runtime)}])
  rc2=self.load()
  with self.assertRaises(r.g.GateError):self.bind(rc2,mode='wrong')
  self.addCleanup(rc2.runtime_dir.cleanup)
 def test_private_final_requires_runtime(self):
  rc=self.load()
  with self.assertRaises(r.g.GateError):rc.finish([])
 def test_missing_direct_needs(self):
  with self.assertRaises(r.g.GateError):self.load(trust=False)
 def test_mixed_context_v1_private(self):
  self.record['schemaVersion']=1;self.write();self.rejected()
 def test_private_P_is_not_source_S(self):
  self.record['checkoutSha']=PRIVATE_P;self.write();self.rejected()
 def test_runner_id_substitution(self):
  self.record['runnerRepositoryId']=99;self.write();self.rejected()
 def test_wrong_attempt(self):
  self.record['runAttempt']=2;self.write();self.rejected()
 def test_manifest_digest(self):
  self.manifest.write_bytes(self.manifest.read_bytes()+b' ');self.rejected()
 def test_wrong_artifact_name(self):
  self.meta['name']='public-build';self.write();self.rejected()
 def test_wrong_manifest_kind(self):
  self.record['kind']='proof';self.write();self.rejected()
 def test_metadata_symlink(self):
  target=self.root/'direct-copy';self.trust.rename(target);self.trust.symlink_to(target);self.rejected()
 def test_provider_rejection(self):
  with patch.object(self.ver,'verify',side_effect=r.g.GateError('metadata unavailable')):self.rejected()
 def test_wrong_product_kind_or_changed_bytes(self):
  rc=self.load()
  with self.assertRaises(r.g.GateError):rc.product('native-release','lean-oracle')
  self.bin.write_bytes(b'changed')
  with self.assertRaises(r.g.GateError):rc.product('native-release','native-release')
 def test_relative_loader_path_rejected(self):
  self.env['LD_LIBRARY_PATH']='relative'
  self.rejected()
 def test_private_preupload_fail_closed(self):
  rc=self.load();self.bind(rc)
  with patch.object(self.ver,'verify_private_repo',side_effect=r.g.GateError('visibility changed')):
   with self.assertRaises(r.g.GateError):rc.finish([])
 def test_gate_private_runtime_relation_and_marker(self):
  ctx={'schemaVersion':2};ident='native-expiry-fixture-runtime';hash_='a'*64
  row={'kind':'native-fixture-runtime','sha256':hash_,'libpqVersion':190000}
  products={ident:(row,P('/not-read'))}
  base='actual fixture marker';suffix=f'; verified native libpq SHA256={hash_}; libpqVersion=190000'
  for client,required in [('http',{ident}),('mcp-http',{ident}),('mcp-stdio',{ident}),('browser',{ident,'browser-static'})]:
   c={'client':client,'traceToolchain':base+suffix}
   self.assertEqual(r.g.check_f14_runtime_relation(c,ctx,products,required),base)
   for names in (required-{ident},required|{'unrelated'}):
    with self.assertRaises(r.g.GateError):r.g.check_f14_runtime_relation(c,ctx,products,names)
   for bad in (base,base+suffix+'x',base+suffix+suffix,base+suffix.replace(hash_,'b'*64),base+suffix.replace('190000','190001')):
    with self.assertRaises(r.g.GateError):r.g.check_f14_runtime_relation({**c,'traceToolchain':bad},ctx,products,required)
  self.assertEqual(r.g.check_f14_runtime_relation({'client':'browser','traceToolchain':base},{'schemaVersion':1},products,{'browser-static'}),base)
 def test_full_private_browser_capture_boundary(self):
  import io,tarfile
  archive=self.build/'browser.tar'
  with tarfile.open(archive,'w') as t:
   data=b'authored fixture page, not real browser data';entry=tarfile.TarInfo('index.html');entry.size=len(data);t.addfile(entry,io.BytesIO(data))
  trace=self.build/'trace.jsonl';trace.write_bytes(b'authored placeholder; raw grammar mocked in this unit test')
  ident='native-expiry-fixture-runtime';h='a'*64;browser_sha=r.g.digest(archive);bin_sha=r.g.digest(self.bin)
  products={ident:({'kind':'native-fixture-runtime','sha256':h,'libpqVersion':190000},self.runtime),
            'browser-static':({'kind':'browser-static','sha256':browser_sha},archive),
            'native-release':({'kind':'native-release','sha256':bin_sha},self.bin)}
  req={'captureJob':'f14','scenario':'message-roundtrip','adapter':'sqlite-browser-release','adapterVersion':'2','backend':'sqlite','storage':'local','client':'browser','layer':'clientCapture','artifact':'native-release'}
  marker='Blood 0.0.26 supplied immutable native artifact; actual Playwright Chromium browser; signed synthetic A2 Google transport; SQLite/local; no production clock override; message-roundtrip v2 per-operation independent DB readback; browser static tree SHA256='+r.g.browser_static_tree_sha(archive)+'; browser artifact mode=release; Chromium 161.0.8219.4; Playwright 1.66.1'
  suffix=f'; verified native libpq SHA256={h}; libpqVersion=190000'
  c={**{k:v for k,v in req.items() if k!='captureJob'},'id':'f14.sqlite.browser.message-roundtrip','artifactSha256':bin_sha,'traceRunId':'authored-fixture','traceToolchain':marker+suffix,'trace':trace.name,'traceSha256':r.g.digest(trace),'recordCount':1,'evidenceClass':'release-artifact','status':'captured','command':'authored-boundary-test','relatedArtifacts':[{'artifact':ident,'sha256':h},{'artifact':'browser-static','sha256':browser_sha}]}
  # Full outer relation/marker/static tar path; no fake trace acceptance claim.
  with patch.object(r.g,'trace_headers',return_value={'authoredMock':1}):
   m=r.g.Manifest('f14',self.build,{},{});trust={'schemaVersion':2}
   self.assertEqual(r.g.check_capture(m,c,req,trust,{},products)[0],trace)
   for substitute in ({**c,'traceToolchain':marker},{**c,'relatedArtifacts':c['relatedArtifacts'][1:]},{**c,'relatedArtifacts':[{'artifact':ident,'sha256':'b'*64},c['relatedArtifacts'][1]]},{**c,'traceToolchain':marker.replace('161.0.8219.4','158.0.1')+suffix}):
    with self.assertRaises(r.g.GateError):r.g.check_capture(m,substitute,req,trust,{},products)
   c3={**c,'adapterVersion':'3'};req3={**req,'adapterVersion':'3'}
   self.assertEqual(r.g.check_capture(m,c3,req3,trust,{},products)[0],trace)
   with self.assertRaises(r.g.GateError):r.g.check_capture(m,{**c3,'traceToolchain':marker.replace('161.0.8219.4','158.0.1')+suffix},req3,trust,{},products)
   wire='; channel-create-wire=201-created-true-v4'
   req4={**req,'adapterVersion':'4'};c4={**c,'adapterVersion':'4','traceToolchain':marker+wire+suffix}
   self.assertEqual(r.g.check_capture(m,c4,req4,trust,{},products)[0],trace)
   for bad in (marker+suffix,marker+wire+wire+suffix,marker+wire+'x'+suffix,marker.replace('161.0.8219.4','158.0.1')+wire+suffix):
    with self.assertRaises(r.g.GateError):r.g.check_capture(m,{**c4,'traceToolchain':bad},req4,trust,{},products)
   with self.assertRaises(r.g.GateError):r.g.check_capture(m,{**c3,'traceToolchain':marker+wire+suffix},req3,trust,{},products)
   old={**c,'traceToolchain':marker,'relatedArtifacts':c['relatedArtifacts'][1:]}
   self.assertEqual(r.g.check_capture(m,old,req,{'schemaVersion':1},{},products)[0],trace)
 def test_v8_projection_gate_requires_actual_format_for_every_snapshot(self):
  markers={'sqlite':'cfbd2ce2aa31428ab43e55f7820a6acedeabf2fe5f1a0a258a73adf63b35a7de',
           'postgres':'448818bbd5c6ff77fbd24fc64f0065d96eb6366dedabea9e4b651cea4e02b208'}
  for backend,marker in markers.items():
   row={'message':1,'channel':1,'projectionFormat':'unicode17-ecmascript-literal-v1','textLower':'literal · result','updatedMs':123,'mentionCount':0}
   current={'migrations':[[8,backend,marker]],'searchProjection':[row]}
   r.g.check_f14_v8_snapshot(current,backend)
   r.g.check_f14_v8_snapshot({**current,'searchProjection':[]},backend)
   for bad in ({**current,'migrations':[]},{**current,'migrations':[[8,backend,'0'*64]]},{**current,'migrations':[[8,backend,marker],[8,backend,marker]]},{**current,'searchProjection':[{'message':1,'channel':1,'terms':'legacy','updatedMs':123}]},{**current,'searchProjection':[{**row,'projectionFormat':'legacy'}]}):
    with self.assertRaises(r.g.GateError):r.g.check_f14_v8_snapshot(bad,backend)
 def test_native_runtime_marker_after_exact_loader(self):
  rc=self.load();self.bind(rc)
  self.assertEqual(rc.runtime_marker(),f'; verified native libpq SHA256={r.g.digest(self.runtime)}; libpqVersion=190000')
 def test_browser_and_task_marker_grammar(self):
  import importlib.util
  vr=ROOT
  sys.path.insert(0,str(vr/'Replay'))
  import browser_message_roundtrip as browser
  import task_lifecycle as task
  import browser_uncertain_refresh as uncertain
  def fixture_module(name):
   spec=importlib.util.spec_from_file_location('fixture_'+name,vr/'tests/f14-message'/f'{name}.py')
   mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
  browser_fixture=fixture_module('browser');task_fixture=fixture_module('task_lifecycle');uncertain_fixture=fixture_module('browser_uncertain')
  suffix='; verified native libpq SHA256='+'a'*64+'; libpqVersion=190000'
  path=self.root/'symbolic.jsonl'
  def write(rows,bad=False):
   for r0 in rows:r0['header']['toolchain']+=suffix if not bad else suffix+'x'
   path.write_text(''.join(json.dumps(x)+'\n' for x in rows))
  for scenario in ('message-roundtrip','restart-readback'):
   write(browser_fixture.fixture('sqlite',scenario));browser.load_trace(path,'f14.sqlite.browser.'+scenario)
   write(browser_fixture.fixture('sqlite',scenario),True)
   with self.assertRaises(browser.Rejected):browser.load_trace(path,'f14.sqlite.browser.'+scenario)
  write(task_fixture.fixture('sqlite',browser=True));task.load(path,'sqlite',browser=True)
  write(task_fixture.fixture('sqlite',browser=True),True)
  with self.assertRaises(task.Rejected):task.load(path,'sqlite',browser=True)
  write(uncertain_fixture.fixture('sqlite'));uncertain.load_trace(path,'f14.sqlite.browser.uncertain-refresh')
  write(uncertain_fixture.fixture('sqlite'),True)
  with self.assertRaises(uncertain.Rejected):uncertain.load_trace(path,'f14.sqlite.browser.uncertain-refresh')
 def test_public_v1_still_distinct(self):
  public={k:v for k,v in self.ctx.items() if k not in r.g.PRIVATE_FIELDS};public['schemaVersion']=1
  self.record={**public,'kind':'build','jobName':'fresh-build','products':self.record['products']};self.write()
  env={'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':'ogdakke/plasma','GITHUB_SHA':S,'GITHUB_REF':'refs/heads/main','GITHUB_RUN_ID':'7','GITHUB_RUN_ATTEMPT':'1','PATH':'/usr/bin:/bin'}
  with patch.object(r.g,'check_checkout'),patch.object(r.g,'pins_for',return_value=(public['contracts'],public['pins'],public['toolchain'])):
   rc=self.load(trust=False,env=env);out=rc.finish([])
   self.assertEqual(out['schemaVersion'],1)
   self.assertFalse(r.g.PRIVATE_FIELDS & set(out))
   self.record['schemaVersion']=2;self.write()
   with self.assertRaises(r.g.GateError):self.load(trust=False,env=env)
if __name__=='__main__':unittest.main()
