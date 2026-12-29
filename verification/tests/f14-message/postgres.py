#!/usr/bin/env python3
"""Independent backend-binding and readback boundary controls, synthetic by default.
Optional actual diagnostic trace inputs remain private; never synthesize release evidence.
"""
import argparse,copy,importlib.util,json,pathlib,subprocess,sys,tempfile
P=pathlib.Path
ROOT=P(__file__).resolve().parents[2]
S='f14.sqlite.http.message-roundtrip';G='f14.postgres.http.message-roundtrip'
HANDLER=ROOT/'Replay/message_roundtrip.py'
def load(name,p):
 spec=importlib.util.spec_from_file_location(name,p);m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m);return m
base=load('sqlite_control',P(__file__).with_name('challenge.py'))
# Authored synthetic metadata, not imported from the replay implementation.
PG={'serverVersion':180007,'tls':True,'channelBinding':'require','readOnly':True,'isolation':'repeatable read','independentPrivilegedObserver':True,'runtimeScramVerified':True}
def synthetic_pg():
 rows=base.fixture()
 for r in rows:
  r['header']['backend']='postgres';r['header']['runId']='f14-postgres-http-message-roundtrip-SYNTHETIC-ONLY'
  r['header']['toolchain']+='; PostgreSQL 18.7 TLS/SCRAM/local independent read-only transaction (simulated)'
  if r['kind']=='durableReadback':
   s=r['observation'];s['scope']='privileged independent read-only repeatable-read PostgreSQL transaction, not public event delivery';s['pgReadback']=copy.deepcopy(PG)
   for m in s['migrations']:m[1]='postgres'
 return rows

def main():
 p=argparse.ArgumentParser();p.add_argument('--oracle',required=True,type=P);p.add_argument('--actual-pg',type=P);p.add_argument('--actual-sqlite',type=P);a=p.parse_args()
 assert bool(a.actual_pg)==bool(a.actual_sqlite),'actual inputs must be separately captured pairs'
 count=[]
 with tempfile.TemporaryDirectory() as d:
  root=P(d);rows=synthetic_pg();sqlite=base.fixture()
  def write(path,rs):path.write_text(''.join(json.dumps(r,separators=(',',':'))+'\n' for r in rs))
  def run(case,trace,witness,accept,prepare=True):
   args=[sys.executable,str(HANDLER),'--case',case,'--trace',str(trace),'--witness',str(witness),'--oracle',str(a.oracle.resolve())]
   if prepare:args.append('--prepare')
   r=subprocess.run(args,capture_output=True,timeout=60);out=json.loads(r.stdout)
   assert out['id']==case,(case,r.stdout)
   if accept:assert r.returncode==0 and out['verdict']=='accepted',r.stdout
   else:assert r.returncode!=0 and out['verdict']=='rejected' and not witness.exists(),r.stdout
   return out
  pg=root/'pg.jsonl';sq=root/'sqlite.jsonl';write(pg,rows);write(sq,sqlite)
  wpg=root/'pg.witness';wsq=root/'sqlite.witness'
  run(G,pg,wpg,True);run(S,sq,wsq,True);assert wpg.read_bytes()==wsq.read_bytes();count.append('same backend-independent model for separate authored cases')
  run(G,pg,wpg,True,False);count.append('exact reconstructed PG witness')
  run(G,sq,root/'wrong-pg.witness',False);run(S,pg,root/'wrong-sqlite.witness',False);count.extend(['SQLite substituted into PG','PG substituted into SQLite'])
  def mutate(name,fn):
   rr=copy.deepcopy(rows);fn(rr);trace=root/(name+'.jsonl');w=root/(name+'.witness');write(trace,rr);run(G,trace,w,False);count.append(name)
  def all_headers(rr,key,value):
   for r in rr:r['header'][key]=value
  mutate('wrong run namespace',lambda rr:all_headers(rr,'runId','f14-http-message-roundtrip-SYNTHETIC-ONLY'))
  mutate('wrong backend header',lambda rr:all_headers(rr,'backend','sqlite'))
  mutate('missing PG provenance',lambda rr:rr[0]['observation'].pop('pgReadback'))
  mutate('wrong PG scope',lambda rr:rr[0]['observation'].update(scope='privileged independent query-only SQLite transaction, not public event delivery'))
  for field,value in [('tls',False),('channelBinding','prefer'),('readOnly',False),('isolation','read committed'),('independentPrivilegedObserver',False),('runtimeScramVerified',False),('serverVersion',170000)]:
   mutate('wrong-'+field,lambda rr,k=field,v=value:rr[6]['observation']['pgReadback'].update({k:v}))
  mutate('wrong migration backend',lambda rr:rr[0]['observation']['migrations'][0].__setitem__(1,'sqlite'))
  mutate('missing projection',lambda rr:rr[9]['observation']['searchProjection'].pop())
  mutate('wrong event parent',lambda rr:rr[9]['observation']['eventLog'][1]['data'].update(parentId=None))
  mutate('wrong restart observation',lambda rr:rr[-1]['observation']['pgReadback'].update(tls=False))
  print(json.dumps({'scope':'authored synthetic controls only','passed':len(count),'controls':count},sort_keys=True))
  if a.actual_pg:
   w1=root/'actual-pg.witness';w2=root/'actual-sqlite.witness'
   run(G,a.actual_pg,w1,True);run(S,a.actual_sqlite,w2,True);assert w1.read_bytes()==w2.read_bytes()
   run(G,a.actual_sqlite,root/'actual-cross-sqlite.witness',False);run(S,a.actual_pg,root/'actual-cross-pg.witness',False)
   print('Four private actual diagnostic cross-backend replay controls passed (not same-S release)')
if __name__=='__main__':main()
