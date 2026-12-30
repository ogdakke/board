#!/usr/bin/env python3
"""Actual OCI clean install and native restart on isolated synthetic data.
Caller independently authenticates the same-run build artifact. Local
exercise() on a historical image is diagnostic only, never release QA.
"""
from __future__ import annotations
import argparse, json, os, pathlib, re, secrets, subprocess, sys, tarfile, tempfile, time
import gate as g
import producer_common as common
import oci_producer as o
P=pathlib.Path
def run(args,env,seconds=60,inp=None):
    p=subprocess.run(args,env=env,input=inp,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=seconds)
    g.require(p.returncode==0,'isolated Docker operation failed: '+args[1])
    g.require(len(p.stdout)<=2*1024*1024,'oversized synthetic fixture response')
    return p.stdout
def google_fixture(root,dest):
    src=g.under(root,'tests/a2/helper_fixture.py').read_text()
    old='        if (method, url) == ("GET", self.jwks) and self.key is not None:\n            return {"keys": [self.key.as_dict(private=False)]}'
    new='        if (method, url) == ("GET", self.jwks):\n            if self.key is not None:\n                return {"keys": [self.key.as_dict(private=False)]}\n            return {"keys": [json.loads((root / "ready-jwk.json").read_text())]}'
    log='(root / "exchanges.log")'
    g.require(src.count(old)==1 and src.count(log)==1,'signed Google fixture source changed; review synthetic patch')
    dest.write_text(src.replace(old,new).replace(log,'Path("/tmp/plasma-oci-fixture-exchanges.log")'));dest.chmod(0o644)
def wait_health(cid,env):
    deadline=time.monotonic()+60
    while time.monotonic()<deadline:
        state=run(['docker','inspect','--format','{{.State.Running}}',cid],env,seconds=5).decode().strip()
        g.require(state=='true','synthetic native listener exited before readiness')
        q=subprocess.run(['docker','exec',cid,'curl','--fail','--silent','--max-time','2','--header','Host: plasma-oci.test','http://127.0.0.1:8080/health/ready'],env=env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5)
        if q.returncode==0:return
        time.sleep(0.25)
    raise g.GateError('synthetic native listener readiness timeout')
def cleanup_exact(kind,name,label,env):
    if kind=='container':
        run(['docker','rm','--force',name],env,seconds=30)
        return
    actual=run(['docker',kind,'inspect','--format','{{index .Labels "io.plasma.clean-install"}}',name],env).decode().strip()
    g.require(actual==label,'refusing cleanup of nonfixture resource')
    run(['docker',kind,'rm',name],env)
def exercise(root,archive,candidate,expected_archive,expected_image,board,lib,lib_version,web,web_sha,log):
    g.check_sha(archive,expected_archive);g.check_sha(web,web_sha)
    tree=g.browser_static_tree_sha(web)
    tag=o.exported_tag(archive,candidate)
    digest,cfg=o.archive_identity(archive,tag,candidate,board,lib,tree)
    g.require(digest==expected_image,'unexpected selected OCI image')
    with tarfile.open(web,'r:') as t:
        members=t.getmembers();g.require(all(m.isfile() for m in members),'unsafe static artifact');static=(tree,len(members),sum(m.size for m in members))
    token=secrets.token_hex(6);prefix='plasma-oci-clean-'+token
    label='io.plasma.clean-install='+token
    net=prefix+'-net';vols={k:prefix+'-'+k for k in ('data','providers','client')}
    cid=None;created=[];loaded=False
    def mark(line):
        print(line,flush=True)
        with log.open('a') as f:f.write(line+'\n')
    with tempfile.TemporaryDirectory(prefix='oci-clean-',dir=log.parent) as td:
        scratch=P(td);env=o.docker_env(scratch)
        g.require(not o.tag_exists(tag,env),'OCI clean install requires previously absent image tag')
        try:
            run(['docker','image','load','--input',str(archive)],env,seconds=300);loaded=True
            ident=run(['docker','image','inspect','--format','{{.Id}}',tag],env).decode().strip()
            g.require(ident in ('sha256:'+digest,cfg),'loaded OCI image identity differs')
            o.image_readback(tag,env,scratch,board,lib,lib_version,static)
            mark('ACTUAL OCI LOAD, NONROOT PROVIDERS, EXACT NATIVE/LIBPQ/STATIC BYTES PASS')
            for kind,name in [('network',net),*[('volume',v) for v in vols.values()]]:
                check=subprocess.run(['docker',kind,'inspect',name],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
                g.require(check.returncode!=0,'synthetic resource name already exists')
            args=['docker','network','create','--internal','--label',label,net]
            run(args,env);created.append(('network',net))
            for v in vols.values():
                run(['docker','volume','create','--label',label,v],env);created.append(('volume',v))
                actual=run(['docker','volume','inspect','--format','{{index .Labels "io.plasma.clean-install"}}',v],env).decode().strip()
                g.require(actual==token,'synthetic volume ownership mismatch')
            helper=scratch/'google-fixture.py';google_fixture(root,helper)
            client=scratch/'client.py';o.copy_file(g.under(root,'verification/fresh/oci_clean_client.py'),client,1024*1024)
            seed="""set -eu; umask 077
cp -a /opt/board/providers/. /seed/providers/
cp /seed/providers/google/helper.py /seed/providers/google/provider.py
install -m 0644 /fixture-helper /seed/providers/google/helper.py
/seed/providers/google/venv/bin/python -I -B -c 'import json;from joserfc.jwk import RSAKey;print(json.dumps(RSAKey.generate_key(2048,parameters={"kid":"oci-ready-fixture"}).as_dict(private=False)))' > /seed/providers/google/ready-jwk.json
chmod 0644 /seed/providers/google/ready-jwk.json
chown -R root:root /seed/providers
chmod -R a+rX,go-w /seed/providers
chown 10001:10001 /seed/data /seed/client
chmod 0700 /seed/data /seed/client
test -z "$(find /seed/providers -type l -print -quit)"
"""
            run(['docker','run','--rm','--network','none','--read-only','--security-opt','no-new-privileges','--user','0:0',
                 '--label',label,'--mount',f'type=volume,source={vols["providers"]},target=/seed/providers',
                 '--mount',f'type=volume,source={vols["data"]},target=/seed/data',
                 '--mount',f'type=volume,source={vols["client"]},target=/seed/client',
                 '--mount',f'type=bind,source={helper},target=/fixture-helper,readonly',
                 '--entrypoint','/bin/sh',tag,'-ec',seed],env,seconds=90)
            # All credentials below are new throwaway fixture values in an
            # isolated volume/network. Not read from any user environment.
            config={
                'BOARD_DATA_DIR':'/var/lib/plasma','BOARD_DB_DRIVER':'sqlite','BOARD_STORAGE_DRIVER':'local',
                'BOARD_MODE':'single','BOARD_BIND':'0.0.0.0','BOARD_PORT':'8080','BOARD_PUBLIC_URL':'https://plasma-oci.test',
                'BOARD_MIGRATIONS':'check','BOARD_AUTH_PROVIDER_ROOT':'/fixture/providers','BOARD_MCP_ENABLED':'false',
                'BOARD_WEB_ROOT':'/opt/board/web','BOARD_GOOGLE_CLIENT_ID':'oci-fixture.apps.googleusercontent.com',
                'BOARD_GOOGLE_CLIENT_SECRET':secrets.token_urlsafe(32),'BOARD_AUTH_SESSION_KEY':secrets.token_urlsafe(32),
                'BOARD_AUTH_CURSOR_KEY':secrets.token_urlsafe(32),'BOARD_REQUEST_TIMEOUT_SECONDS':'30','BLOOD_WORKERS':'4'
            }
            envfile=scratch/'synthetic.env';envfile.write_text(''.join(f'{k}={v}\n' for k,v in config.items()));envfile.chmod(0o600)
            common_args=['--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--label',label,
                '--tmpfs','/tmp:rw,nosuid,nodev,noexec,size=128m,mode=1777',
                '--mount',f'type=volume,source={vols["data"]},target=/var/lib/plasma',
                '--mount',f'type=volume,source={vols["providers"]},target=/fixture/providers,readonly',
                '--env-file',str(envfile)]
            run(['docker','run','--rm','--network','none',*common_args,'-e','BOARD_MIGRATIONS=auto',tag,'migrate'],env,seconds=60)
            proof=run(['docker','run','--rm','--network','none',*common_args,tag,'bootstrap-owner'],env,seconds=60).strip()
            g.require(0<len(proof)<1024,'synthetic owner enrollment did not return proof')
            app=prefix+'-app'
            cid=run(['docker','run','--detach','--init','--name',app,'--network',net,'--network-alias','plasma-app',*common_args,tag,'serve'],env).decode().strip()
            g.require(re.fullmatch('[0-9a-f]{64}',cid) is not None,'synthetic app container identity')
            wait_health(cid,env);mark('ACTUAL FRESH SQLITE LOCAL CONTAINER HEALTH READY')
            cli=['docker','run','--rm','--network',net,'--read-only','--cap-drop','ALL',
                 '--security-opt','no-new-privileges','--label',label,
                 '--mount',f'type=volume,source={vols["client"]},target=/fixture-state',
                 '--mount',f'type=bind,source={client},target=/fixture-client.py,readonly',
                 '--entrypoint','python3']
            observed=run([*cli,'-i',tag,'-I','-B','/fixture-client.py','first'],env,seconds=90,inp=proof).decode().strip()
            g.require(observed=='ACTUAL_CLEAN_CONTAINER_SIGNED_LOGIN_STATIC_THREAD_TASK_AND_UNAUTHORIZED_DENIAL_PASS','unexpected synthetic client result')
            mark(observed)
            run(['docker','stop','--time','30',cid],env,seconds=45)
            run(['docker','start',cid],env,seconds=30)
            wait_health(cid,env)
            observed=run([*cli,tag,'-I','-B','/fixture-client.py','verify'],env,seconds=90).decode().strip()
            g.require(observed=='ACTUAL_CLEAN_CONTAINER_AFTER_RESTART_PERSISTED_SIGNED_SESSION_THREAD_REPLY_TASK_PASS','unexpected synthetic restart result')
            mark(observed)
        finally:
            # Ensure even a timed-out --rm fixture client cannot leave a
            # synthetic container running. Exact unique label only.
            leftovers=run(['docker','ps','-a','--filter','label='+label,'-q','--no-trunc'],env).decode().split()
            for owned in leftovers:
                g.require(re.fullmatch('[0-9a-f]{64}',owned) is not None,'invalid synthetic container id')
                cleanup_exact('container',owned,token,env)
            for kind,name in reversed(created):cleanup_exact(kind,name,token,env)
            if o.tag_exists(tag,env):run(['docker','image','rm',tag],env)
    mark('ISOLATED OCI CLEAN-INSTALL RESOURCES CLEANED')
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkout',type=P,required=True);p.add_argument('--candidate',required=True)
    p.add_argument('--archive',type=P,required=True);p.add_argument('--archive-sha256',required=True);p.add_argument('--image-digest',required=True)
    p.add_argument('--native-sha256',required=True);p.add_argument('--libpq-sha256',required=True);p.add_argument('--libpq-version',type=int,required=True)
    p.add_argument('--browser-archive',type=P,required=True);p.add_argument('--browser-sha256',required=True);p.add_argument('--out',type=P,required=True)
    a=p.parse_args()
    try:
        root,_=common.context(a.checkout,a.candidate,False)
        out=common.outside(root,a.out);out.mkdir(mode=0o700,parents=True,exist_ok=True);g.require(not any(out.iterdir()),'QA output already exists')
        exercise(root,a.archive,a.candidate,a.archive_sha256,a.image_digest,a.native_sha256,a.libpq_sha256,a.libpq_version,a.browser_archive,a.browser_sha256,out/'docker-clean-install.log')
        g.check_checkout(root,a.candidate)
        return 0
    except (g.GateError,ValueError,OSError,tarfile.TarError,KeyError,subprocess.SubprocessError) as err:
        print('OCI clean install blocked: '+str(err),file=sys.stderr);return 1
if __name__=='__main__':raise SystemExit(main())
