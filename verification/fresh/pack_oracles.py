#!/usr/bin/env python3
"""Build and package exact required Lean oracle products once in fresh-build.
This produces a product fragment, not a complete native/browser/OCI manifest.
"""
from __future__ import annotations
import argparse,os,pathlib,shutil,subprocess,sys,tomllib
import gate as g
import producer_common as common
P=pathlib.Path

def targets(root):
    policy=g.read_json(root/'verification/fresh/policy.json')
    expected={n for n,kind in policy['requiredBuildProducts'].items() if kind=='lean-oracle'}
    declared=tomllib.loads((root/'verification/lakefile.toml').read_text()).get('lean_exe',[])
    names=[d['name'] for d in declared];g.require(len(names)==len(set(names)),'duplicate Lake executable name')
    g.require(bool(expected) and all(g.safe(n) for n in expected) and expected<=set(names),'required oracle missing from Lake package')
    return sorted(expected)

def main():
    p=argparse.ArgumentParser();p.add_argument('--checkout',type=P,required=True);p.add_argument('--candidate',required=True);p.add_argument('--out',type=P,required=True);p.add_argument('--diagnostic',action='store_true');a=p.parse_args()
    try:
        root,ctx=common.context(a.checkout,a.candidate,a.diagnostic);out=common.outside(root,a.out);out.mkdir(parents=True,exist_ok=True,mode=0o700)
        fragment=out/('lean-products.diagnostic.json' if a.diagnostic else 'lean-products.json');dest=out/'oracles';g.require(not dest.exists() and not dest.is_symlink() and not fragment.exists() and not fragment.is_symlink(),'Lean product output already exists')
        names=targets(root);r=subprocess.run(['lake','--wfail','build',*names],cwd=root/'verification',env=common.env(),timeout=1800)
        g.require(r.returncode==0,'required Lean oracle build failed')
        g.check_checkout(root,a.candidate);dest.mkdir(mode=0o700);products={}
        for name in names:
            source=g.under(root/'verification',f'.lake/build/bin/{name}');g.require(os.access(source,os.X_OK),'oracle not executable')
            digest=g.digest(source);target=dest/name
            with source.open('rb') as f,target.open('xb') as out_file:shutil.copyfileobj(f,out_file)
            target.chmod(0o700);g.check_sha(target,digest);products[name]={'kind':'lean-oracle','path':'oracles/'+name,'sha256':digest}
        g.check_checkout(root,a.candidate)
        if not a.diagnostic:common.trust_for_context(root,ctx)
        common.write_json(fragment,dict(ctx,kind='lean-products',products=products))
        print(f'Packed {len(products)} independently hashed Lean oracle products; '+('local diagnostic fragment only' if a.diagnostic else 'merge verified fragment into fresh-build manifest'))
    except (g.GateError,ValueError,OSError,subprocess.SubprocessError) as err:
        print('Lean artifact producer blocked: '+str(err),file=sys.stderr);return 1
    return 0
if __name__=='__main__':raise SystemExit(main())
