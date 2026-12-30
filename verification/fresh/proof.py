#!/usr/bin/env python3
"""Genuine proof producer for the fresh-proof coordinator job.
Runs checked-in verification/check.sh and retains exact checked kernel audit;
local diagnostic mode cannot emit a release manifest. No native trace is forged.
"""
from __future__ import annotations
import argparse,pathlib,re,subprocess,sys
import gate as g
import producer_common as common
P=pathlib.Path

def challenge_count(log):
    # One independently authored suite's actual positive/negative outcomes,
    # not a hardcoded inventory or a misleading sum of repeated tests.
    lines=re.findall(r'^([0-9]+)/([0-9]+) independent v3 binding/negative witness controls passed \(MODEL ONLY\)$',log,re.M)
    g.require(len(lines)==1 and lines[0][0]==lines[0][1] and 0<int(lines[0][0])<=1_000_000,'missing/ambiguous independent v3 challenge result')
    g.require(log.rstrip().endswith('Verification quick checks pass (model evidence; native adapter replay checked separately; release gates open)'),'complete model/historical gate marker missing')
    return int(lines[0][0])

def main():
    p=argparse.ArgumentParser();p.add_argument('--checkout',type=P,required=True);p.add_argument('--candidate',required=True);p.add_argument('--out',type=P,required=True);p.add_argument('--diagnostic',action='store_true');a=p.parse_args()
    try:
        root,ctx=common.context(a.checkout,a.candidate,a.diagnostic)
        out=common.outside(root,a.out);g.require(not out.exists(),'proof destination must be fresh');out.mkdir(parents=True,mode=0o700)
        audit=out/'audit.txt';log=out/'regression.log';e=common.env();e['PLASMA_PROOF_AUDIT_OUTPUT']=str(audit)
        with log.open('xb') as f:
            r=subprocess.run(['bash','verification/check.sh'],cwd=root,env=e,stdout=f,stderr=subprocess.STDOUT,timeout=1800)
        if r.returncode != 0 and log.stat().st_size <= 16*1024*1024:
            failures=re.findall(r'^Verification failed at check\.sh line ([0-9]+)$',log.read_text(errors='replace'),re.M)
            if failures: print('Verification failed at check.sh line '+failures[-1],file=sys.stderr)
        g.require(r.returncode==0,'complete model/historical verification failed')
        g.require(audit.is_file() and not audit.is_symlink() and 0<audit.stat().st_size<=g.MAX_MANIFEST,'checked audit missing/oversized')
        g.require(log.stat().st_size<=16*1024*1024,'regression log oversized');count=challenge_count(log.read_text())
        g.check_checkout(root,a.candidate)
        fields={'audit':audit.name,'auditSha256':g.digest(audit),'proofInventorySha256':g.digest(root/'verification/proof-inventory.tsv'),
                'auditCommand':'bash verification/check.sh (runs Spec/Audit.lean and tests/f9/Audit.lean, then checks exact proof inventory)',
                'historicalRegression':'pass','modelChallengeCount':count}
        proof={k:v for k,v in ctx.items() if k!='evidenceClass'};proof.update(kind='proof',jobName='fresh-proof',**fields)
        summary=g.check_proof(root,g.Manifest('proof',out,{},proof))
        if a.diagnostic:
            common.write_json(out/'diagnostic.json',{'evidenceClass':'local-model-diagnostic-not-release','candidate':a.candidate,'proof':summary,'regressionLogSha256':g.digest(log)})
        else:
            trust=common.trust_for_context(root,ctx)
            g.check_common(g.Manifest('proof',out,{'jobName':'fresh-proof'},proof),trust,ctx['contracts'],ctx['pins'],ctx['toolchain'])
            common.write_json(out/'manifest.json',proof)
        print(f"Proof producer checked {summary['audited']} named reports and {count} independent model challenge controls; "+('local diagnostic only' if a.diagnostic else 'same-run proof-format artifact (join still required)'))
    except (g.GateError,ValueError,OSError,subprocess.SubprocessError) as err:
        print('Proof producer blocked: '+str(err),file=sys.stderr);return 1
    return 0
if __name__=='__main__':raise SystemExit(main())
