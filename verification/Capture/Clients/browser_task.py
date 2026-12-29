"""Actual Chromium task lifecycle selections with per-mutation independent SQL ACK.
Raw run-local synthetic claim proofs never become trace fields. Material CAS
time is observed through committed event and clock floor; an unchanged renewal
instead proves its entire bounded decision interval is live and nonshortening.
"""
import re
from capture import BrowserProtocol
class BrowserTaskProtocol(BrowserProtocol):
 def __init__(self,*args,observer):
  super().__init__(*args);self.observer=observer;self.done=[];self.epoch=None;self.prior=None;self.private=set()
 def consume(self):
  n=len(self.records)
  try:mark=self.control('operation')
  except AssertionError:
   self.log.seek(0);log=self.log.read().decode(errors='replace');print('private browser task stage',n,re.findall(r'browser-stage [0-9]+ (?:start|acted|response|body|ui) [a-z.]+',log),re.findall(r'browser_task.mjs:[0-9]+:[0-9]+',log),flush=True);raise
  assert len(self.records)==n+2
  inv,res=self.records[n:];assert inv['kind']=='invocation' and res['kind']=='response' and inv['opId']==res['opId'] and inv['operation']==res['operation']
  assert inv['callerActor']==res['callerActor']==11 and inv['happensAfter']==res['happensAfter']==[] and inv['decisionTime'] is res['decisionTime'] is None
  oid=inv['opId'];assert self.epoch is not None and oid not in self.done and self.prior is not None
  inv['callerEpoch']=res['callerEpoch']=self.epoch;inv['happensAfter']=list(self.done)
  now=self.observer(mark);res['observation']['privilegedAuthEpochAfter']=now['authEpoch']
  self.private.update(raw for kind in ('token','key','workspace','message','actor','channel') for raw,_ in mark['identityMap'][kind])
  prior=self.prior
  if oid in ('op3','op4','op6','op7','op9'):
   if oid=='op4' and now['eventLog']==prior['eventLog']:
    lo,hi=prior['lastWall'],now['lastWall'];assert hi>=lo and now['tasks'][0]['untilMs']>=hi+900000
   else:
    lo=hi=now['eventLog'][-1]['occurredMs'];assert lo==now['lastWall'] and lo>=prior['lastWall'] and len(now['eventLog'])==len(prior['eventLog'])+1
   res['decisionTime']={'lower':lo,'upper':hi}
  self.records.append({'opId':'readback-'+oid,'operation':'readback','decisionTime':None,'callerActor':11,'callerEpoch':self.epoch,'kind':'durableReadback','args':{},'observation':now,'knowledge':None,'happensAfter':[oid]})
  self.done.extend([oid,'readback-'+oid]);self.epoch=now['authEpoch'];self.prior=now;self.send('ACK')
 def run(self):
  self.send('GO')
  for _ in range(9):self.consume()
  return self.control('restart')
 def resume(self):
  self.send('RESUME');self.consume();return self.control('complete')
