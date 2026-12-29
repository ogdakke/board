"""Synthetic OCI metadata/fragment aggregation boundary tests only."""
import pathlib
import sys
import unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[2].parent
sys.path.insert(0,str(ROOT/"verification/fresh"))
import gate as g
import native_challenge_producer as n
import oci_inputs as inp
from test_oci_producer import Tests,S,B,L

class Controls(unittest.TestCase):
    def setUp(self):
        self.fixture=Tests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.root=self.fixture.root
        self.dest=self.root/"build";self.dest.mkdir()
        self.fragment=self.root/"fragment";self.fragment.mkdir()
        web=self.fixture.web("web.tar");web.rename(self.dest/"web.tar")
        self.trust={"candidate":S,"repository":"ogdakke/plasma","runId":12,"runAttempt":1}
        self.m=n.common(ROOT,"build",self.trust)
        self.m["products"]={"native-release":{"kind":"native-release","sha256":B},
                            "native-expiry-fixture-runtime":{"kind":"native-fixture-runtime","sha256":L},
                            "browser-static":{"kind":"browser-static","path":"web.tar","sha256":g.digest(self.dest/"web.tar")}}
        oci,digest,_=self.fixture.oci("plasma.oci.tar",label_override={"io.plasma.web.tree-sha256":g.browser_static_tree_sha(self.dest/"web.tar")})
        oci.rename(self.fragment/"plasma.oci.tar")
        self.row={k:v for k,v in self.m.items() if k not in ("jobName","kind","products")}
        self.row.update(kind="oci-build-fragment",products={"container-oci":{"kind":"container-oci",
            "path":"plasma.oci.tar","sha256":g.digest(self.fragment/"plasma.oci.tar"),"imageDigest":digest}})
        self.file=self.fragment/"oci-products.json"
    def seal(self):
        self.file.unlink(missing_ok=True);n.write(self.file,self.row)
        return {"artifactId":99,"archiveSha256":"a"*64,"manifestSha256":g.digest(self.file)}
    def merge(self):
        metadata=self.seal()
        with patch.object(g,"GitHubRun") as ci:
            n.merge_oci_fragment(ROOT,self.dest,self.fragment,self.m,self.trust,metadata)
            ci.return_value.verify.assert_called_once_with({"jobName":"fresh-oci-build","artifactId":99,
                 "name":"plasma-oci-products-12-1","archiveSha256":"a"*64})
    def test_exact_copy(self):
        self.merge()
        self.assertEqual(self.m["products"]["container-oci"],self.row["products"]["container-oci"])
        self.assertEqual(g.digest(self.dest/"plasma.oci.tar"),g.digest(self.fragment/"plasma.oci.tar"))
    def test_wrong_native(self):
        self.m["products"]["native-release"]["sha256"]="f"*64
        with self.assertRaises(g.GateError):self.merge()
    def test_wrong_runtime(self):
        self.m["products"]["native-expiry-fixture-runtime"]["sha256"]="f"*64
        with self.assertRaises(g.GateError):self.merge()
    def test_wrong_browser(self):
        self.m["products"]["browser-static"]["sha256"]="f"*64
        with self.assertRaises(g.GateError):self.merge()
    def test_wrong_attempt(self):
        self.row["runAttempt"]=2
        with self.assertRaises(g.GateError):self.merge()
    def test_duplicate_oci(self):
        self.m["products"]["container-oci"]={}
        with self.assertRaises(g.GateError):self.merge()
    def test_wrong_metadata(self):
        meta=self.seal()
        with patch.object(g,"GitHubRun") as ci:
            ci.return_value.verify.side_effect=g.GateError("wrong producer")
            with self.assertRaises(g.GateError):n.merge_oci_fragment(ROOT,self.dest,self.fragment,self.m,self.trust,meta)
        self.assertFalse((self.dest/"plasma.oci.tar").exists())
    def test_input_metadata_direct_needs(self):
        env={"GITHUB_RUN_ID":"12","GITHUB_RUN_ATTEMPT":"1","GITHUB_REPOSITORY":"ogdakke/plasma",
             "ROOT_ID":"3","ROOT_ARCHIVE":"sha256:"+"a"*64,"BROWSER_ID":"4","BROWSER_ARCHIVE":"b"*64}
        with patch.object(g,"GitHubRun") as ci,patch.object(g,"check_checkout"):
            inp.verify(ROOT,S,env)
            calls=ci.return_value.verify.call_args_list
            self.assertEqual([x.args[0] for x in calls],[
                {"jobName":"native-root-build","artifactId":3,"name":"plasma-root-12-1","archiveSha256":"a"*64},
                {"jobName":"fresh-browser-build","artifactId":4,"name":"plasma-browser-products-12-1","archiveSha256":"b"*64}])
if __name__=="__main__":unittest.main(verbosity=2)
