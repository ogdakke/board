"""Synthetic browser fragment aggregation/provenance checks; no live browser proof."""
import pathlib
import tempfile
import sys
import unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[2].parent
sys.path.insert(0,str(ROOT/"verification/fresh"))
import browser_static as b
import gate as g
import native_challenge_producer as n

class Controls(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        root=pathlib.Path(self.temp.name);self.dest=root/"build";self.dest.mkdir()
        self.fragment=root/"fragment";self.fragment.mkdir()
        dist=root/"dist";dist.mkdir();(dist/"assets").mkdir();(dist/".vite").mkdir()
        for path,data in {"index.html":b"html","landing.html":b"public","privacy.html":b"privacy",
                          "assets/app.js":b"script",".vite/manifest.json":b"{}"}.items():(dist/path).write_bytes(data)
        product,tree,count,size=b.pack(dist,self.fragment/"web.tar")
        self.trust={"candidate":"a"*40,"repository":"ogdakke/plasma","runId":12,"runAttempt":1}
        self.m=n.common(ROOT,"build",self.trust);self.m["products"]={}
        self.row={k:self.m[k] for k in b.CTX}
        self.row.update(kind="browser-build-fragment",products={"browser-static":product},
             browserRuntime={"nodeVersion":"v24.24.0","npmVersion":"11.21.3","playwrightVersion":b.PLAYWRIGHT,
              "chromiumVersion":b.CHROMIUM,"chromiumRevision":b.REVISION,
              "webPackageSha256":self.row["pins"]["webPackage"],"webLockSha256":self.row["pins"]["webLock"],
              "staticTreeSha256":tree,"fileCount":count,"staticBytes":size})
        self.file=self.fragment/"browser-products.json"
    def seal(self):
        self.file.unlink(missing_ok=True);n.write(self.file,self.row)
        return {"artifactId":99,"archiveSha256":"a"*64,"manifestSha256":g.digest(self.file)}
    def merge(self):
        metadata=self.seal()
        with patch.object(g,"GitHubRun") as ci:
            n.merge_browser_fragment(ROOT,self.dest,self.fragment,self.m,self.trust,metadata)
            ci.return_value.verify.assert_called_once_with({"jobName":"fresh-browser-build","artifactId":99,
              "name":"plasma-browser-products-12-1","archiveSha256":"a"*64})
    def test_exact_copy(self):
        self.merge()
        self.assertEqual(self.m["products"],self.row["products"])
        self.assertEqual(g.digest(self.dest/"web.tar"),g.digest(self.fragment/"web.tar"))
    def test_wrong_candidate(self):
        self.row["checkoutSha"]="b"*40
        with self.assertRaises(g.GateError):self.merge()
    def test_diagnostic_runtime_rejected(self):
        self.row["browserRuntime"]["chromiumVersion"]="158.0.8127.0"
        with self.assertRaises(g.GateError):self.merge()
    def test_tampered_archive(self):
        (self.fragment/"web.tar").write_bytes(b"tamper")
        with self.assertRaises(g.GateError):self.merge()
    def test_duplicate_product(self):
        self.m["products"]["browser-static"]={}
        with self.assertRaises(g.GateError):self.merge()
    def test_wrong_provider_metadata(self):
        metadata=self.seal()
        with patch.object(g,"GitHubRun") as ci:
            ci.return_value.verify.side_effect=g.GateError("wrong producer")
            with self.assertRaises(g.GateError):n.merge_browser_fragment(ROOT,self.dest,self.fragment,self.m,self.trust,metadata)
        self.assertFalse((self.dest/"web.tar").exists())
if __name__=="__main__":unittest.main(verbosity=2)
