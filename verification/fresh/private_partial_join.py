#!/usr/bin/env python3
"""Independent actual private proof and build-fragment join. Never a release verdict."""
import argparse
import os
from pathlib import Path
import sys
import gate as g
import private_context as private
import producer_common as common
import browser_static
import pack_oracles

def descriptor(ctx,slot,job,prefix):
    aid=os.environ[prefix+'_ID'];archive=os.environ[prefix+'_ARCHIVE'].removeprefix('sha256:');manifest=os.environ[prefix+'_MANIFEST']
    g.require(aid.isascii() and aid.isdecimal() and int(aid)>0 and g.is_sha(archive) and g.is_sha(manifest),'invalid trusted direct needs descriptor')
    return {'jobName':job,'artifactId':int(aid),'name':f"plasma-private-fresh-{slot}-{ctx['productSha']}-{ctx['runId']}-{ctx['runAttempt']}",'archiveSha256':archive,'manifestSha256':manifest}

def authenticate(verifier,desc,root,manifest_name):
    verifier.verify(desc)
    path=g.under(root,manifest_name);g.check_sha(path,desc['manifestSha256']);return g.read_json(path)

def verify_lean(root,fragment,ctx,row):
    g.fields(row,set(ctx)|{'kind','products'},'private Lean fragment')
    g.require(row['kind']=='lean-products' and all(row[k]==v for k,v in ctx.items()),'private Lean context mismatch')
    entries=g.obj(row['products'],'Lean products');g.require(set(entries)==set(pack_oracles.targets(root)),'Lean inventory mismatch')
    for key,value in entries.items():
        g.fields(value,{'kind','path','sha256'},'Lean product')
        g.require(value['kind']=='lean-oracle' and value['path']=='oracles/'+key,'Lean product identity mismatch');g.check_sha(g.under(fragment,value['path']),value['sha256'])
    return len(entries)

def main():
    p=argparse.ArgumentParser();p.add_argument('--checkout',type=Path,required=True);p.add_argument('--candidate',required=True);p.add_argument('--artifacts',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    root,ctx,verifier=private.context(a.checkout,a.candidate);trust=private.derive(a.candidate)
    artifacts=a.artifacts.resolve();g.require(not artifacts.is_relative_to(root),'artifact directory in source checkout')
    proof_dir=artifacts/'proof';lean_dir=artifacts/'lean';browser_dir=artifacts/'browser'
    proof=descriptor(ctx,'proof','fresh-proof','PROOF');lean=descriptor(ctx,'lean-products','fresh-proof','LEAN');browser=descriptor(ctx,'browser-products','fresh-browser-build','BROWSER')
    proof_row=authenticate(verifier,proof,proof_dir,'manifest.json');m=g.Manifest('proof',proof_dir,proof,proof_row)
    g.check_common(m,trust,ctx['contracts'],ctx['pins'],ctx['toolchain']);proof_result=g.check_proof(root,m)
    lean_row=authenticate(verifier,lean,lean_dir,'lean-products.json');oracle_count=verify_lean(root,lean_dir,ctx,lean_row)
    authenticate(verifier,browser,browser_dir,'browser-products.json')
    static=browser_static.verify_fragment(browser_dir/'browser-products.json',g.under(browser_dir,'web.tar'),ctx)
    verifier.verify_private_repo();g.check_private_source(root,trust)
    common.write_json(common.outside(root,a.out),{'candidate':a.candidate,'runnerSha':ctx['runnerSha'],'runId':ctx['runId'],'runAttempt':ctx['runAttempt'],'proofAudited':proof_result['audited'],'oracleCount':oracle_count,'browserStaticSha256':static['sha256'],'fullReleaseGate':'not-evaluated'})
    print('Independent private proof, Lean fragment and browser-static product join passed (partial, not release)')
if __name__=='__main__':
    try:main()
    except (g.GateError,KeyError,ValueError,TypeError,OSError) as exc:
        print('Private partial join blocked: '+type(exc).__name__,file=sys.stderr);raise SystemExit(2)
