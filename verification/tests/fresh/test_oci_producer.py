#!/usr/bin/env python3
"""Archive boundary tests only; actual OCI build/export/load is the producer."""
import hashlib,io,json,pathlib,sys,tarfile,tempfile,unittest
P=pathlib.Path
ROOT=P(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'verification/fresh'))
import gate as g
import oci_producer as o
S='a'*40; B='b'*64; L='c'*64; W='d'*64
TAG='plasma-oci:'+S[:12]+'-0123456789'
def sha(b):return hashlib.sha256(b).hexdigest()
def raw(v):return json.dumps(v,sort_keys=True,separators=(',',':')).encode()
def add(t,name,data,mode=0o644,type=tarfile.REGTYPE):
    info=tarfile.TarInfo(name);info.mode=mode;info.type=type;info.size=len(data)
    t.addfile(info,io.BytesIO(data))
def descriptor(data,typ):return {'digest':'sha256:'+sha(data),'size':len(data),'mediaType':typ}
class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=P(self.temp.name)
    def web(self,name,extra=None):
        p=self.root/name
        contents={'index.html':b'index','landing.html':b'landing','privacy.html':b'privacy','.vite/manifest.json':b'{}','assets/app.js':b'export{}'}
        with tarfile.open(p,'w:') as t:
            for n,b in sorted(contents.items()):add(t,n,b)
            if extra:extra(t)
        return p
    def oci(self,name,legacy_override=None,label_override=None):
        p=self.root/name
        layer=b'synthetic bytes, not a Docker layer'
        ld=descriptor(layer,'application/vnd.oci.image.layer.v1.tar')
        labels={'org.opencontainers.image.revision':S,'io.plasma.native.sha256':B,'io.plasma.libpq.sha256':L,'io.plasma.web.tree-sha256':W}
        if label_override:labels.update(label_override)
        cfg=raw({'os':'linux','architecture':'amd64','rootfs':{'type':'layers','diff_ids':[ld['digest']]},'config':{'User':'10001:10001','Entrypoint':['/usr/local/bin/plasma-entrypoint'],'Cmd':['serve'],'Labels':labels}})
        cd=descriptor(cfg,'application/vnd.oci.image.config.v1+json')
        manifest=raw({'schemaVersion':2,'config':cd,'layers':[ld]})
        md=descriptor(manifest,'application/vnd.oci.image.manifest.v1+json')
        legacy={'Config':'blobs/sha256/'+cd['digest'][7:],'RepoTags':[TAG],'Layers':['blobs/sha256/'+ld['digest'][7:]]}
        if legacy_override:legacy.update(legacy_override)
        with tarfile.open(p,'w:') as t:
            add(t,'oci-layout',raw({'imageLayoutVersion':'1.0.0'}))
            add(t,'index.json',raw({'schemaVersion':2,'manifests':[md]}))
            add(t,'manifest.json',raw([legacy]))
            for d,content in ((ld,layer),(cd,cfg),(md,manifest)):add(t,'blobs/sha256/'+d['digest'][7:],content)
        return p,md['digest'][7:],cd['digest']
    def test_exact_static_extract(self):
        p=self.web('good.tar');expected=g.browser_static_tree_sha(p);root=self.root/'dist'
        tree,n,size=o.extract_web(p,root,expected)
        self.assertEqual(tree,expected);self.assertEqual(n,5);self.assertGreater(size,0)
        self.assertEqual((root/'assets/app.js').read_bytes(),b'export{}')
    def test_archive_unsafe_member_duplicate_and_root_rejected(self):
        for i,extra in enumerate((lambda t:add(t,'../escape',b'bad'),lambda t:add(t,'index.html',b'duplicate'),lambda t:add(t,'nested/index.html',b'other'),lambda t:add(t,'alias',b'',type=tarfile.SYMTYPE))):
            p=self.web(f'bad{i}.tar',extra)
            with self.assertRaises(g.GateError):o.extract_web(p,self.root/f'extract{i}','f'*64)
        self.assertFalse((self.root/'escape').exists())
    def test_structural_oci_manifest_and_actual_expected_identity(self):
        p,d,cfg=self.oci('good.oci.tar')
        self.assertEqual(o.archive_identity(p,TAG,S,B,L,W),(d,cfg))
        for i,kw in enumerate((dict(legacy_override={'RepoTags':['different:tag']}),dict(legacy_override={'Layers':['blobs/sha256/'+'0'*64]}),dict(label_override={'io.plasma.native.sha256':'0'*64}))):
            p,_,_=self.oci(f'bad{i}.oci.tar',**kw)
            with self.assertRaises(g.GateError):o.archive_identity(p,TAG,S,B,L,W)
    def test_fragment_binds_independent_native_libpq_and_web_product(self):
        web=self.web('actual-web-fixture.tar');tree=g.browser_static_tree_sha(web)
        p,d,cfg=self.oci('plasma.oci.tar',label_override={'io.plasma.web.tree-sha256':tree})
        ctx=dict(schemaVersion=1,productSha=S,verificationSha=S,checkoutSha=S,repository='ogdakke/plasma',contracts={},pins={},toolchain={},status='pass',runId=1,runAttempt=1)
        product=dict(kind='container-oci',path='plasma.oci.tar',sha256=g.digest(p),imageDigest=d)
        fragment=self.root/'fragment.json';fragment.write_bytes(raw(dict(ctx,kind='oci-build-fragment',products={'container-oci':product})))
        self.assertEqual(o.verify_fragment(fragment,p,ctx,B,L,web),product)
        with self.assertRaises(g.GateError):o.verify_fragment(fragment,p,ctx,'0'*64,L,web)
        with self.assertRaises(g.GateError):o.verify_fragment(fragment,p,ctx,B,'0'*64,web)
        with self.assertRaises(g.GateError):o.verify_fragment(fragment,p,dict(ctx,runAttempt=2),B,L,web)
    def test_file_symlink_refused(self):
        p=self.root/'actual';p.write_bytes(b'actual')
        alias=self.root/'alias';alias.symlink_to(p)
        with self.assertRaises(g.GateError):o.copy_file(alias,self.root/'dest',10)
if __name__=='__main__':unittest.main(verbosity=2)
