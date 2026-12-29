#!/usr/bin/env python3
"""Private synthetic F14 producer and independent exact replay.

Only registered bounded case mappings with actual native artifact and real
client/observer are executed. Unknown handlers stay absent, never passed.
Raw fixture traces only; no database, helper logs, credential or browser
session files are copied to the private artifact output.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import gate as g
import private_context as private
import producer_common as common
import private_partial_join as partial

CLIENTS='verification/Capture/Clients/'

def selected(policy):
    return {i:r for i,r in policy['requiredCaptures'].items() if r['captureJob']=='f14' and isinstance(r.get('handler'),dict)}

def script_for(rule):
    client=rule['client'];scenario=rule['scenario']
    if client=='http' and scenario=='task-lifecycle':return 'task_capture.py',[]
    if client in ('browser','http'):
        return 'capture.py',['--client',client,'--scenario',scenario]
    if client in ('mcp-http','mcp-stdio','stdio') and scenario=='message-roundtrip':
        return ('mcp_message_capture.py' if client=='mcp-http' else 'stdio_message_capture.py'),['--sdk-root']
    if client=='cli' and scenario=='task-lifecycle':return 'cli_task_capture.py',[]
    if client=='cli' and scenario in ('message-roundtrip','restart-readback'):return 'cli_message_capture.py',['--scenario',scenario]
    raise g.GateError('registered F14 case has no actual producer mapping')

def environment():
    # Wrapper needs authenticated GitHub metadata; the reviewed wrappers in
    # turn MUST strip all metadata/token before native/SDK/browser children.
    approved=('GITHUB_ACTIONS','GITHUB_REPOSITORY','GITHUB_REPOSITORY_ID','GITHUB_SHA','GITHUB_REF',
              'GITHUB_WORKFLOW_REF','GITHUB_WORKFLOW_SHA','GITHUB_EVENT_NAME','GITHUB_RUN_ID','GITHUB_RUN_ATTEMPT',
              'GITHUB_TOKEN','PLASMA_PRIVATE_REPO_ID','PLASMA_FIXTURE_SCOPE','PLASMA_SOURCE_SHA')
    return {**common.env(),**{k:os.environ[k] for k in approved if k in os.environ}}

def load_build(root,ctx,verifier,build_dir):
    desc=partial.descriptor(ctx,'build','fresh-build','BUILD');trust=private.derive(ctx['productSha']);trust['artifacts']={'build':desc}
    row=partial.authenticate(verifier,desc,build_dir,'manifest.json');m=g.Manifest('build',build_dir,desc,row)
    g.check_common(m,trust,ctx['contracts'],ctx['pins'],ctx['toolchain'])
    policy=g.read_json(root/'verification/fresh/policy.json');products=g.product_index(m,policy)
    for key,(item,path) in products.items():
        if item['kind'] in {'lean-oracle','native-release','native-mutant','native-fixture-baseline'}:path.chmod(0o700)
    return m,products,policy,trust

def capture_one(root,ctx,verifier,products,trust,rule,ident,build_dir,desc_file,output,scratch,venv,pg,sdk,cli=None,node_sha=None):
    script,extra=script_for(rule);source=g.under(root,CLIENTS+script)
    backend=rule['backend'];g.require(backend in ('sqlite','postgres'),'unsupported F14 backend')
    args=[sys.executable,str(source),'--checkout',str(root),'--revision',ctx['productSha'],
          '--fixture-venv',str(venv),'--scratch',str(scratch),'--out',str(output),
          '--backend',backend,'--build-dir',str(build_dir),'--build-trust',str(desc_file)]
    if backend=='postgres':args+=['--pg-native',str(pg)]
    if extra==['--sdk-root']:extra=extra+[str(sdk)]
    if rule['client']=='cli':
        g.require(cli is not None and cli.is_dir() and g.is_sha(node_sha),'exact installed CLI bundle and official Node hash missing')
        extra+=['--client-root',str(cli),'--node-sha256',node_sha]
    args+=extra
    verifier.verify_private_repo()
    # Suppress all fixture stdout/stderr (never include in published artifact).
    proc=subprocess.run(args,cwd=root,env=environment(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=300)
    g.require(proc.returncode==0,'actual registered F14 capture failed: '+ident)
    m=g.Manifest('f14',output,{'jobName':'fresh-f14'},g.read_json(g.under(output,'manifest.json')))
    g.check_common(m,trust,ctx['contracts'],ctx['pins'],ctx['toolchain'])
    g.fields(m.data,g.manifest_common(m)|{'cases'},'F14 case fragment')
    cases=g.by_id(m);g.require(set(cases)=={ident},'capture returned unexpected case')
    case=cases[ident];trace,counts=g.check_capture(m,case,rule,trust,ctx['contracts'],products)
    g.require(counts.get('durableReadback',0)>0,'independent durable readback missing')
    return case,trace

def capture(root,ctx,verifier,build_dir,out,scratch,venv,pg,sdk,cli=None,node_sha=None):
    build,products,policy,trust=load_build(root,ctx,verifier,build_dir)
    cases=selected(policy);g.require(bool(cases),'no reviewed F14 cases registered')
    if any(v['client']=='cli' for v in cases.values()):g.require(cli is not None and cli.is_dir() and not cli.is_relative_to(root) and g.is_sha(node_sha),'CLI bundle/Node pin required')
    out.mkdir(mode=0o700);g.require(scratch.is_dir() and not scratch.is_relative_to(root),'fresh external scratch required')
    rows=[];runs=set()
    with tempfile.TemporaryDirectory(prefix='private-f14-',dir=scratch) as fresh:
        tmp=Path(fresh);desc=tmp/'build-trust.json';common.write_json(desc,build.trusted)
        for ident,rule in sorted(cases.items()):
            g.require(g.safe(ident),'invalid case ID');local=tmp/ident;local.mkdir(mode=0o700);work=local/'work';work.mkdir(mode=0o700)
            row,trace=capture_one(root,ctx,verifier,products,trust,rule,ident,build_dir,desc,local/'capture',work,venv,pg,sdk,cli,node_sha)
            g.require(row['traceRunId'] not in runs,'duplicate independent trace run ID');runs.add(row['traceRunId'])
            name=ident+'.jsonl';dest=out/name
            with trace.open('rb') as src,dest.open('xb') as dst:shutil.copyfileobj(src,dst)
            g.check_sha(dest,row['traceSha256']);rows.append(dict(row,trace=name))
            print('Actual selected F14 case captured:',ident,flush=True)
    verifier.verify_private_repo();g.check_private_source(root,trust)
    m=dict(ctx,kind='f14',jobName='fresh-f14',cases=rows)
    common.write_json(out/'manifest.json',m)


def bounds_for(trace,counts):
    samples=[]
    with trace.open('rb') as f:
        for line in f:
            row=g.strict_json(line);dt=row['decisionTime']
            if dt is not None:samples.append((dt['lower'],dt['upper']))
    row={'recordCount':sum(counts.values()),'observedCounts':counts,
         'scope':'selected bounded registered case only','decisionIntervalsObserved':len(samples)}
    if samples:row.update(decisionIntervalLower=min(x[0] for x in samples),decisionIntervalUpper=max(x[1] for x in samples))
    return row

def replay(root,ctx,verifier,build_dir,capture_dir,out):
    build,products,policy,trust=load_build(root,ctx,verifier,build_dir)
    desc=partial.descriptor(ctx,'f14','fresh-f14','F14');trust['artifacts']['f14']=desc
    raw=partial.authenticate(verifier,desc,capture_dir,'manifest.json');cm=g.Manifest('f14',capture_dir,desc,raw)
    g.check_common(cm,trust,ctx['contracts'],ctx['pins'],ctx['toolchain']);g.fields(cm.data,g.manifest_common(cm)|{'cases'},'F14 manifest')
    cases=g.by_id(cm);expected=selected(policy);g.require(set(cases)==set(expected),'registered F14 case coverage mismatch')
    out.mkdir(mode=0o700);rows=[];runs=set()
    for ident,c in sorted(cases.items()):
        req=expected[ident];trace,counts=g.check_capture(cm,c,req,trust,ctx['contracts'],products)
        g.require(c['traceRunId'] not in runs,'duplicate independent capture run');runs.add(c['traceRunId'])
        handler=req['handler'];g.fields(handler,{'path','modelFiles','oracleArtifact'},'registered handler')
        oracle_row,oracle=products[handler['oracleArtifact']];g.require(oracle_row['kind']=='lean-oracle','wrong replay oracle kind');oracle.chmod(0o700)
        witness=out/(ident+'.witness.json');assumptions=out/(ident+'.assumptions.json')
        args=['--trace',trace,'--witness',witness,'--oracle',oracle,'--case',ident]
        verifier.verify_private_repo();result=g.run_registered(root,handler['path'],[*args,'--prepare'])
        g.require(result.get('id')==ident and result.get('verdict')=='accepted' and result.get('traceSha256')==c['traceSha256'] and g.text(result.get('reason')),'actual registered replay rejected')
        g.check_sha(witness,result['witnessSha256'])
        models={p:g.digest(g.under(root,p)) for p in handler['modelFiles']}
        common.write_json(assumptions,{'case':ident,'handler':handler['path'],'oracleArtifact':handler['oracleArtifact'],
                          'scope':'selected synthetic actual trace; no unobserved operation inferred, no universal native proof',
                          'limitations':'registered handler model assumptions and bounded scenario; missing histories remain unsupported',
                          'observedBounds':bounds_for(trace,counts)})
        rows.append(dict(id=ident,captureJob='f14',captureManifestSha256=desc['manifestSha256'],traceRunId=c['traceRunId'],traceSha256=c['traceSha256'],
                         artifactSha256=c['artifactSha256'],adapter=c['adapter'],adapterVersion=c['adapterVersion'],handler=handler['path'],handlerSha256=g.digest(g.under(root,handler['path'])),
                         modelFiles=models,oracleArtifact=handler['oracleArtifact'],oracleSha256=oracle_row['sha256'],witness=witness.name,witnessSha256=result['witnessSha256'],
                         assumptions=assumptions.name,assumptionsSha256=g.digest(assumptions),bounds=bounds_for(trace,counts),verdict=result['verdict'],reason=result['reason'],
                         command='registered actual raw-to-witness reconstruction and independent Lean oracle rerun',relatedArtifacts=c['relatedArtifacts']))
        # Actual checked independent rerun, not only the prepare verdict.
        rr=g.Manifest('replay',out,{},dict(ctx,kind='replay',jobName='fresh-replay',cases=rows))
        g.check_replay(root,rr,rows[-1],cm,c,trace,req,products)
        print('Actual selected F14 replay accepted:',ident,flush=True)
    verifier.verify_private_repo();g.check_private_source(root,trust)
    common.write_json(out/'manifest.json',dict(ctx,kind='replay',jobName='fresh-replay',cases=rows))


def main():
    p=argparse.ArgumentParser();p.add_argument('mode',choices=('capture','replay'))
    for x in ('checkout','build-dir','out'):p.add_argument('--'+x,type=Path,required=True)
    p.add_argument('--candidate',required=True)
    for x in ('scratch','fixture-venv','pg-native','sdk-root','capture-dir','cli-root'):p.add_argument('--'+x,type=Path)
    p.add_argument('--cli-node-sha256');a=p.parse_args();root,ctx,verifier=private.context(a.checkout,a.candidate)
    build=common.outside(root,a.build_dir);out=common.outside(root,a.out)
    g.require(build.is_dir() and not out.exists(),'external artifact directories required')
    if a.mode=='capture':
        g.require((a.cli_root is None)==(a.cli_node_sha256 is None),'paired CLI bundle/Node SHA required')
        g.require(a.capture_dir is None and all(x is not None for x in (a.scratch,a.fixture_venv,a.pg_native,a.sdk_root)),'capture dependency missing')
        capture(root,ctx,verifier,build,out,common.outside(root,a.scratch),a.fixture_venv.resolve(strict=True),a.pg_native.resolve(strict=True),a.sdk_root.resolve(strict=True),None if a.cli_root is None else common.outside(root,a.cli_root),a.cli_node_sha256)
    else:
        g.require(a.capture_dir is not None and all(x is None for x in (a.scratch,a.fixture_venv,a.pg_native,a.sdk_root,a.cli_root,a.cli_node_sha256)),'replay must be independent of native fixture dependencies')
        replay(root,ctx,verifier,build,common.outside(root,a.capture_dir),out)
if __name__=='__main__':
    try:main()
    except (g.GateError,KeyError,ValueError,TypeError,OSError,subprocess.SubprocessError) as exc:
        # Categorical errors only, never raw fixture output/token.
        print('Private selected F14 capture/replay blocked: '+type(exc).__name__,file=sys.stderr);raise SystemExit(2)
