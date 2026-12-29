#!/usr/bin/env python3
"""Independent held-out, untrusted input challenges to fresh gate d8b129c.
Synthetic provenance only, no release verdict asserted. Unexpected acceptances
are preserved, not reclassified as pass.
"""
import copy, importlib.util, json, pathlib, sys, tempfile, hashlib, io, tarfile
ROOT=pathlib.Path(sys.argv[1]).resolve()
spec=importlib.util.spec_from_file_location('f16_gate',ROOT/'verification/fresh/gate.py')
g=importlib.util.module_from_spec(spec);sys.modules[spec.name]=g;spec.loader.exec_module(g)
contracts,pins,toolchain=g.pins_for(ROOT)
S='1'*40
case={'traceRunId':'heldout-run','layer':'clientCapture','backend':'sqlite','artifactSha256':'2'*64,'traceToolchain':'synthetic reviewer only','recordCount':5}
trust={'candidate':S}
head=dict(version=1,runId=case['traceRunId'],layer=case['layer'],backend=case['backend'],productSha=S,verificationSha=S,binarySha256=case['artifactSha256'],contractSha256=[[k,contracts[k]] for k in sorted(g.TRACE_CONTRACTS)],toolchain=case['traceToolchain'])
caller=dict(principal=11,actor=22,authEpoch=33)
def row(seq,kind,oid,operation,who=None,knowledge=None,after=(),args=None,observation=None):
 return dict(header=head,sequence=seq,kind=kind,opId=oid,caller=who,operation=operation,args=args or {},observation=observation or {},knowledge=knowledge,decisionTime=None,happensAfter=list(after))
base=[row(1,'invocation','a','message.create',caller,args={'text':'synthetic heldout'}),
      row(2,'response','a','message.create',caller,'success',observation={'message':{'id':1}}),
      row(3,'invocation','b','message.read',caller,after=('a',),args={'id':1}),
      row(4,'response','b','message.read',caller,'success',observation={'message':{'id':1}}),
      row(5,'durableReadback','snap','readback',after=('a','b'),observation={'messages':[{'id':1}]})]
def check_trace(root,name,fn,expected):
 rows=copy.deepcopy(base);fn(rows);path=root/(name+'.jsonl');path.write_text(''.join(json.dumps(x)+'\n' for x in rows))
 try:
  result=g.trace_headers(path,{**case,'recordCount':len(rows)},trust,contracts);observed='accept';detail=result
 except (g.GateError,KeyError,ValueError,TypeError) as e:
  observed='reject';detail=str(e)
 return dict(id=name,expected=expected,observed=observed,match=expected==observed,detail=detail,inputSha256=g.digest(path))
def fake_oci(root):
 # Descriptor hashes a manifest blob that references no config/layers and is
 # not a complete OCI image. No tar path traversal or corrupt digest needed.
 p=root/'no-image.tar';blob=b'{"schemaVersion":2}';d=hashlib.sha256(blob).hexdigest()
 idx=json.dumps({'manifests':[{'digest':'sha256:'+d}]}).encode()
 with tarfile.open(p,'w') as t:
  for n,b in [('index.json',idx),('blobs/sha256/'+d,blob)]:
   m=tarfile.TarInfo(n);m.size=len(b);t.addfile(m,io.BytesIO(b))
 try:g.verify_oci(p,d);observed='accept';detail='incomplete manifest and no image config/layers accepted'
 except g.GateError as e:observed='reject';detail=str(e)
 return dict(id='oci-missing-config-and-layers',expected='reject',observed=observed,match=observed=='reject',detail=detail,inputSha256=g.digest(p))
def main():
 with tempfile.TemporaryDirectory() as raw:
  r=pathlib.Path(raw)
  checks=[
    ('baseline',lambda x:None,'accept'),
    ('response-before-invocation',lambda x:(x[0].update(kind='response',knowledge='success'),x[1].update(kind='invocation',knowledge=None)),'reject'),
    ('response-operation-mismatch',lambda x:x[1].update(operation='task.complete'),'reject'),
    ('caller-identity-substitution',lambda x:x[1].update(caller={'actor':999,'principal':999,'authEpoch':33}),'reject'),
    ('malformed-caller-value',lambda x:x[0].update(caller='not-a-caller'),'reject'),
    ('future-causal-cycle',lambda x:x[0].update(happensAfter=['b']),'reject'),
    ('causal-cycle-through-readback',lambda x:x[0].update(happensAfter=['snap']),'reject'),
    ('duplicate-nonoperation-id',lambda x:x[4].update(opId='a',happensAfter=['b']),'reject'),
    ('empty-durable-readback',lambda x:x[4].update(observation={}),'reject'),
    ('invented-predecessor',lambda x:x[4].update(happensAfter=['missing']),'reject')]
  results=[check_trace(r,*v) for v in checks]+[fake_oci(r)]
  policy=json.load(open(ROOT/'verification/fresh/policy.json'))
  print(json.dumps({'gateCommit':'d8b129c858d4fe53c1f23257aa6d9717f3825e44','syntheticOnly':True,'gatePolicyRequiredCaptures':len(policy['requiredCaptures']),'registeredCaptureHandlers':sum(isinstance(v['handler'],dict) for v in policy['requiredCaptures'].values()),'registeredChallengeHandlers':sum(isinstance(v['handler'],str) for v in policy['requiredChallenges'].values()),'results':results},indent=2))
if __name__=='__main__':main()
