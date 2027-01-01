#!/usr/bin/env python3
"""Independent actual browser raw-observation consistency checks.
Not a Lean F4 witness handler; never returns accepted model refinement. F0 keeps
handler unregistered until the exact F4 message relation and mapping exist.
"""
import argparse,collections,datetime,hashlib,json,pathlib,re

def strict(raw):
 def pairs(xs):
  out={}
  for k,v in xs:
   assert k not in out;out[k]=v
  return out
 return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda x:(_ for _ in ()).throw(ValueError('nonfinite')))

def check(path):
 data=path.read_bytes();assert data and len(data)<=128*1024*1024
 rows=[strict(line) for line in data.splitlines()];header=rows[0]['header'];assert header['layer']=='clientCapture' and header['backend']=='sqlite'
 assert all(re.fullmatch('[a-f0-9]{40}',header[k]) for k in ('productSha','verificationSha'));inv={};resp={};snap={};barrier=None;seen=set()
 for n,r in enumerate(rows,1):
  assert r['sequence']==n and r['header']==header and set(r['happensAfter'])<=seen
  k=r['kind'];oid=r['opId']
  if k=='invocation':assert oid not in inv and r['caller']['actor']==11 and r['caller']['principal']==1;inv[oid]=r
  elif k=='response':assert oid in inv and oid not in resp;resp[oid]=r;seen.add(oid)
  elif k=='durableReadback':snap[oid]=r['observation']
  elif k=='barrier' and r['operation']=='server.restart':barrier=n
 assert inv.keys()==resp.keys() and inv and barrier
 assert all(r['knowledge'] in ('success','denial','unknownCommit') for r in resp.values())
 initial=snap['snapshot-initial'];before=snap['snapshot-before-restart'];after=snap['snapshot-after-restart']
 assert initial['messages']==[] and initial['tasks']==[];assert initial['authEpoch']<=before['authEpoch']==after['authEpoch']
 assert all(initial['authEpoch']<=r['caller']['authEpoch']<=after['authEpoch'] for r in inv.values())
 if 'actual Python signed HTTP client' in header['toolchain']:
  epoch=initial['authEpoch']
  for oid,r in inv.items():
   assert r['caller']['authEpoch']==epoch
   epoch=resp[oid]['observation']['privilegedAuthEpochAfter']
  assert epoch==after['authEpoch']
 for key in ('messages','tasks','eventLog','searchProjection','receipts','head','floor','migrations','owner'):assert after[key]==before[key],key
 assert [e['seq'] for e in after['eventLog']]==list(range(after['floor']+1,after['head']+1))
 if 'task-lifecycle' in header['runId']:
  expected=['channel.create','task.create','task.claim','task.renew','task.complete','task.release','task.claim','task.complete','task.complete','messages.read']
  assert [r['operation'] for r in inv.values()]==expected
  taskops=[o for o in inv if inv[o]['operation'].startswith('task.')]
  assert len(taskops)==8
  durable=[snap['readback-'+o] for o in taskops]
  tasks=[x['tasks'][0] for x in durable];assert all(len(x['tasks'])==1 for x in durable)
  assert [(t['state'],t['epoch']) for t in tasks]==[('ready',0),('claimed',1),('claimed',1),('claimed',1),('ready',1),('claimed',2),('claimed',2),('completed',2)]
  assert tasks[1]==tasks[2]==tasks[3] and tasks[5]==tasks[6] and tasks[1]['claimToken']!=tasks[5]['claimToken']
  a,b,c,d,e,f,g,h=[resp[o]['observation'] for o in taskops]
  assert [x['status'] for x in (a,b,c,d,e,f,g,h)]==[200,200,200,409,200,200,409,200]
  assert d['error']['code']==g['error']['code']=='claim_lost' and c['until']==b['claim']['until']
  for claim,t in ((b['claim'],tasks[1]),(f['claim'],tasks[5])):
   ms=round(datetime.datetime.fromisoformat(claim['until'].replace('Z','+00:00')).timestamp()*1000)
   assert claim['epoch']==t['epoch'] and claim['symbolicClaimToken']==t['claimToken'] and ms==t['untilMs']
  for i,j in ((1,2),(2,3),(5,6)):
   assert durable[i]['eventLog']==durable[j]['eventLog'] and durable[i]['messages']==durable[j]['messages'] and durable[i]['receipts']==durable[j]['receipts'] and durable[i]['searchProjection']==durable[j]['searchProjection']
  assert [x['kind'] for x in after['eventLog']]==['message.created','task.created','task.claimed','task.released','task.claimed','task.completed']
  assert after['tasks']==[tasks[-1]] and tasks[-1]['result']=='done' and tasks[-1]['claimToken'] is None
  assert resp[list(inv)[-1]]['observation']['message']['task']['state']=='completed'
  return {'traceSha256':hashlib.sha256(data).hexdigest(),'rawConsistency':'pass','modelVerdict':'inconclusive','reason':'actual HTTP no authoritative decision-time per operation; raw state, response and event checks only, no F10 witness','records':len(rows)}
 reply_text='F14 reply · actual Chromium' if 'actual Playwright Chromium browser' in header['toolchain'] else 'F14 reply · actual HTTP';messages={m['text']:m for m in after['messages']};assert set(messages)=={'F14 edited root',reply_text,'F14 keyed message'}
 root=messages['F14 edited root'];reply=messages[reply_text];keyed=messages['F14 keyed message'];assert reply['root']==root['id'] and root['root'] is None
 counts=collections.Counter(e['kind'] for e in after['eventLog']);assert counts['message.created']==3 and counts['message.updated']==1,counts
 successful=[];conflict=[];stale=[];read_after=[]
 for oid,r in inv.items():
  o=resp[oid]['observation'];args=r['args'];
  if r['operation']=='message.create' and args.get('text')=='F14 keyed message':successful.append((args, o))
  if args.get('text')=='F14 conflicting keyed message' and r['operation'] in ('message.create','message.reply'):conflict.append((args,o))
  if args.get('text')=='F14 conflicting keyed message' and r['operation']=='message.edit':stale.append((args,o))
  if r['sequence']>barrier and o.get('message',{}).get('id')==root['id'] and o['message']['text']==root['text']:read_after.append(o)
 assert len(successful)==2 and len(conflict)==1 and len(stale)==1 and read_after
 a,b=successful;assert a[0]['symbolicRequestKey']==b[0]['symbolicRequestKey']==conflict[0][0]['symbolicRequestKey']
 assert a[1]['status']==b[1]['status']==200 and a[1]['message']['id']==b[1]['message']['id']==keyed['id']
 assert conflict[0][1]['status']==409 and conflict[0][1]['error']['code']=='duplicate_id';assert stale[0][1]['status']==409 and stale[0][1]['error']['code']=='revision_conflict'
 receipt=[x for x in after['receipts'] if x['key']==a[0]['symbolicRequestKey']];assert len(receipt)==1 and receipt[0]['result']==keyed['id']
 assert any(any(m['id']==reply['id'] for m in r.get('replies',[])) for r in read_after)
 return {'traceSha256':hashlib.sha256(data).hexdigest(),'rawConsistency':'pass','modelVerdict':'inconclusive','reason':'F4/F10 exact current contract witness normalizer not registered; structural raw observations only','records':len(rows)}
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--trace',type=pathlib.Path,required=True);a=p.parse_args();print(json.dumps(check(a.trace),sort_keys=True))
