#!/usr/bin/env python3
"""Distinct authored browser restart-before-key-retry controls. Optional real
independent local diagnostic inputs are tested privately, never persisted here."""
import argparse,copy,importlib.util,json,pathlib,subprocess,sys,tempfile
P=pathlib.Path;ROOT=P(__file__).resolve().parents[2];HANDLER=ROOT/'Replay/browser_message_roundtrip.py'
S='f14.sqlite.browser.restart-readback';G='f14.postgres.browser.restart-readback';MS='f14.sqlite.browser.message-roundtrip';MG='f14.postgres.browser.message-roundtrip'
spec=importlib.util.spec_from_file_location('browser_controls',P(__file__).with_name('browser.py'));base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
def main():
 p=argparse.ArgumentParser();p.add_argument('--oracle',required=True,type=P);p.add_argument('--actual-sqlite',type=P);p.add_argument('--actual-pg',type=P);p.add_argument('--actual-message-sqlite',type=P);p.add_argument('--actual-message-pg',type=P);a=p.parse_args();assert all((a.actual_sqlite,a.actual_pg,a.actual_message_sqlite,a.actual_message_pg)) or not any((a.actual_sqlite,a.actual_pg,a.actual_message_sqlite,a.actual_message_pg));count=[]
 with tempfile.TemporaryDirectory() as d:
  root=P(d);rows=base.fixture('sqlite','restart-readback');pgrows=base.fixture('postgres','restart-readback')
  def write(path,rs):path.write_text(''.join(json.dumps(r,separators=(',',':'))+'\n' for r in rs))
  def run(case,trace,witness,accept,prepare=True):
   args=[sys.executable,str(HANDLER),'--case',case,'--trace',str(trace),'--witness',str(witness),'--oracle',str(a.oracle.resolve())]
   if prepare:args.append('--prepare')
   r=subprocess.run(args,capture_output=True,timeout=60);out=json.loads(r.stdout);assert out['id']==case,(case,r.stdout)
   if accept:assert r.returncode==0 and out['verdict']=='accepted',r.stdout
   else:assert r.returncode!=0 and out['verdict']=='rejected' and (not prepare or not witness.exists()),r.stdout
  sq=root/'sqlite.jsonl';pg=root/'pg.jsonl';ms=root/'message.sqlite.jsonl';mg=root/'message.pg.jsonl';write(sq,rows);write(pg,pgrows);write(ms,base.fixture('sqlite'));write(mg,base.fixture('postgres'))
  wsq=root/'sqlite.witness';wpg=root/'pg.witness';run(S,sq,wsq,True);run(G,pg,wpg,True);assert wsq.read_bytes()==wpg.read_bytes();count.append('separate authored browser restart backend cases same witness');run(S,sq,wsq,True,False);run(G,pg,wpg,True,False);count.append('exact reconstructed browser restart witnesses')
  for i,(case,t) in enumerate(((S,pg),(G,sq),(S,ms),(G,mg),(MS,sq),(MG,pg))):run(case,t,root/f'cross-{i}.witness',False);count.append('case substitution '+str(i))
  def mutate(name,fn,source=rows,case=S):
   rr=copy.deepcopy(source);fn(rr);trace=root/(name+'.jsonl');w=root/(name+'.witness');write(trace,rr);run(case,trace,w,False);count.append(name)
  def retag(rr):
   for r in rr:r['header']['runId']=r['header']['runId'].replace('message-roundtrip','restart-readback');r['header']['toolchain']=r['header']['toolchain'].replace('message-roundtrip','restart-readback')
  mutate('retagged browser roundtrip sequence',retag,base.fixture('sqlite'))
  mutate('restart barrier missing',lambda rr:rr.pop(14))
  mutate('restart failed',lambda rr:rr[14]['observation'].update(firstExit=1))
  mutate('edit not real UI',lambda rr:rr[11]['observation'].update(browserUi={'action':'browserFetchStaleRevision'}))
  mutate('first reload not actual UI',lambda rr:rr[16]['observation'].update(browserUi={'action':'browserFetchSameKey'}))
  mutate('retry key substituted',lambda rr:rr[18]['args'].update(symbolicRequestKey=2))
  mutate('retry returns old pre-edit state',lambda rr:rr[19]['observation']['message'].update(text=base.TEXT[0],revision=1,version=1))
  mutate('retry creates extra event',lambda rr:rr[20]['observation'].update(head=99))
  mutate('stale denial wrong status',lambda rr:rr[25]['observation'].update(status=200))
  mutate('final UI reload not actual retry read',lambda rr:rr[-3]['observation']['browserUi'].update(action='browserReloadAfterRestart'))
  mutate('reply receipt lost after restart',lambda rr:rr[17]['observation']['receipts'].pop())
  mutate('PG post-restart read-only boundary',lambda rr:rr[17]['observation']['pgReadback'].update(readOnly=False),pgrows,G)
  # Structural release marker is scenario-specific, with the same archive
  # digest binding; a retagged roundtrip marker cannot satisfy restart.
  spec=importlib.util.spec_from_file_location('fresh_gate',ROOT/'fresh/gate.py');gate=importlib.util.module_from_spec(spec);sys.modules[spec.name]=gate;spec.loader.exec_module(gate)
  marker=rows[0]['header']['toolchain'].replace('mode=diagnostic','mode=release').replace('158.0.8127.0','161.0.8219.4').replace('restart-readback','message-roundtrip')
  try:gate.verify_browser_release_marker(marker,'sqlite',root/'no-archive.tar','restart-readback')
  except gate.GateError as e:assert 'marker mismatch' in str(e);count.append('wrong release scenario marker')
  else:raise AssertionError('retagged browser release marker accepted')
  print(json.dumps({'scope':'authored synthetic browser restart controls only','passed':len(count),'controls':count},sort_keys=True))
  if a.actual_sqlite:
   w1=root/'actual-sqlite.witness';w2=root/'actual-pg.witness';run(S,a.actual_sqlite,w1,True);run(G,a.actual_pg,w2,True);assert w1.read_bytes()==w2.read_bytes()
   for i,(case,t) in enumerate(((S,a.actual_pg),(G,a.actual_sqlite),(S,a.actual_message_sqlite),(G,a.actual_message_pg),(MS,a.actual_sqlite),(MG,a.actual_pg))):run(case,t,root/f'actual-cross-{i}.witness',False)
   actual=[json.loads(line) for line in a.actual_sqlite.read_text().splitlines()];mutate('actual post-restart wrong UI',lambda rr:rr[16]['observation'].update(browserUi={'action':'browserFetchSameKey'}),actual,S);mutate('actual retry key mismatch',lambda rr:rr[18]['args'].update(symbolicRequestKey=2),actual,S)
   print('Ten private actual diagnostic browser controls passed (both replay, six cross-case, two restart UI/key mutations; not same-S release)')
if __name__=='__main__':main()
