import io,pathlib,tempfile,tarfile,unittest,subprocess,platform
import root_artifact as a
class Artifact(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.temp.name)
        self.ctx={"schemaVersion":1,"candidate":"1"*40,"runId":123,"runAttempt":1,"bloodLockSha256":"2"*64,"platform":platform.system()+"-"+platform.machine()}
        self.board=self.root/"plasma";self.board.write_bytes(b"synthetic board")
        self.lib=self.root/"lib";self.lib.write_bytes(b"synthetic libpq")
        self.bundle=self.root/"bundle.tar";self.digest=a.pack(self.board,self.lib,self.bundle,self.ctx,190000)
        self.out=self.root/"out"
    def tearDown(self):self.temp.cleanup()
    def test_checkout_provenance_and_dirty_refused(self):
        checkout=self.root/"checkout";checkout.mkdir();(checkout/"toolchain").mkdir()
        f=checkout/"toolchain/blood.lock";f.write_text("test lock")
        subprocess.run(["git","init","-q",str(checkout)],check=True)
        subprocess.run(["git","-C",str(checkout),"add","."],check=True)
        subprocess.run(["git","-C",str(checkout),"-c","user.name=CI fixture","-c","user.email=ci@localhost","commit","-qm","fixture"],check=True)
        candidate=subprocess.check_output(["git","-C",str(checkout),"rev-parse","HEAD"],text=True).strip()
        meta=a.provenance(checkout,candidate,1,1);self.assertEqual(meta["candidate"],candidate)
        with self.assertRaisesRegex(ValueError,"revision mismatch"):a.provenance(checkout,"a"*40,1,1)
        f.write_text("dirty")
        with self.assertRaisesRegex(ValueError,"dirty tracked"):a.provenance(checkout,candidate,1,1)
    def test_exact_restore(self):
        m=a.restore(self.bundle,self.digest,self.out,self.ctx)
        self.assertEqual(m["binarySha256"],a.sha(self.board.read_bytes()))
        self.assertEqual((self.out/"plasma").read_bytes(),self.board.read_bytes())
        self.assertEqual((self.out/"libpq.so.5").read_bytes(),self.lib.read_bytes())
        self.assertTrue((self.out/"plasma").stat().st_mode & 0o100)
    def test_reject_wrong_bundle(self):
        with self.assertRaisesRegex(ValueError,"digest mismatch"):a.restore(self.bundle,"3"*64,self.out,self.ctx)
    def test_reject_old_provenance(self):
        for k,v in [("runId",124),("runAttempt",2),("candidate","4"*40),("bloodLockSha256","4"*64),("platform","other-arch")]:
            with self.subTest(k=k),self.assertRaisesRegex(ValueError,"provenance mismatch"):
                a.restore(self.bundle,self.digest,self.out,dict(self.ctx,**{k:v}))
    def rewrite(self,fn):
        with tarfile.open(self.bundle) as t:
            rows=[(m,t.extractfile(m).read()) for m in t]
        q=self.root/"bad.tar"
        with tarfile.open(q,"w") as t:
            for m,b in fn(rows):t.addfile(m,io.BytesIO(b) if m.isfile() else None)
        return q,a.sha(q.read_bytes())
    def test_duplicate_path(self):
        q,h=self.rewrite(lambda xs:xs+[xs[0]])
        with self.assertRaisesRegex(ValueError,"duplicate"):a.restore(q,h,self.out,self.ctx)
    def test_missing_lib(self):
        q,h=self.rewrite(lambda xs:[x for x in xs if x[0].name!="libpq.so.5"])
        with self.assertRaisesRegex(ValueError,"incomplete"):a.restore(q,h,self.out,self.ctx)
    def test_symlink_refused(self):
        def corrupt(xs):
            m=tarfile.TarInfo("plasma");m.type=tarfile.SYMTYPE;m.linkname="/etc/passwd"
            return [(m,b"")]+xs[1:]
        q,h=self.rewrite(corrupt)
        with self.assertRaisesRegex(ValueError,"invalid"):a.restore(q,h,self.out,self.ctx)
    def test_path_escape(self):
        def corrupt(xs):xs[0][0].name="../../escape";return xs
        q,h=self.rewrite(corrupt)
        with self.assertRaisesRegex(ValueError,"invalid"):a.restore(q,h,self.out,self.ctx)
    def test_member_hash_mismatch(self):
        q,h=self.rewrite(lambda xs:[(xs[0][0],b"x"+xs[0][1][1:])]+xs[1:])
        with self.assertRaisesRegex(ValueError,"provenance"):a.restore(q,h,self.out,self.ctx)
    def test_destination_existing(self):
        self.out.mkdir()
        with self.assertRaisesRegex(ValueError,"destination exists"):a.restore(self.bundle,self.digest,self.out,self.ctx)
if __name__=="__main__":unittest.main(verbosity=2)
