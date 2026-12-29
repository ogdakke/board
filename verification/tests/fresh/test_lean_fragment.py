"""Synthetic manifest-boundary checks only: no actual proof or build claim."""
import pathlib
import tempfile
import sys
import unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[2].parent
sys.path.insert(0,str(ROOT/"verification/fresh"))
import gate as g
import native_challenge_producer as n

class Controls(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=pathlib.Path(self.temp.name)
        self.dest=self.root/"build";self.dest.mkdir()
        self.fragment=self.root/"fragment";self.fragment.mkdir()
        (self.fragment/"oracles").mkdir()
        self.trust={"candidate":"a"*40,"repository":"ogdakke/plasma","runId":12,"runAttempt":1}
        self.m=n.common(ROOT,"build",self.trust);self.m["products"]={}
        self.row={k:v for k,v in self.m.items() if k not in ("jobName","kind","products")}
        self.row.update(kind="lean-products",products={})
        for name,kind in n.policy(ROOT,models=True)["requiredBuildProducts"].items():
            if kind!="lean-oracle":continue
            f=self.fragment/"oracles"/name;f.write_bytes(("synthetic "+name).encode())
            self.row["products"][name]={"kind":kind,"path":"oracles/"+name,"sha256":g.digest(f)}
        self.name=next(iter(self.row["products"]))
        self.file=self.fragment/"lean-products.json"
    def seal(self):
        self.file.unlink(missing_ok=True);n.write(self.file,self.row)
        return {"artifactId":99,"archiveSha256":"a"*64,"manifestSha256":g.digest(self.file)}
    def merge(self):
        metadata=self.seal()
        with patch.object(g,"GitHubRun") as ci:
            n.merge_lean_fragment(ROOT,self.dest,self.fragment,self.m,self.trust,metadata)
            ci.assert_called_once_with("ogdakke/plasma",12,1,"a"*40)
            ci.return_value.verify.assert_called_once_with({"jobName":"fresh-proof","artifactId":99,
               "name":"plasma-lean-products-12-1","archiveSha256":"a"*64})
    def test_exact_fragment(self):
        self.merge()
        self.assertEqual(self.m["products"],self.row["products"])
        for n,e in self.row["products"].items():
            self.assertEqual(g.digest(self.dest/e["path"]),e["sha256"])
    def test_current_policy_all_model_cases(self):
        self.assertEqual(len(n.policy(ROOT,models=True)["requiredChallenges"]),4)
        self.assertEqual(len(n.policy(ROOT,models=False)["requiredChallenges"]),1)
    def test_wrong_candidate(self):
        self.row["productSha"]="b"*40
        with self.assertRaises(g.GateError):self.merge()
    def test_wrong_attempt(self):
        self.row["runAttempt"]=2
        with self.assertRaises(g.GateError):self.merge()
    def test_missing_oracle(self):
        self.row["products"].pop(self.name)
        with self.assertRaises(g.GateError):self.merge()
    def test_unexpected_oracle(self):
        self.row["products"]["fake"]={"kind":"lean-oracle","path":"oracles/fake","sha256":"f"*64}
        with self.assertRaises(g.GateError):self.merge()
    def test_wrong_path(self):
        self.row["products"][self.name]["path"]="../outside"
        with self.assertRaises(g.GateError):self.merge()
    def test_duplicate_existing_product(self):
        self.m["products"][self.name]={"kind":"lean-oracle"}
        with self.assertRaises(g.GateError):self.merge()
    def test_tampered_bytes(self):
        (self.fragment/"oracles"/self.name).write_bytes(b"tamper")
        with self.assertRaises(g.GateError):self.merge()
    def test_provenance_failure(self):
        metadata=self.seal()
        with patch.object(g,"GitHubRun") as ci:
            ci.return_value.verify.side_effect=g.GateError("wrong producer artifact")
            with self.assertRaises(g.GateError):n.merge_lean_fragment(ROOT,self.dest,self.fragment,self.m,self.trust,metadata)
        self.assertFalse((self.dest/"oracles").exists())
if __name__=="__main__":unittest.main(verbosity=2)
