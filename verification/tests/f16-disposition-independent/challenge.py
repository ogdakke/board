#!/usr/bin/env python3
"""Independent raw-wire fixtures. Expected outcomes are manually authored,
not computed from model internals or reference fixture JSON."""
import copy
import hashlib
import json
import pathlib
import subprocess
import sys

binary = pathlib.Path(sys.argv[1]).resolve()
initial = dict(workspace=391, task=917, status='claimed',epoch=19,
               claim=dict(actor=41,epoch=19,token=723,until=67000),
               assigned=None,workers=[dict(principal=810,actor=41,authEpoch=9)],
               managers=[],deleters=[],lastWall=30000)
sealed = dict(initial,status='ready',claim=None,lastWall=67000)
before_work = dict(initial,status='completed',claim=None,lastWall=66999)
req = dict(syntaxValid=True,operation=dict(work=dict(caller=initial['workers'][0],
                proof=dict(epoch=19,token=723),action='complete')))
bad_proof = copy.deepcopy(req)
bad_proof['operation']['work']['proof']['epoch']=18
wrong_token = copy.deepcopy(req)
wrong_token['operation']['work']['proof']['token']=724
wrong_actor = copy.deepcopy(req)
wrong_actor['operation']['work']['caller']['actor']=42
malformed = dict(req,syntaxValid=False)
bad_renew = copy.deepcopy(req)
bad_renew['operation']['work']['action']={'renew':{'lease':29999}}
denied = dict(definite={'observation':{'denied':{'reason':'claimLost'}}})
completed = dict(definite={'observation':{'accepted':{'value':'completed'}}})

def rec(choice='unknownCommitted',sample=67000,public='commitUnknown',events=None,readback=None,request=req):
    return dict(request=request,sample=sample,choice=choice,publicObservation=public,
                durableReadback=readback,observedEvents=events)

def wit(records, end=sealed):
    return dict(version=2,rule='nonShortening',
        contractC2Sha256='fd27cd38d604e4a3d22774c2a5e38cda45868d58b404db93765f206245fe3232',
        kind='sealed-expiry-disposition',initial=initial,records=records,finalReadback=end)

cases=[]
def add(name, expected, witness):
    cases.append((name,expected,json.dumps(witness) if not isinstance(witness,str) else witness))

# Both physically different histories converge to the same final state after
# a retry. The public observations and final readback are identical.
uc=wit([rec(),rec('committed',public=denied)])
ur=wit([rec('unknownRolledBack'),rec('committed',public=denied)])
add('converged-unknown-committed','accepted',uc)
add('converged-unknown-rolled-back','accepted',ur)
add('committed-with-exact-intermediate','accepted',wit([rec(events=['taskExpired'],readback=sealed),rec('committed',public=denied,events=[],readback=sealed)]))
add('rolledback-with-exact-intermediate','accepted',wit([rec('unknownRolledBack',events=[],readback=initial),rec('committed',public=denied,events=['taskExpired'],readback=sealed)]))
add('committed-with-empty-vs-absent-event','rejected',wit([rec(events=[]),rec('committed',public=denied)]))
add('rollback-with-invented-event','rejected',wit([rec('unknownRolledBack',events=['taskExpired']),rec('committed',public=denied)]))
add('commit-duplicate-ready-event','rejected',wit([rec(events=['taskExpired','taskExpired']),rec('committed',public=denied)]))
add('commit-wrong-intermediate','rejected',wit([rec(readback=initial),rec('committed',public=denied)]))
add('rollback-wrong-intermediate','rejected',wit([rec('unknownRolledBack',readback=sealed),rec('committed',public=denied)]))
add('commit-wrong-retry-event','rejected',wit([rec(),rec('committed',public=denied,events=['taskExpired'])]))
add('rollback-wrong-retry-event','rejected',wit([rec('unknownRolledBack'),rec('committed',public=denied,events=[])]))
add('commit-single-final','accepted',wit([rec()]))
add('rollback-single-final','accepted',wit([rec('unknownRolledBack')],initial))
add('commit-incompatible-final','rejected',wit([rec()],initial))
add('rollback-incompatible-final','rejected',wit([rec('unknownRolledBack')]))
add('clock-floor-exact','rejected',wit([rec()],dict(sealed,lastWall=66999)))
add('epoch-exact','rejected',wit([rec()],dict(sealed,epoch=20)))
add('workspace-exact','rejected',wit([rec()],dict(sealed,workspace=392)))
add('missing-final','inconclusive_missing_readback',wit([rec()],None))
add('wrong-public-certain','rejected',wit([rec(public=denied)]))
add('definite-rollback','accepted',wit([rec('rolledBack',public='unavailable',events=[],readback=initial)],initial))
add('definite-rollback-masquerade','rejected',wit([rec('rolledBack',public=denied)],initial))
add('wrong-epoch-unknown','rejected',wit([rec('unknownRolledBack',request=bad_proof)],initial))
add('wrong-token-unknown','rejected',wit([rec('unknownRolledBack',request=wrong_token)],initial))
add('wrong-actor-unknown','rejected',wit([rec('unknownRolledBack',request=wrong_actor)],initial))
add('invalid-renew-unknown','rejected',wit([rec('unknownRolledBack',request=bad_renew)],initial))
add('pre-boundary-unknown','rejected',wit([rec('unknownRolledBack',sample=66999)],initial))
add('malformed-definite','accepted',wit([rec('committed',public='invalidRequest',request=malformed,events=[],readback=initial)],initial))
add('malformed-unknown','rejected',wit([rec('unknownRolledBack',public='invalidRequest',request=malformed)],initial))
add('backward-after-rollback','accepted',wit([rec('unknownRolledBack'),rec('committed',sample=66999,public=completed,events=['taskCompleted'])],before_work))
add('backward-after-commit','accepted',wit([rec(),rec('committed',sample=66999,public=denied,events=[])]))
add('backward-authority-revival-after-commit','rejected',wit([rec(),rec('committed',sample=66999,public=completed,events=['taskCompleted'])],before_work))
add('ordinary-unknown-choice-after-commit','rejected',wit([rec(),rec('unknownRolledBack',public=denied)]))
add('contract-version','unsupported_version',dict(uc,version=1))
add('contract-rule','contract_mismatch',dict(uc,rule='reset'))
add('contract-hash','contract_mismatch',dict(uc,contractC2Sha256='0'*64))
add('extra-property','noncanonical_schema',dict(uc,unexpected='discarded'))
add('initial-mismatch','rejected',dict(uc,initial=dict(initial,epoch=18)))
add('invalid-json','invalid_json','{"version":')
add('multivalued-json','invalid_json',json.dumps(uc)+json.dumps(ur))
# Wire-level ambiguity tests: any non-acceptance is required, exact rejection
# label may depend on parser hardening. Last value is a legal candidate.
raw=json.dumps(uc)
add('duplicate-version-conflicting','NONACCEPT',raw.replace('"version": 2','"version": 999, "version": 2',1))
add('duplicate-version-identical','NONACCEPT',raw.replace('"version": 2','"version": 2, "version": 2',1))
add('duplicate-decoded-key','NONACCEPT',raw.replace('"version": 2','"\\u0076ersion": 999, "version": 2',1))
add('duplicate-nested-status','NONACCEPT',raw.replace('"status": "claimed"','"status": "deleted", "status": "claimed"',1))
add('duplicate-nested-disposition','NONACCEPT',raw.replace('"choice": "unknownCommitted"','"choice": "unknownRolledBack", "choice": "unknownCommitted"',1))

add('duplicate-nested-escaped-proof-token','NONACCEPT',raw.replace('"token": 723','"\\u0074oken": 724, "token": 723',1))
add('duplicate-nested-proof-object','NONACCEPT',raw.replace('"proof": {','"proof": {"epoch": 18, "token": 999}, "proof": {',1))
add('legitimate-escaped-key','accepted',raw.replace('"version": 2','"\\u0076ersion": 2',1))
add('legitimate-escaped-value','accepted',raw.replace('"sealed-expiry-disposition"','"\\u0073ealed-expiry-disposition"',1))
add('legitimate-repeated-keys-separate-objects','accepted',raw)
add('legitimate-whitespace','accepted','   '+raw+'  ')
add('malformed-unclosed-object','invalid_json',raw[:-1])
add('malformed-nested-array','invalid_json',raw.replace('"workers": [','"workers": {',1))
add('malformed-escaped-key','invalid_json',raw.replace('"version": 2','"\\uZZZZersion": 2',1))
add('record-count-bound','inconclusive_bound',wit([rec()]*4097))
wire=''.join(raw+'\n' for _,_,raw in cases)
p=subprocess.run([str(binary)],input=wire,text=True,capture_output=True,timeout=60)
assert p.returncode==0,(p.returncode,p.stderr)
actual=[json.loads(line)['verdict'] for line in p.stdout.splitlines()]
assert len(actual)==len(cases)
results=[]
for (name,expected,_),verdict in zip(cases,actual):
    ok=(verdict!='accepted') if expected=='NONACCEPT' else verdict==expected
    results.append(dict(name=name,expected=expected,observed=verdict,pass_=ok))
print(json.dumps(dict(binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                       passed=sum(r['pass_'] for r in results),total=len(results),
                       cases=results),indent=2))
if not all(r['pass_'] for r in results):
    sys.exit(1)
