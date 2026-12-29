#!/usr/bin/env python3
"""Distinct restart-before-retry case, authored synthetic controls only unless
additional private genuine trace paths are passed. No release attestations.
"""
import argparse,copy,importlib.util,json,pathlib,subprocess,sys,tempfile
P=pathlib.Path;ROOT=P(__file__).resolve().parents[2];HANDLER=ROOT/'Replay/message_roundtrip.py'
spec=importlib.util.spec_from_file_location('fixture',P(__file__).with_name('challenge.py'));base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
PG={'serverVersion':180007,'tls':True,'channelBinding':'require','readOnly':True,'isolation':'repeatable read','independentPrivilegedObserver':True,'runtimeScramVerified':True}
S='f14.sqlite.http.restart-readback';G='f14.postgres.http.restart-readback';M='f14.sqlite.http.message-roundtrip';PM='f14.postgres.http.message-roundtrip'
def fixture(pg=False):
 r=base.fixture(restart=True)
 if pg:
  for x in r:
   x['header']['backend']='postgres';x['header']['runId']='f14-postgres-http-restart-readback-SYNTHETIC-ONLY';x['header']['toolchain']+='; PostgreSQL 18.7 TLS/SCRAM/local independent read-only transaction (simulated)'
   if x['kind']=='durableReadback':
    s=x['observation'];s['scope']='privileged independent read-only repeatable-read PostgreSQL transaction, not public event delivery';s['pgReadback']=copy.deepcopy(PG)
    for m in s['migrations']:m[1]='postgres'
 return r

def main():
 p=argparse.ArgumentParser();p.add_argument('--oracle',type=P,required=True);p.add_argument('--actual-sqlite',type=P);p.add_argument('--actual-pg',type=P);a=p.parse_args();assert bool(a.actual_sqlite)==bool(a.actual_pg)
 with tempfile.TemporaryDirectory() as d:
  root=P(d);count=[]
  def write(path,rs):path.write_text(''.join(json.dumps(r,separators=(',',':'))+'\n' for r in rs))
  def run(case,trace,wit,ok,prepare=True):
   args=[sys.executable,str(HANDLER),'--case',case,'--trace',str(trace),'--witness',str(wit),'--oracle',str(a.oracle.resolve())]
   if prepare:args.append('--prepare')
   r=subprocess.run(args,capture_output=True,timeout=60);out=json.loads(r.stdout);assert out['id']==case
   if ok:assert r.returncode==0 and out['verdict']=='accepted',r.stdout
   else:assert r.returncode!=0 and out['verdict']=='rejected' and not wit.exists(),r.stdout
  rows=fixture();pgrows=fixture(True);sq=root/'sq.jsonl';pg=root/'pg.jsonl';write(sq,rows);write(pg,pgrows)
  ws=root/'sq.witness';wg=root/'pg.witness';run(S,sq,ws,True);run(G,pg,wg,True);assert ws.read_bytes()==wg.read_bytes();count.append('separate authored SQLite/PG same model witness')
  run(S,sq,ws,True,False);run(G,pg,wg,True,False);count.append('exact reconstruction')
  for i,(case,t) in enumerate([(S,pg),(G,sq),(M,sq),(PM,pg)]):run(case,t,root/f'wrong-{i}',False);count.append('case substitution '+str(i))
  def mutate(name,fn,source=rows,case=S):
   rr=copy.deepcopy(source);fn(rr);t=root/(name+'.jsonl');w=root/(name+'.witness');write(t,rr);run(case,t,w,False);count.append(name)
  def retag(rr):
   for r in rr:r['header']['runId']='f14-http-restart-readback-SYNTHETIC-ONLY';r['header']['toolchain']=r['header']['toolchain'].replace('message-roundtrip','restart-readback')
  mutate('retagged original sequence',retag,base.fixture())
  idx=lambda rr,oid,k:next(i for i,r in enumerate(rr) if r['opId']==oid and r['kind']==k)
  mutate('restart missing',lambda rr:rr.pop(idx(rr,'restart','barrier')))
  mutate('restart failure',lambda rr:rr[idx(rr,'restart','barrier')]['observation'].update(firstExit=1))
  mutate('missing post-restart authority chain',lambda rr:rr[idx(rr,'op5','invocation')]['happensAfter'].remove('restart'))
  mutate('before restart receipt absent',lambda rr:rr[idx(rr,'snapshot-before-restart','durableReadback')]['observation']['receipts'].clear())
  mutate('retry key substituted',lambda rr:rr[idx(rr,'op6','invocation')]['args'].update(symbolicRequestKey=99))
  mutate('retry returns old pre-edit state',lambda rr:rr[idx(rr,'op6','response')]['observation']['message'].update(text='root',revision=1,version=1))
  mutate('retry commits extra effect',lambda rr:rr[idx(rr,'readback-op6','durableReadback')]['observation']['eventLog'].pop())
  mutate('conflict response misclassified',lambda rr:rr[idx(rr,'op7','response')].update(knowledge='success'))
  mutate('stale proof revised',lambda rr:rr[idx(rr,'op8','invocation')]['args'].update(revision=2))
  mutate('final differs',lambda rr:rr[-1]['observation']['messages'][0].update(text='changed'))
  mutate('PG post-restart observer not read-only',lambda rr:rr[-1]['observation']['pgReadback'].update(readOnly=False),pgrows,G)
  print(json.dumps({'scope':'authored synthetic controls only','passed':len(count),'controls':count},sort_keys=True))
  if a.actual_sqlite:
   w1=root/'actual-sq';w2=root/'actual-pg';run(S,a.actual_sqlite,w1,True);run(G,a.actual_pg,w2,True);assert w1.read_bytes()==w2.read_bytes()
   for i,(case,t) in enumerate([(S,a.actual_pg),(G,a.actual_sqlite),(M,a.actual_sqlite),(PM,a.actual_pg)]):run(case,t,root/f'actual-wrong-{i}',False)
   print('6/6 private genuine restart diagnostic positive and cross-case controls (not same-S release)')
if __name__=='__main__':main()
