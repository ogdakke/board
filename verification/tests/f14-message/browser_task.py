#!/usr/bin/env python3
"""Authored symbolic browser task controls; optional separately captured private real histories."""
import argparse,copy,importlib.util,json,pathlib,subprocess,sys,tempfile
P=pathlib.Path;ROOT=P(__file__).resolve().parents[2];HANDLER=ROOT/'Replay/task_lifecycle.py';S='f14.sqlite.browser.task-lifecycle';G='f14.postgres.browser.task-lifecycle'
spec=importlib.util.spec_from_file_location('fixture',P(__file__).with_name('task_lifecycle.py'));base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
def main():
 p=argparse.ArgumentParser();p.add_argument('--oracle',required=True,type=P);p.add_argument('--actual-sqlite',type=P);p.add_argument('--actual-pg',type=P);a=p.parse_args();assert bool(a.actual_sqlite)==bool(a.actual_pg)
 with tempfile.TemporaryDirectory() as d:
  root=P(d);count=[];actual=[]
  def run(case,rows,ok,label,prepared=None):
   path=root/(str(len(count)+len(actual))+'-'+str(len(list(root.iterdir())))+'.jsonl')
   path.write_text(''.join(json.dumps(x,separators=(',',':'))+'\n' for x in rows))
   wit=prepared or path.with_suffix('.witness')
   cmd=[sys.executable,str(HANDLER),'--case',case,'--trace',str(path),'--witness',str(wit),'--oracle',str(a.oracle.resolve())]
   if prepared is None:cmd.append('--prepare')
   r=subprocess.run(cmd,capture_output=True,timeout=60);out=json.loads(r.stdout);assert out['id']==case
   assert (r.returncode==0 and out['verdict']=='accepted') if ok else (r.returncode!=0 and out['verdict']=='rejected' and not wit.exists()),(label,r.stdout,r.stderr)
   return wit
  def mutate(rows,label,fn,case=S,counts=count):
   x=copy.deepcopy(rows);fn(x);run(case,x,False,label);counts.append(label)
  def row(rows,oid,kind):return next(r for r in rows if r['opId']==oid and r['kind']==kind)
  def controls(rows,case,counts):
   for label,fn in [
    ('UI action absent',lambda x:row(x,'op4','response')['observation'].pop('browserUi')),
    ('wrong UI state',lambda x:row(x,'op6','response')['observation']['browserUi'].update(renderedState='claimed')),
    ('wrong key',lambda x:row(x,'op2','invocation')['args'].update(symbolicRequestKey=2)),
    ('missing receipt',lambda x:row(x,'readback-op2','durableReadback')['observation'].update(receiptCount=0,receipts=[])),
    ('wrong receipt fingerprint',lambda x:row(x,'readback-op4','durableReadback')['observation']['receipts'][0].update(digest='0'*64)),
    ('wrong receipt actor',lambda x:row(x,'readback-op4','durableReadback')['observation']['receipts'][0].update(actor=12)),
    ('wrong receipt result',lambda x:row(x,'readback-op4','durableReadback')['observation']['receipts'][0].update(result=999)),
    ('unobserved explicit UI lease',lambda x:row(x,'op3','invocation')['args'].update(lease=900)),
    ('unobserved explicit UI renewal',lambda x:row(x,'op4','invocation')['args'].update(lease=900)),
    ('renew clock invented',lambda x:row(x,'op4','response')['decisionTime'].update(lower=1)),
    ('renew event absent',lambda x:row(x,'readback-op4','durableReadback')['observation']['eventLog'].pop()),
    ('stale proof relabeled',lambda x:row(x,'op8','response')['observation']['browserUi'].update(action='browserFetchWrongToken')),
    ('wrong reload limit',lambda x:row(x,'op10','invocation')['args'].update(limit=1)),
    ('wrong restart barrier',lambda x:row(x,'restart','barrier')['observation'].update(firstExit=1)),
    ('wrong final durable state',lambda x:row(x,'snapshot-after-restart','durableReadback')['observation']['tasks'][0].update(state='ready')),
    ('HTTP trace substitution',lambda x:[r['header'].update(runId='f14-sqlite-http-task-lifecycle-SYNTHETIC-ONLY') for r in x]),
   ]:mutate(rows,label,fn,case,counts)
  sq=base.fixture('sqlite',browser=True);pg=base.fixture('postgres',browser=True);w=run(S,sq,True,'authored-sq');p=run(G,pg,True,'authored-pg');assert w.read_bytes()==p.read_bytes();count.append('authored dual-backend material renewal')
  run(S,sq,True,'same exact witness',w);count.append('exact supplied witness')
  run(S,base.fixture('sqlite',browser=True,material=False),True,'same-millisecond renewal');count.append('wholly live unchanged default renewal')
  run(S,pg,False,'cross-engine');run(G,sq,False,'cross-engine');count.extend(['SQLite substituted into PostgreSQL','PostgreSQL substituted into SQLite'])
  run('f14.sqlite.http.task-lifecycle',sq,False,'browser substituted into HTTP');run(S,base.fixture('sqlite'),False,'HTTP substituted into browser');count.extend(['browser substituted into HTTP','HTTP substituted into browser'])
  controls(sq,S,count)
  if a.actual_sqlite:
   xs=[json.loads(line) for line in a.actual_sqlite.read_bytes().splitlines()];xp=[json.loads(line) for line in a.actual_pg.read_bytes().splitlines()]
   run(S,xs,True,'actual SQLite');run(G,xp,True,'actual PostgreSQL');actual.extend(['actual SQLite','actual PostgreSQL'])
   run(S,xp,False,'actual wrong backend');run(G,xs,False,'actual wrong backend');actual.extend(['actual PostgreSQL substituted into SQLite','actual SQLite substituted into PostgreSQL'])
   controls(xs,S,actual)
  print(json.dumps({'authored':len(count),'actualPrivate':len(actual),'controls':count,'actualControls':actual,'scope':'authored symbolic controls and optional independent private actual diagnostics; never same-S evidence'}))
if __name__=='__main__':main()
