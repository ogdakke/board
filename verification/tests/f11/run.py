#!/usr/bin/env python3
"""F11 narrow F12 claim-race projection; other captures are not silently accepted."""
import copy,json,os,pathlib,subprocess,sys
source=pathlib.Path(sys.argv[1] if len(sys.argv)>1 else 'evidence/f12/claim-race.jsonl')
rows=[json.loads(line) for line in source.read_text().splitlines()]
assert len(rows)==10 and [r['sequence'] for r in rows]==list(range(1,11))
assert all(r['header']==rows[0]['header'] for r in rows)
assert rows[0]['header']['layer']=='nativeRepository' and rows[0]['header']['backend']=='sqlite'
assert [(r['kind'],r['operation']) for r in rows]==[
 ('invocation','migrate'),('response','migrate'),('invocation','setup'),('response','setup'),
 ('durableReadback','readback'),('invocation','claim-a'),('invocation','claim-b'),
 ('response','claim-a'),('response','claim-b'),('durableReadback','readback')]
initial, final=rows[4]['observation'], rows[-1]['observation']
assert all(r['knowledge']=='success' and r['observation']['outcome']=='OK' for r in (rows[1],rows[3]))
assert rows[-1]['happensAfter']==['op1','op2','op3','op4']
assert initial['task']==dict(actor=None,assigned=None,epoch=0,result=None,status='ready',symbolicToken=None,until=None)
callers=[r['caller'] for r in rows[5:7]]
assert callers==[dict(principal=1,actor=11,authEpoch=0),dict(principal=2,actor=12,authEpoch=0)]
entries=[]
for inv,res in zip(rows[5:7],rows[7:9]):
 assert inv['opId']==res['opId'] and inv['caller']==res['caller'] and res['observation']['delivered'] is True
 assert inv['happensAfter']==['op1','op2'] and res['happensAfter']==[]
 assert res['knowledge'] in ('success','denial') and res['observation']['outcome']=={'success':'WON','denial':'LOST'}[res['knowledge']]
 entries.append(dict(id=inv['opId'],invocation=inv['sequence'],response=res['sequence'],barrierAfter=[],
  decision=res['decisionTime'],operation={'claim':dict(caller=inv['caller'],token=inv['args']['symbolicToken'],lease=inv['args']['lease'])},
  recorded={'success':'successOnly','denial':'denialOnly'}[res['knowledge']]))
t=final['task']
assert t['assigned'] is None and t['actor'] in ('a','b')
assert final['events'][:len(initial['events'])]==initial['events']
events=final['events'][len(initial['events']):]
assert final['head']==initial['head']+len(events) and all(e[2]=='task.claimed' for e in events)
h=dict(header=rows[0]['header'],rule='reset',scope='D1 SQLite claim CAS only; assumed symbolic eligible callers; privileged readback; not C3/service/client proof',
 initial=dict(workspace=1,task=1,status='ready',epoch=0,claim=None,assigned=None,workers=callers,managers=callers[:1],deleters=callers[:1],lastWall=initial['lastWall']),
 entries=entries,final={'lease':dict(status=t['status'],epoch=t['epoch'],claim=dict(actor={'a':11,'b':12}[t['actor']],epoch=t['epoch'],token=t['symbolicToken'],until=t['until']),assigned=None,clockFloor=final['lastWall'])},
 finalEvents=['taskClaimed']*len(events))
cmd=['lake','env','lean','--run','History/Main.lean']
def run(name,history,expect,choices=None):
 inp=dict(history=history,choices=choices)
 p=subprocess.run(cmd,input=json.dumps(inp)+'\n',text=True,capture_output=True,timeout=60)
 assert p.returncode==0,(p.returncode,p.stdout,p.stderr)
 r=json.loads(p.stdout)
 assert r['verdict']==expect,(name,r)
 print(name,r['verdict'],'nodes',r['nodes'],'pruned',r['pruned'])
 return r
r=run('actual F12 concurrent CAS',h,'accepted')
run('actual witness validation',h,'accepted',r['choices'])
run('invalid reverse',h,'invalid_witness',r['choices'][::-1])
run('duplicate invocation',h,'invalid_witness',[r['choices'][0]]*2)
bad=copy.deepcopy(h);bad['entries'][1]['recorded']='successOnly'
run('two winners impossible',bad,'rejected_exhaustive')
bad=copy.deepcopy(h);bad['entries'][0]['barrierAfter']=[1]
run('contradictory causal order',bad,'rejected_exhaustive')
bad=copy.deepcopy(h);bad['entries'][1]['response']=5;bad['entries'][1]['invocation']=1
run('lost before winning invocation',bad,'rejected_exhaustive')
unknown=copy.deepcopy(h);unknown['entries'][0]['recorded']='unknown';unknown['entries'][0]['response']=None
run('unknown commit must be performed',unknown,'accepted')
unknown=copy.deepcopy(h);unknown['entries'][1]['recorded']='unknown';unknown['entries'][1]['response']=None
run('unknown may be absent',unknown,'accepted',[dict(index=1,disposition='absent'),dict(index=0,disposition='performed')])
run('known cannot disappear',h,'invalid_witness',[dict(index=1,disposition='absent'),dict(index=0,disposition='performed')])
interval=copy.deepcopy(h);interval['entries'][0]['decision']['upper']+=1
run('nonexact clock',interval,'inconclusive')
missing=copy.deepcopy(h);missing['entries'][0]['response']=None
run('missing known response',missing,'inconclusive')
over=copy.deepcopy(h);over['entries']*=4
run('above six invocations',over,'inconclusive')
