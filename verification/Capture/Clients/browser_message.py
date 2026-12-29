"""Private serial Chromium recorder ACK boundary. Every selected request and
response came from the same Playwright request object. The next UI action does
not run until the independent read-only transaction has completed. Raw opaque
synthetic IDs map to symbols and are never retained in output. For the keyed
reply, independently compute the native semantic-request fingerprint from the
private observed opaque IDs and verify against the SQL receipt."""
import hashlib,json,re
from capture import BrowserProtocol

class BrowserMessageProtocol(BrowserProtocol):
 def __init__(self,*args,observer,scenario):
  assert scenario in ('message-roundtrip','restart-readback','uncertain-refresh');super().__init__(*args,script_args=(scenario,));self.scenario=scenario;self.observer=observer;self.done=[];self.epoch=None;self.private=set()
 def consume(self):
  n=len(self.records)
  try:mark=self.control('operation')
  except AssertionError:
   self.log.seek(0);log=self.log.read().decode(errors='replace');print('private browser stage',n,re.findall(r'browser-stage [0-9]+ (?:start|acted|response|body|ui) [a-z.]+',log),re.findall(r'browser_(?:message|uncertain).mjs:[0-9]+:[0-9]+',log),flush=True);raise
  assert len(self.records)==n+2
  inv,res=self.records[n:];assert inv['kind']=='invocation' and res['kind']=='response' and inv['opId']==res['opId'] and inv['operation']==res['operation']
  assert inv['callerActor']==res['callerActor']==11 and inv['happensAfter']==res['happensAfter']==[] and inv['decisionTime'] is res['decisionTime'] is None
  oid=inv['opId'];assert self.epoch is not None and oid not in self.done
  inv['callerEpoch']=res['callerEpoch']=self.epoch;inv['happensAfter']=list(self.done)
  if self.scenario=='uncertain-refresh':self.private.update(raw for kind in ('key','workspace','message','actor','channel') for raw,_ in mark['identityMap'][kind])
  snap=self.observer(mark);res['observation']['privilegedAuthEpochAfter']=snap['authEpoch']
  if inv['operation']=='message.reply':
   args=inv['args'];m=dict(mark['identityMap']['message']);assert len(set(m.values()))==len(m)
   reverse={v:k for k,v in m.items()};body=['post.create','reply',reverse[args['root']],reverse[args['after']],args['text']]
   digest=hashlib.sha256(json.dumps(body,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
   candidates=[r for r in snap['receipts'] if r['key']==args['symbolicRequestKey']];assert len(candidates)==1 and candidates[0]['syntheticRequestSha256']==digest,'actual keyed reply SQL digest mismatch'
   args['syntheticReplyRequestSha256']=digest
  self.records.append({'opId':'readback-'+oid,'operation':'readback','decisionTime':None,'callerActor':11,'callerEpoch':self.epoch,'kind':'durableReadback','args':{},'observation':snap,'knowledge':None,'happensAfter':[oid]})
  self.done.extend([oid,'readback-'+oid]);self.epoch=snap['authEpoch'];self.send('ACK')
 def run(self):
  self.send('GO')
  for _ in range(4 if self.scenario=='restart-readback' else 6 if self.scenario=='uncertain-refresh' else 8):self.consume()
  return self.control('restart')
 def resume(self):
  self.send('RESUME')
  for _ in range(5 if self.scenario=='restart-readback' else 1):self.consume()
  return self.control('complete')
