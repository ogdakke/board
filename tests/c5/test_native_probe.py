"""Run native Blood feasibility executable against disposable private roots."""
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest


class NativeProbe(unittest.TestCase):
    def run_probe(self,path):
        binary=Path(os.environ["C5_NATIVE_PROBE"]).resolve(strict=True)
        return subprocess.run([binary,str(path)],capture_output=True,timeout=10)
    def test_native_publish_sync(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            p=self.run_probe(root)
            self.assertEqual(p.returncode,0,p.stderr.decode(errors="replace"))
            obj=root/"objects"/"committed"
            self.assertEqual(b"native bytes",obj.read_bytes())
            self.assertEqual(stat.S_IMODE(obj.stat().st_mode),0o600)
            self.assertFalse((root/"objects"/".stage").exists())
            second=self.run_probe(root)
            self.assertNotEqual(second.returncode,0)
            self.assertEqual(b"native bytes",obj.read_bytes())
    def test_native_reject_symlink_root(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            real=root/"real";real.mkdir(mode=0o700)
            sym=root/"symlink";sym.symlink_to(real,target_is_directory=True)
            result=self.run_probe(sym)
            self.assertNotEqual(0,result.returncode)
            self.assertEqual([],list(real.iterdir()))


if __name__=="__main__":
    unittest.main()
