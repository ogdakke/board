"""Independent finite registry truth table plus actual pinned C6 fixture bytes.
This does not exercise a native service, registry or MCP client.
"""
import base64,hashlib,itertools,json,pathlib,re,sys
from copy import deepcopy
P=pathlib.Path
root=P(__file__).resolve().parents[3]
bundles={'tools':['tools/list','tools/call'],'resources':['resources/list','resources/templates/list','resources/read'],
         'events':['events/list','events/poll','events/stream'],'skills':['skills/list','skills/get','resources/read']}
owner={m:f for f,ms in bundles.items() for m in ms if m!='resources/read'}
methods={'server/discover','ping'}|set(owner)|{'resources/read'}
def reference(f,rc,mask,auth):
    ms=bundles[f]; working={m:True for m in methods}; granted={m:True for m in methods}
    for i,m in enumerate(ms):
        working[m]=(rc//4**i)%4==1;granted[m]=bool(mask>>i&1)
    def complete(k):return auth and all(working[m] and granted[m] for m in bundles[k])
    return {'advertised':complete(f),'supported':complete(f),'dispatch':[auth and working[m] and granted[m] and (m not in owner or complete(owner[m])) for m in ms]}

def check(x):
    actual={k:x[k] for k in ('advertised','supported','dispatch')}
    return actual==reference(x['feature'],x['registryCode'],x['permissionMask'],x['authenticated'])

cases=[json.loads(line) for line in P(sys.argv[1]).read_text().splitlines()]
want={(f,rc,pm,a) for f,ms in bundles.items() for rc in range(4**len(ms)) for pm in range(2**len(ms)) for a in (False,True)}
seen=set();advertised=0
for x in cases:
    key=tuple(x[k] for k in ('feature','registryCode','permissionMask','authenticated'))
    assert key in want and key not in seen;seen.add(key)
    assert check(x),x
    advertised+=x['advertised']
assert seen==want
# Independently inject partial bundle, revoked grant and unsupported dispatch.
base=next(x for x in cases if x['feature']=='events' and x['registryCode']==21 and x['permissionMask']==7 and x['authenticated'])
mutants=[dict(base,registryCode=5),dict(base,permissionMask=3),dict(base,authenticated=False),dict(base,advertised=False),dict(base,dispatch=[True,False,True])]
assert all(not check(m) for m in mutants)
# Actual bytes from the preexisting C6 *illustrative fixture*, not M7/M8 output.
wire=json.loads((root/'tests/c6/wire.json').read_text());fixture=root/'tests/c6/skill-fixture'
list_result=next(row['message']['result'] for row in wire if row['definition']=='ListSkillsResultResponse' and not row.get('invalid'))
get_result=next(row['message']['result'] for row in wire if row['definition']=='GetSkillResultResponse' and not row.get('invalid'))
entry=list_result['skills'][0];assert get_result['skill']==entry
assert list_result['cacheScope']=='private' and list_result['ttlMs']==0
resources={f['uri']:f for f in entry['resources']};verified={}
for row in wire:
 if row.get('invalid') or row.get('definition')!='ReadResourceResultResponse':continue
 for item in row['message']['result']['contents']:
  if item['uri'] not in resources:continue
  desc=resources[item['uri']];name=item['uri'].rsplit('/',1)[1];on_disk=(fixture/name).read_bytes()
  returned=item['text'].encode('utf-8') if 'text' in item else base64.b64decode(item['blob'],validate=True)
  assert on_disk==returned and len(returned)==desc['size'] and desc['digest']=='sha256:'+hashlib.sha256(returned).hexdigest()
  assert hashlib.sha256(returned+b'!').hexdigest()!=desc['digest'][7:]
  verified[name]={'size':len(returned),'sha256':hashlib.sha256(returned).hexdigest()}
assert len(verified)==len(resources)==2
# Synthetic model fixture digests independently computed, too.
model=(root/'verification/Spec/Protocol/Examples.lean').read_text()
assert all(hashlib.sha256(b).hexdigest() in model for b in [bytes([1]),bytes([0,1])])
print(json.dumps({'cases':len(cases),'advertised':advertised,'mutantsRejected':len(mutants),'actualIllustrativeC6Fixture':verified,
                  'wireSha256':hashlib.sha256((root/'tests/c6/wire.json').read_bytes()).hexdigest(),
                  'scope':'finite model and actual pinned illustrative fixture; native product catalog and interop NOT_RUN'},sort_keys=True))
