#!/usr/bin/env python3
"""Shared checks for genuine local/CI proof and Lean build producers.
Only authenticated coordinator workflow outputs confer same-S release trust.
"""
from __future__ import annotations
import json,os,pathlib,re,subprocess
import gate as g
P=pathlib.Path

def context(checkout,candidate,diagnostic):
    root=checkout.resolve();g.require(root==P(__file__).resolve().parents[2],'producer source differs from checkout')
    g.check_checkout(root,candidate)
    contracts,pins,toolchain=g.pins_for(root)
    lean=subprocess.check_output(['lean','--version'],text=True,timeout=10).strip()
    lake=subprocess.check_output(['lake','--version'],text=True,timeout=10).strip()
    g.require(re.fullmatch(r'Lean \(version 4\.19\.0, .*commit 6caaee842e94, Release\)',lean) is not None,'wrong Lean kernel')
    g.require(lake=='Lake version 5.0.0-6caaee8 (Lean version 4.19.0)','wrong Lake version')
    row={'schemaVersion':1,'productSha':candidate,'verificationSha':candidate,'checkoutSha':candidate,
         'repository':'ogdakke/plasma','contracts':contracts,'pins':pins,'toolchain':toolchain,'status':'pass'}
    if diagnostic:return root,{**row,'evidenceClass':'local-model-diagnostic','runId':None,'runAttempt':None}
    if is_private_runner():
        return private_context(root,candidate)
    for key,value in {'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':'ogdakke/plasma','GITHUB_SHA':candidate,'GITHUB_REF':'refs/heads/main'}.items():
        g.require(os.environ.get(key)==value,'not exact main CI context: '+key)
    for key,label in (('GITHUB_RUN_ID','runId'),('GITHUB_RUN_ATTEMPT','runAttempt')):
        raw=os.environ.get(key,'');g.require(re.fullmatch('[1-9][0-9]{0,18}',raw) is not None,'invalid CI run/attempt');row[label]=int(raw)
    return root,row

def is_private_runner():
    # Do not silently downgrade an incomplete private context to public v1.
    return os.environ.get('GITHUB_REPOSITORY')==g.PRIVATE_REPOSITORY

def private_context(root,candidate):
    import private_context as private
    checked,ctx,verifier=private.context(root,candidate)
    verifier.verify_private_repo()
    return checked,ctx

def trust_for_context(root,ctx):
    trust={'candidate':ctx['productSha'],'runId':ctx['runId'],'runAttempt':ctx['runAttempt'],'repository':'ogdakke/plasma'}
    if ctx['schemaVersion']==2:
        checked,current=private_context(root,ctx['productSha'])
        g.require(checked==root and current==ctx,'private producer context changed')
        trust.update(schemaVersion=2,artifacts={},**{k:ctx[k] for k in g.PRIVATE_FIELDS})
    return trust

def outside(root,out):
    out=out.absolute();g.require(not out.is_symlink() and not out.resolve().is_relative_to(root),'producer destination in checkout or symlink')
    return out

def env():
    # No CI token, OAuth or deployment credential is inherited by test commands.
    e={k:os.environ[k] for k in ('PATH','HOME','LANG','LC_ALL','TMPDIR','XDG_CACHE_HOME') if k in os.environ}
    e['PYTHONDONTWRITEBYTECODE']='1';return e

def write_json(path,row):
    g.require(not path.is_symlink(),'output symlink refused')
    with path.open('x') as out:out.write(json.dumps(row,sort_keys=True,indent=2)+'\n')
