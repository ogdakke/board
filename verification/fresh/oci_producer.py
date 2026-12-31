#!/usr/bin/env python3
"""Build a real OCI archive from independently built exact root/native+browser
artifacts, never compile either again. Caller must authenticate direct needs
artifact metadata; local package() diagnosis is NOT same-run release evidence.
"""
from __future__ import annotations
import argparse,hashlib,importlib.util,json,os,pathlib,re,secrets,shutil,subprocess,sys,tarfile,tempfile
import gate as g
import producer_common as common
P=pathlib.Path
MAX_OCI=2*1024**3
MAX_WEB=128*1024*1024
OCI_TYPE='application/vnd.oci.image.manifest.v1+json'
PROVIDERS={
 'google':('src/auth/google',('helper.py','requirements.txt')),
 'mcp':('src/auth/mcp',('helper.py','authorization.py','requirements.txt')),
 's3':('src/storage/s3',('helper.py','requirements.txt')),
}
def copy_file(source,dest,limit,mode=0o644):
    g.require(source.is_file() and not source.is_symlink() and 0<source.stat().st_size<=limit,'unsafe package input file')
    before=g.digest(source);dest.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
    with source.open('rb') as src,dest.open('xb') as dst:shutil.copyfileobj(src,dst)
    dest.chmod(mode);g.check_sha(dest,before);g.check_sha(source,before)
    return before
def static_tree(root):
    g.require(root.is_dir() and not root.is_symlink(),'missing static tree')
    files={};total=0
    for p in root.rglob('*'):
        g.require(not p.is_symlink() and (p.is_file() or p.is_dir()),'unsafe extracted static member')
        if p.is_file():
            total+=p.stat().st_size
            g.require(total<=MAX_WEB and len(files)<100000,'static bound')
            files[p.relative_to(root)]=g.digest(p)
    names={x.as_posix() for x in files}
    g.require({'index.html','landing.html','privacy.html','.vite/manifest.json'}<=names and any(x.startswith('assets/') and x.endswith('.js') for x in names),'static web incomplete')
    h=hashlib.sha256()
    for p,d in sorted(files.items()):h.update((p.as_posix()+'\0'+d+'\n').encode())
    return h.hexdigest(),len(files),total
def extract_web(archive,root,expected_tree):
    g.require(g.browser_static_tree_sha(archive)==expected_tree,'static archive/tree mismatch')
    root.mkdir(mode=0o755)
    seen=set();total=0
    with tarfile.open(archive,'r:') as tar:
        for i,m in enumerate(tar,1):
            # Browser producer emits only root-relative regular files.
            name=m.name;rel=P(name)
            g.require(i<=100000 and m.isfile() and rel.parts and not rel.is_absolute() and '\\' not in name and all(x not in ('','.','..') for x in name.split('/')) and m.mode==0o644 and rel not in seen,'unsafe static archive path/type')
            seen.add(rel);total+=m.size
            g.require(m.size>=0 and total<=MAX_WEB,'static archive size')
            dest=root/rel;dest.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
            with tar.extractfile(m) as src,dest.open('xb') as dst:shutil.copyfileobj(src,dst)
            dest.chmod(0o644)
    result=static_tree(root)
    g.require(result==(expected_tree,len(seen),total),'extracted static bytes mismatch')
    return result
def stage(root,context,native,web,board_sha,lib_sha,web_sha,web_tree):
    # Explicit allowlist, no checkout .git, live files, env/credential files
    # or existing private deploy directory in Docker build context.
    context.mkdir(mode=0o700)
    g.require(copy_file(native/'plasma',context/'plasma',128*1024*1024,0o755)==board_sha,'native artifact changed')
    g.require(copy_file(native/'libpq.so.5',context/'libpq.so.5',16*1024*1024)==lib_sha,'libpq artifact changed')
    g.check_sha(web,web_sha);static=extract_web(web,context/'web',web_tree);g.check_sha(web,web_sha)
    for name in ('Dockerfile','verify-locks.py','verify-runtime.py','plasma-entrypoint.sh'):
        copy_file(g.under(root,'deploy/oci/'+name),context/name,1024*1024)
    for provider,(folder,files) in PROVIDERS.items():
        for name in files:copy_file(g.under(root,folder+'/'+name),context/'providers'/provider/name,4*1024*1024)
        copy_file(g.under(root,'deploy/oci/locks/'+provider+'.txt'),context/'locks'/(provider+'.txt'),1024*1024)
    return static
def docker_env(scratch):
    cfg=scratch/'docker-config';cfg.mkdir(mode=0o700)
    return {**common.env(),'DOCKER_CONFIG':str(cfg),'DOCKER_BUILDKIT':os.environ.get('DOCKER_BUILDKIT','1')}
def checked(args,env,timeout=60,output=False):
    p=subprocess.run(args,env=env,timeout=timeout,stdout=subprocess.PIPE if output else None)
    g.require(p.returncode==0,'docker operation failed: '+args[1])
    return p.stdout if output else None
def tag_exists(tag,env):
    p=subprocess.run(['docker','image','inspect',tag],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
    return p.returncode==0
def archive_identity(archive,tag,candidate,board_sha,lib_sha,web_tree):
    g.require(archive.is_file() and not archive.is_symlink() and 0<archive.stat().st_size<=MAX_OCI,'invalid OCI export')
    with tarfile.open(archive,'r:') as tar:
        # Docker 29+ containerd store save emits actual OCI layout with a
        # backward compatible Docker manifest. No fake hand-written layers.
        def obj(name):
            m=tar.getmember(name);g.require(m.isfile() and m.size<=g.MAX_MANIFEST,'unsafe OCI metadata')
            with tar.extractfile(m) as f:return g.strict_json(f.read())
        layout=obj('oci-layout');g.require(layout=={'imageLayoutVersion':'1.0.0'},'unsupported OCI layout')
        ix=obj('index.json');desc=ix['manifests']
        g.require(type(desc) is list and len(desc)==1 and desc[0].get('mediaType')==OCI_TYPE,'expected one actual OCI image manifest')
        digest=desc[0]['digest'];g.require(digest.startswith('sha256:') and g.is_sha(digest[7:]),'invalid selected OCI digest')
    # Independently validate the manifest/config and every referenced blob.
    g.verify_oci(archive,digest[7:])
    with tarfile.open(archive,'r:') as tar:
        manifest=obj('blobs/sha256/'+digest[7:])
        cfg_digest=manifest['config']['digest'];config=obj('blobs/sha256/'+cfg_digest[7:])
        g.require(config.get('os')=='linux' and config.get('architecture')=='amd64','unexpected OCI runtime platform')
        c=config['config'];labels=c['Labels']
        for k,v in {'org.opencontainers.image.revision':candidate,'io.plasma.native.sha256':board_sha,'io.plasma.libpq.sha256':lib_sha,'io.plasma.web.tree-sha256':web_tree}.items():g.require(labels.get(k)==v,'OCI config provenance mismatch')
        g.require(c.get('User')=='10001:10001' and c.get('Entrypoint')==['/usr/local/bin/plasma-entrypoint'] and c.get('Cmd')==['serve'],'OCI runtime user/entrypoint mismatch')
        # Docker load uses the legacy manifest when present. Match its config
        # and all layer bytes to the actual verified OCI manifest; no alias
        # pointing at an unrelated image and no unexpected loaded tag.
        legacy=obj('manifest.json')
        g.require(type(legacy) is list and len(legacy)==1 and legacy[0].get('RepoTags')==[tag],'unexpected imported image tag')
        g.require(legacy[0].get('Config')=='blobs/sha256/'+cfg_digest[7:] and legacy[0].get('Layers')==['blobs/sha256/'+x['digest'][7:] for x in manifest['layers']],'Docker/OCI manifest mismatch')
    return digest[7:],cfg_digest
def image_readback(tag,env,scratch,board_sha,lib_sha,lib_version,static):
    board=board_sha;lib=lib_sha;tree,count,size=static
    args=['docker','run','--rm','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--entrypoint','python3',tag,'-I','-B','/opt/board/build-evidence/verify-runtime.py',board,lib,str(lib_version),tree]
    receipt=g.strict_json(checked(args,env,timeout=90,output=True))
    g.require(receipt=={'boardSha256':board,'libpqSha256':lib,'libpqVersion':lib_version,'webTreeSha256':tree,'webFiles':count,'webBytes':size,'user':10001,'providers':3},'actual non-root image readback failed')
    # Independent host-side digest of actual copied image bytes, not just
    # trusting the in-image checker/labels. This is a new stopped container.
    cid=checked(['docker','create','--network','none','--read-only','--cap-drop','ALL','--entrypoint','/bin/false',tag],env,output=True).decode().strip()
    g.require(re.fullmatch('[0-9a-f]{64}',cid) is not None,'invalid package inspection container')
    dest=scratch/'image-contents';dest.mkdir(mode=0o700)
    try:
        checked(['docker','cp',cid+':/usr/local/bin/plasma',str(dest/'plasma')],env)
        checked(['docker','cp',cid+':/opt/board/lib/libpq.so.5',str(dest/'libpq.so.5')],env)
        (dest/'web').mkdir(mode=0o700)
        checked(['docker','cp',cid+':/opt/board/web/.',str(dest/'web')],env)
        g.check_sha(dest/'plasma',board);g.check_sha(dest/'libpq.so.5',lib)
        g.require(static_tree(dest/'web')==static,'actual OCI copied static bytes differ')
    finally:
        checked(['docker','rm',cid],env,output=True)
    return receipt
def package(root,native,web,out,candidate,board_sha,lib_sha,lib_version,web_sha,web_tree):
    """Actual package/export/re-import of immutable inputs. This helper alone
    does not establish trusted CI origin; only main() emits release fragment."""
    g.require(g.is_sha(candidate,40) and g.is_sha(board_sha) and g.is_sha(lib_sha) and g.is_sha(web_sha) and g.is_sha(web_tree) and type(lib_version) is int and lib_version>=170000,'invalid OCI package inputs')
    g.require(out.is_dir() and not out.is_symlink() and not any(out.iterdir()),'OCI output must be newly empty')
    archive=out/'plasma.oci.tar'
    tag='plasma-oci:'+candidate[:12]+'-'+secrets.token_hex(5)
    with tempfile.TemporaryDirectory(prefix='oci-context-',dir=out.parent) as tmp:
        scratch=P(tmp);env=docker_env(scratch);ctx=scratch/'context'
        static=stage(root,ctx,native,web,board_sha,lib_sha,web_sha,web_tree)
        g.require(not tag_exists(tag,env),'OCI temporary image tag already exists')
        try:
            build=['docker','build','--target','with-web','--platform','linux/amd64','--tag',tag]
            for k,v in {'SOURCE_SHA':candidate,'PLASMA_SHA256':board_sha,'LIBPQ_SHA256':lib_sha,'LIBPQ_VERSION':str(lib_version),'WEB_TREE_SHA256':web_tree}.items():build+=['--build-arg',k+'='+v]
            checked(build+[str(ctx)],env,timeout=1800)
            checked(['docker','image','save','--output',str(archive),tag],env,timeout=300)
            digest,cfg=archive_identity(archive,tag,candidate,board_sha,lib_sha,web_tree)
            # Remove only this unique test image tag before actual archive
            # load. Layer caches can exist; clean-daemon install is separate.
            checked(['docker','image','rm',tag],env,output=True)
            g.require(not tag_exists(tag,env),'temporary pre-load tag survived')
            checked(['docker','image','load','--input',str(archive)],env,timeout=300)
            ident=checked(['docker','image','inspect','--format','{{.Id}}',tag],env,output=True).decode().strip()
            g.require(ident in ('sha256:'+digest,cfg),'loaded image identity differs from archive')
            image_readback(tag,env,scratch,board_sha,lib_sha,lib_version,static)
            return {'kind':'container-oci','path':archive.name,'sha256':g.digest(archive),'imageDigest':digest}
        finally:
            if tag_exists(tag,env):checked(['docker','image','rm',tag],env,output=True)

def exported_tag(archive,candidate):
    with tarfile.open(archive,'r:') as tar:
        m=tar.getmember('manifest.json');g.require(m.isfile() and m.size<=g.MAX_MANIFEST,'unsafe Docker manifest')
        with tar.extractfile(m) as f:legacy=g.strict_json(f.read())
    g.require(type(legacy) is list and len(legacy)==1 and type(legacy[0].get('RepoTags')) is list and len(legacy[0]['RepoTags'])==1,'expected one exported tag')
    tag=legacy[0]['RepoTags'][0]
    g.require(isinstance(tag,str) and re.fullmatch('plasma-oci:'+candidate[:12]+'-[0-9a-f]{10}',tag),'unexpected OCI export tag')
    return tag
def verify_fragment(fragment,archive,expected_context,native_sha,libpq_sha,browser_archive):
    """Independent coordinator check after authenticating the OCI job artifact
    ID/digest against direct needs/provider metadata. Bind OCI config to
    independently verified native/libpq and browser-static artifact bytes."""
    row=g.read_json(fragment)
    ctx={'schemaVersion','productSha','verificationSha','checkoutSha','repository','contracts','pins','toolchain','status','runId','runAttempt'}
    if expected_context.get('schemaVersion')==2:ctx|=g.PRIVATE_FIELDS
    g.fields(row,ctx|{'kind','products'},'OCI products fragment')
    g.require(row['kind']=='oci-build-fragment' and all(row[k]==expected_context[k] for k in ctx),'OCI fragment exact same-run context mismatch')
    g.require(set(row['products'])=={'container-oci'},'OCI product coverage mismatch')
    product=row['products']['container-oci'];g.fields(product,{'kind','path','sha256','imageDigest'},'OCI product')
    g.require(product['kind']=='container-oci' and product['path']==archive.name=='plasma.oci.tar','OCI archive name/kind mismatch')
    g.check_sha(archive,product['sha256'])
    tag=exported_tag(archive,row['productSha']);tree=g.browser_static_tree_sha(browser_archive)
    observed,_=archive_identity(archive,tag,row['productSha'],native_sha,libpq_sha,tree)
    g.require(observed==product['imageDigest'],'OCI selected manifest differs from fragment')
    return product

def load_root_artifact(root):
    path=g.under(root,'tests/coordinator/root_artifact.py')
    spec=importlib.util.spec_from_file_location('verified_root_artifact',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkout',type=P,required=True);p.add_argument('--candidate',required=True)
    p.add_argument('--native-bundle',type=P,required=True);p.add_argument('--native-bundle-sha256',required=True)
    p.add_argument('--browser-fragment',type=P,required=True);p.add_argument('--browser-fragment-sha256',required=True)
    p.add_argument('--browser-archive',type=P,required=True);p.add_argument('--out',type=P,required=True)
    a=p.parse_args()
    try:
        root,ctx=common.context(a.checkout,a.candidate,False)
        out=common.outside(root,a.out);out.mkdir(mode=0o700,parents=True,exist_ok=True);g.require(not any(out.iterdir()),'OCI output already exists')
        import browser_static
        g.require(not a.native_bundle.is_symlink() and not a.browser_fragment.is_symlink() and not a.browser_archive.is_symlink(),'artifact symlink refused')
        g.check_sha(a.browser_fragment,a.browser_fragment_sha256)
        browser=browser_static.verify_fragment(a.browser_fragment,a.browser_archive,ctx)
        web_tree=g.read_json(a.browser_fragment)['browserRuntime']['staticTreeSha256']
        g.check_sha(a.browser_fragment,a.browser_fragment_sha256)
        root_artifact=load_root_artifact(root)
        with tempfile.TemporaryDirectory(prefix='oci-native-',dir=out.parent) as tmp:
            native=P(tmp)/'native'
            prov=root_artifact.provenance(root,a.candidate,ctx['runId'],ctx['runAttempt'])
            g.require(prov['platform']=='Linux-x86_64','OCI requires Linux amd64 native release input')
            receipt=root_artifact.restore(a.native_bundle,a.native_bundle_sha256,native,prov)
            product=package(root,native,a.browser_archive,out,a.candidate,receipt['binarySha256'],receipt['libpqSha256'],receipt['libpqVersion'],browser['sha256'],web_tree)
        g.check_checkout(root,a.candidate);g.check_sha(a.browser_fragment,a.browser_fragment_sha256)
        fragment=out/'oci-products.json'
        common.trust_for_context(root,ctx)
        common.write_json(fragment,dict(ctx,kind='oci-build-fragment',products={'container-oci':product}))
        verify_fragment(fragment,out/'plasma.oci.tar',ctx,receipt['binarySha256'],receipt['libpqSha256'],a.browser_archive)
        print('Actual OCI export/load and native/browser/provider byte checks passed; same-run artifact provenance requires independent coordinator verification')
        return 0
    except (g.GateError,ValueError,OSError,tarfile.TarError,KeyError,subprocess.SubprocessError) as err:
        print('OCI packaging blocked: '+str(err),file=sys.stderr);return 1
if __name__=='__main__':raise SystemExit(main())
