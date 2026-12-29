"""Independent Python projected state comparator, finite model evidence only."""
import itertools,json,pathlib,sys
from copy import deepcopy

def expected(tags,cap,mask):
    s={'scanned':0,'issued':0,'acknowledged':0,'queue':[],'sent':[],'online':True}
    out=[deepcopy(s)]
    for tick in range(30):
        if not (mask >> (tick%3)) & 1:
            if s['queue']:
                s['sent'].append(s['queue'].pop(0))
            elif s['scanned']<len(tags):
                index=s['scanned']
                if tags[index] != 0:
                    s['scanned']+=1
                elif cap>0:
                    s['scanned']+=1
                    s['queue'].append(index+1)
            elif s['issued'] < len(tags):
                s['issued']=len(tags)
            else:
                s['acknowledged']=s['issued']
        out.append(deepcopy(s))
    return out

def check(case):
    tags,cap,mask=case['tags'],case['capacity'],case['stutterMask']
    return expected(tags,cap,mask)==case['trace']

cases=[json.loads(line) for line in pathlib.Path(sys.argv[1]).read_text().splitlines()]
want={(a,b,c,cap,mask) for a,b,c in itertools.product(range(3),repeat=3) for cap in range(3) for mask in range(8)}
seen=set(); progress=stalled=0
for case in cases:
    tags,cap,mask=case['tags'],case['capacity'],case['stutterMask'];key=(*tags,cap,mask)
    assert key in want and key not in seen;seen.add(key)
    assert check(case),key
    final=case['trace'][-1]
    if mask!=7 and (cap>0 or 0 not in tags):
        assert final['acknowledged']==3 and final['sent']==[i+1 for i,t in enumerate(tags) if t==0],key
        progress+=1
    else:
        assert final['acknowledged']<3, key
        stalled+=1
assert seen==want
# Independently inject a hidden row leak, missed delivery, premature cursor,
# duplicated transport, forged online flag, wrong scan position.
base=next(c for c in cases if c['tags']==[0,1,0] and c['capacity']==1 and c['stutterMask']==0)
mutants=[('hidden-row',{'sent':[1,2,3]}),('omission',{'sent':[1]}),('duplicate',{'sent':[1,1,3]}),('wrong-progress',{'scanned':2}),('offline',{'online':False})]
for name,delta in mutants:
    x=deepcopy(base);x['trace'][-1].update(delta);assert not check(x),name
x=deepcopy(base);x['trace'][1]['acknowledged']=3;assert not check(x),'premature acknowledgement'
report={'cases':len(cases),'ticks':len(cases)*30,'progress':progress,'stalled':stalled,'mutantsRejected':6,'scope':'finite F6 model scenario comparison, not native runtime evidence'}
print(json.dumps(report,sort_keys=True))
