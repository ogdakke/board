"""Actual signed HTTP client only; cannot be substituted for browser evidence."""
import re,uuid
from urllib.parse import urlsplit, parse_qs

class HttpProtocol:
 def __init__(self,bench,port,proof,timeout,epoch_reader,observer,message_v2=False):
  self.browser=bench.Browser(port);self.base,_=self.browser.login(proof,timeout);self.timeout=timeout;self.epoch_reader=epoch_reader;self.observer=observer;self.message_v2=message_v2
  session=self.browser.json_call('/api/session',timeout=timeout)
  assert session['state']=='signedIn'
  self.ws=session['workspaces'][0]['id'];self.actor=session['actor']['id']
  self.maps={'workspace':{},'actor':{},'channel':{},'message':{},'key':{},'token':{}}
  self.sym('workspace',self.ws);self.sym('actor',self.actor);self.records=[];self.done=[];self.serial=0
 def sym(self,kind,value):
  if value is None:return None
  d=self.maps[kind];return d.setdefault(value,len(d)+(11 if kind=='actor' else 1))
 def mark(self):
  return {'workspace':self.ws,'actorId':self.actor,'identityMap':{k:list(v.items()) for k,v in self.maps.items()}}
 def message(self,m):
  assert m['text'] in ('F14 root · actual HTTP','F14 reply · actual HTTP','F14 keyed message','F14 conflicting keyed message','F14 edited root','F14 task lifecycle','')
  v={'id':self.sym('message',m['id']),'channel':m['channel'],'root':self.sym('message',m.get('re')),'replyTo':self.sym('message',m.get('replyTo')),'actor':self.sym('actor',m.get('author',{}).get('id') or m.get('by',{}).get('actor')),'text':m['text'],'revision':m['revision'],'version':m['version'],'deleted':bool(m.get('deleted'))}
  if m.get('task'):
   t=m['task'];v['task']={'state':t['state'],'epoch':t['epoch'],'claim':None if t['claim'] is None else {'actor':self.sym('actor',t['claim']['actor']),'until':t['claim']['until']}}
  return v
 def call(self,op,path,body=None):
  import json
  method='GET' if body is None else 'POST';uri=urlsplit(path);segments=uri.path.strip('/').split('/')
  args={'workspace':1,'method':method,'resource':segments[0]}
  if len(segments)>1:args['id']=self.sym('message',segments[1])
  if len(segments)>2:args['action']=segments[2]
  for k,v in (body or {}).items():
   assert k in ('path','channel','text','id','re','revision','lease','epoch','token','result','claim')
   if k=='id':args['symbolicRequestKey']=self.sym('key',v)
   elif k=='re':args['root']=self.sym('message',v)
   elif k=='token':args['symbolicClaimToken']=self.sym('token',v)
   elif k=='path':args['channel']=v
   else:args[k]=v
  for k,v in parse_qs(uri.query).items():
   assert k in ('channel','limit')
   args[k]=v[0] if k=='channel' else int(v[0])
  self.serial+=1;oid='op'+str(self.serial)
  epoch=self.epoch_reader(self.ws);base={'opId':oid,'operation':op,'decisionTime':None,'callerActor':11,'callerEpoch':epoch}
  self.records.append({**base,'kind':'invocation','args':args,'observation':{},'knowledge':None,'happensAfter':list(self.done)})
  try:
   status,raw,_=self.browser.call(self.base+path,method,body,self.timeout)
   b=json.loads(raw)
  except Exception:
   self.records.append({**base,'kind':'response','args':{},'observation':{'scope':'actual HTTP transport failure; no verified response'},'knowledge':'unknownCommit' if method=='POST' else 'inconclusive','happensAfter':[]})
   raise
  view={'scope':'actual signed HTTP response','status':status,'privilegedAuthEpochAfter':self.epoch_reader(self.ws)}
  if 'error' in b:view['error']={'code':b['error']['code']}
  if 'message' in b:view['message']=self.message(b['message'])
  if 'claim' in b:
   c=b['claim'];view['claim']={'epoch':c['epoch'],'symbolicClaimToken':self.sym('token',c['token']),'until':c['until']}
  if 'until' in b:view['until']=b['until']
  if 'replies' in b:view['replies']=[self.message(x) for x in b['replies']]
  if 'channel' in b:view['channel']={'id':self.sym('channel',b['channel']['id']),'path':b['channel']['path']}
  if op=='channel.create':
   assert status==201 and b.get('created') is True,'expected actual newly created channel response';view['created']=b['created']
  knowledge='success' if 200<=status<300 else 'unknownCommit' if view.get('error',{}).get('code')=='unknown_commit' else 'inconclusive' if status>=500 else 'denial'
  self.records.append({**base,'kind':'response','args':{},'observation':view,'knowledge':knowledge,'happensAfter':[]});self.done.append(oid)
  if op.startswith('task.') or self.message_v2:
   self.records.append({'opId':'readback-'+oid,'operation':'readback','decisionTime':None,'callerActor':11,'callerEpoch':epoch,'kind':'durableReadback','args':{},'observation':self.observer(self.mark()),'knowledge':None,'happensAfter':[oid]})
   if self.message_v2:self.done.append('readback-'+oid)
  return status,b
 def run(self):
  status,ch=self.call('channel.create','/channels',{'path':'f14-live'});assert status==201 and ch.get('created') is True and ch['channel']['path']=='f14-live'
  status,root=self.call('message.create','/messages',{'channel':'f14-live','text':'F14 root · actual HTTP'});assert status==200;root=root['message'];self.root=root
  status,reply=self.call('message.reply','/messages',{'re':root['id'],'text':'F14 reply · actual HTTP'});assert status==200 and reply['message']['re']==root['id']
  key=str(uuid.uuid4());body={'channel':'f14-live','id':key,'text':'F14 keyed message'}
  status,first=self.call('message.create','/messages',body);assert status==200
  status,retry=self.call('message.create','/messages',body);assert status==200 and first['message']['id']==retry['message']['id']
  status,conflict=self.call('message.create','/messages',{**body,'text':'F14 conflicting keyed message'});assert status==409 and conflict['error']['code']=='duplicate_id'
  status,edit=self.call('message.edit','/messages/'+root['id']+'/edit',{'text':'F14 edited root','revision':root['revision']});assert status==200
  status,stale=self.call('message.edit','/messages/'+root['id']+'/edit',{'text':'F14 conflicting keyed message','revision':root['revision']});assert status==409 and stale['error']['code']=='revision_conflict'
 def resume(self):
  status,read=self.call('messages.read','/messages/'+self.root['id']);assert status==200 and read['message']['text']=='F14 edited root' and any(x['text']=='F14 reply · actual HTTP' for x in read['replies'])

 def run_restart(self):
  status,ch=self.call('channel.create','/channels',{'path':'f14-live'});assert status==201 and ch.get('created') is True and ch['channel']['path']=='f14-live'
  self.restart_body={'channel':'f14-live','id':str(uuid.uuid4()),'text':'F14 root · actual HTTP'}
  status,root=self.call('message.create','/messages',self.restart_body);assert status==200;self.root=root['message']
  status,reply=self.call('message.reply','/messages',{'re':self.root['id'],'text':'F14 reply · actual HTTP'});assert status==200 and reply['message']['re']==self.root['id']
  status,edit=self.call('message.edit','/messages/'+self.root['id']+'/edit',{'text':'F14 edited root','revision':self.root['revision']});assert status==200 and edit['message']['revision']==self.root['revision']+1
 def resume_restart(self):
  # A fresh service listener has reopened the same database. Read authority and
  # durable material edit first, then retry the original request key and body.
  self.resume()
  status,retry=self.call('message.create','/messages',self.restart_body);assert status==200 and retry['message']['id']==self.root['id']
  status,conflict=self.call('message.create','/messages',{**self.restart_body,'text':'F14 conflicting keyed message'});assert status==409 and conflict['error']['code']=='duplicate_id'
  status,stale=self.call('message.edit','/messages/'+self.root['id']+'/edit',{'text':'F14 conflicting keyed message','revision':self.root['revision']});assert status==409 and stale['error']['code']=='revision_conflict'
  self.resume()

 def run_task(self):
  status,ch=self.call('channel.create','/channels',{'path':'f14-live'});assert status==201 and ch.get('created') is True
  status,t=self.call('task.create','/tasks',{'channel':'f14-live','text':'F14 task lifecycle'});assert status==200
  self.root=t['task'];path='/tasks/'+self.root['id']
  status,first=self.call('task.claim',path+'/claim',{'lease':3600});assert status==200
  p=first['claim'];ep={'epoch':p['epoch'],'token':p['token']}
  status,renew=self.call('task.renew',path+'/renew',{**ep,'lease':30});assert status==200 and renew['until']==p['until']
  status,invalid=self.call('task.complete',path+'/complete',{'epoch':p['epoch'],'token':'x'*43});assert status==409 and invalid['error']['code']=='claim_lost'
  status,release=self.call('task.release',path+'/release',ep);assert status==200 and release['message']['task']['state']=='ready'
  status,second=self.call('task.claim',path+'/claim',{'lease':3600});assert status==200
  q=second['claim'];assert q['epoch']==p['epoch']+1
  status,stale=self.call('task.complete',path+'/complete',ep);assert status==409 and stale['error']['code']=='claim_lost'
  status,complete=self.call('task.complete',path+'/complete',{'epoch':q['epoch'],'token':q['token'],'result':'done'});assert status==200 and complete['message']['task']['state']=='completed'
 def resume_task(self):
  status,read=self.call('messages.read','/messages/'+self.root['id']);assert status==200 and read['message']['task']['state']=='completed'
