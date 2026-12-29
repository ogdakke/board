"""Synthetic boundary tests only; never presented as service/browser captures."""
import io,pathlib,tarfile,tempfile,unittest
from capture import strict,artifact,static_archive,exact
P=pathlib.Path
class Boundary(unittest.TestCase):
 def test_duplicate_json_rejected(self):
  with self.assertRaises(AssertionError):strict(b'{"key":1,"key":2}')
 def test_wrong_digest_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   p=P(d)/'binary';p.write_bytes(b'fixture')
   with self.assertRaises(AssertionError):exact(p,'0'*64)
 def test_artifact_symlink_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   root=P(d);(root/'ordinary').write_bytes(b'fixture');(root/'link').symlink_to(root/'ordinary')
   with self.assertRaises(AssertionError):artifact(root,'link')
 def test_archive_valid_root_and_traversal(self):
  with tempfile.TemporaryDirectory() as d:
   root=P(d)
   for name,path in [('good','./index.html'),('bad','../other'),('dup','./index.html')]:
    p=root/(name+'.tar');dest=root/name;dest.mkdir()
    with tarfile.open(p,'w') as t:
     top=tarfile.TarInfo('.');top.type=tarfile.DIRTYPE;t.addfile(top)
     for part in ([path,'index.html'] if name=='dup' else [path]):
      m=tarfile.TarInfo(part);m.size=1;t.addfile(m,io.BytesIO(b'x'))
    if name=='good':self.assertEqual(static_archive(p,dest),dest)
    else:
     with self.assertRaises(AssertionError):static_archive(p,dest)
if __name__=='__main__':unittest.main()
