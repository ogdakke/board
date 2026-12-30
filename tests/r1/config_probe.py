"""Black-box tests of the compiled R1 production config loader, not a simulator."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PROBE = Path(sys.argv.pop(1)).absolute()
FIXTURES = json.loads(Path(sys.argv.pop(1)).read_text())
assert FIXTURES["contract"] == "C7 v1.0.1"
BASE = dict(FIXTURES["base_env"])
BASE["BOARD_AUTH_SESSION_KEY"] = base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")
BASE["BOARD_AUTH_CURSOR_KEY"] = base64.urlsafe_b64encode(bytes(range(32,64))).decode().rstrip("=")

class NativeConfig(unittest.TestCase):
    def run_config(self, root, env=None, toml=None, unset=(), argv=None, files=None):
        root = Path(root)
        vals = dict(BASE)
        vals.update(env or {})
        for k in unset:
            vals.pop(k, None)
        for k,v in (files or {}).items():
            f = root/k
            f.write_bytes(v if isinstance(v,bytes) else v.encode())
            f.chmod(0o600)
        if argv is None:
            argv = ["check-config"]
            if toml is not None:
                (root/"config.toml").write_text(toml)
                argv += ["--config","config.toml"]
        # Sanitize the child's environment. No ambient credentials, no network,
        # no invocation of service start/migrate and no file writes by R1.
        res = subprocess.run([PROBE,*argv], cwd=root, env=vals,
                             capture_output=True, timeout=5)
        out = res.stdout.decode("utf-8")
        err = res.stderr.decode("utf-8")
        for value in (BASE["BOARD_AUTH_SESSION_KEY"], BASE["BOARD_AUTH_CURSOR_KEY"],
                      BASE["BOARD_GOOGLE_CLIENT_SECRET"]):
            self.assertNotIn(value, out+err)
        self.assertFalse((root/"data").exists(), "configuration validation mutated state")
        return res.returncode,out,err

    def assert_case(self, root, case):
        files=case.get("files",{})
        if isinstance(files,list):
            files={f["path"]:f["contents"] for f in files}
        code,out,err=self.run_config(root,case["env"],case["toml"],case.get("unset",[]),files=files)
        exp=case["expect"]
        for value in exp.get("redact",[]):
            self.assertNotIn(value,out+err)
        if exp["accept"]:
            self.assertEqual(code,0,(case["id"],err))
            self.assertEqual(err,"")
            observed=dict(x.split("=",1) for x in out.splitlines() if "=" in x)
            aliases={"server.port":"port","database.driver":"database",
                     "storage.driver":"storage","runtime.mode":"mode"}
            for k,v in exp.get("values",{}).items():
                self.assertEqual(observed[aliases.get(k,k)],str(v))
        else:
            self.assertEqual(code,78,(case["id"],err,out))
            self.assertEqual(out,"")
            self.assertIn("config: "+exp["code"]+" ",err)
            if "key" in exp:
                self.assertIn(" "+exp["key"]+"\n",err)

    def test_c7_cases(self):
        for case in FIXTURES["cases"]:
            with self.subTest(case=case["id"]), tempfile.TemporaryDirectory() as root:
                self.assert_case(root,case)

    def test_cli_precedence_and_no_home_search(self):
        with tempfile.TemporaryDirectory() as root:
            p=Path(root)
            (p/"bad.toml").write_text("[server]\nport = 'wrong'")
            (p/"good.toml").write_text("[server]\nport = 9090\npublic_url = 'http://127.0.0.1:9090'")
            (p/"board.toml").write_text("bad = 'not loaded'")
            code,out,err=self.run_config(root,{"BOARD_CONFIG":"bad.toml"},argv=["--config","good.toml","check-config"])
            self.assertEqual(code,0,err)
            self.assertIn("port=9090\n",out)
            self.assertEqual(self.run_config(root,argv=["check-config"])[0],0)
            for args in [["--config"],["--config","--config"],["unknown"],["serve","check-config"],["--config","a","--config","b"]]:
                self.assertEqual(self.run_config(root,argv=args)[0],64,args)
            self.assertEqual(self.run_config(root,argv=["--config","missing"])[0],78)

    def test_manual_mcp_client_commands_removed(self):
        for command in ("mcp-client-provision", "mcp-client-disable"):
            with tempfile.TemporaryDirectory() as root:
                code,out,err=self.run_config(root,argv=[command])
                self.assertEqual(code,64)
                self.assertIn("CLI_USAGE",err)

    def test_file_cap_and_lower_operator_overrides(self):
        for env,want in [
            ({},104857600),
            ({"BOARD_MAX_REQUEST_BYTES":"67108864"},67108864),
            ({"BOARD_UPLOAD_STAGING_QUOTA_BYTES":"33554432"},33554432),
            ({"BOARD_UPLOAD_MAX_BYTES":"26214400"},26214400),
        ]:
            with tempfile.TemporaryDirectory() as root:
                code,out,err=self.run_config(root,env)
                self.assertEqual(code,0,err)
                self.assertIn(f"upload.max_bytes={want}\n",out)
        for key in ("BOARD_UPLOAD_MAX_BYTES","BOARD_MAX_REQUEST_BYTES"):
            with tempfile.TemporaryDirectory() as root:
                self.assertEqual(self.run_config(root,{key:"104857601"})[0],78)

    def test_secret_files_real_descriptors(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root)
            env={"BOARD_GOOGLE_CLIENT_SECRET_FILE":"secret"}
            unset=["BOARD_GOOGLE_CLIENT_SECRET"]
            for payload in [b"private-test-value\n", b"private-test-value\r\n", b" private-test-value "]:
                code,out,err=self.run_config(root,env,unset=unset,files={"secret":payload})
                self.assertEqual(code,0,err)
                self.assertNotIn("private-test-value",out+err)
            for payload in [b"",b"\n",b"line\nextra",b"\xff",b"x"*65537,b"line\x00break",b"line\n\n"]:
                code,out,err=self.run_config(root,env,unset=unset,files={"secret":payload})
                self.assertEqual(code,78)
            (root/"secret").chmod(0o644)
            self.assertEqual(self.run_config(root,env,unset=unset)[0],78)
            (root/"secret").unlink()
            (root/"secret").symlink_to("target")
            (root/"target").write_text("private-test-value")
            (root/"target").chmod(0o600)
            self.assertEqual(self.run_config(root,env,unset=unset)[0],78)
            (root/"secret").unlink()
            os.mkfifo(root/"secret",0o600)
            self.assertEqual(self.run_config(root,env,unset=unset)[0],78)

    def test_shared_postgres_s3_and_no_fallback(self):
        valid={"BOARD_MODE":"shared","BOARD_DB_DRIVER":"postgres","BOARD_DB_URL":"postgresql://test:db-redact@localhost/test",
               "BOARD_STORAGE_DRIVER":"s3","BOARD_S3_ENDPOINT":"http://127.0.0.1:9000","BOARD_S3_REGION":"test",
               "BOARD_S3_BUCKET":"fixture-bucket","BOARD_S3_ACCESS_KEY_ID":"fake-access",
               "BOARD_S3_SECRET_ACCESS_KEY":"fake-secret-s3","BOARD_S3_SESSION_TOKEN":"fake-session",
               "BOARD_S3_PREFIX":"tenant-a/team_b"}
        with tempfile.TemporaryDirectory() as root:
            code,out,err=self.run_config(root,valid)
            self.assertEqual(code,0,err)
            self.assertIn("mode=shared\ndatabase=postgres\nstorage=s3",out)
            for v in ("db-redact","fake-access","fake-secret-s3","fake-session"):
                self.assertNotIn(v,out+err)
            for k,v in [("BOARD_DB_URL","mysql://example.invalid"),("BOARD_STORAGE_DRIVER","local"),
                        ("BOARD_S3_ENDPOINT","http://example.invalid"),("BOARD_S3_PREFIX","../team"),
                        ("BOARD_S3_PREFIX","tenant//a"),("BOARD_S3_PREFIX","/a"),("BOARD_SQLITE_PATH","db"),
                        ("BOARD_LOCAL_BLOB_PATH","objects")]:
                with self.subTest(k=k,v=v):
                    bad=dict(valid);bad[k]=v
                    self.assertEqual(self.run_config(root,bad)[0],78)
            for k in ("BOARD_DB_URL","BOARD_S3_ACCESS_KEY_ID","BOARD_S3_SECRET_ACCESS_KEY"):
                bad=dict(valid);bad.pop(k)
                self.assertEqual(self.run_config(root,bad)[0],78)

    def test_adversarial_urls_and_paths(self):
        with tempfile.TemporaryDirectory() as root:
            for url in ("http://127.1:8080","http://0x7f000001:8080","http://localhost:9090",
                        "https://@example.invalid","https://example.invalid/?","https://example.invalid/#",
                        "https://example.invalid/./","https://example.invalid:0","https://example.invalid:","https:///","https://example.invalid\\path"):
                self.assertEqual(self.run_config(root,{"BOARD_PUBLIC_URL":url})[0],78,url)
            self.assertEqual(self.run_config(root,{"BOARD_BIND":"127.0.0.2"})[0],78)
            code,out,err=self.run_config(root,{"BOARD_PUBLIC_URL":"HTTPS://EXAMPLE.INVALID:443/"})
            self.assertEqual(code,0,err)
            self.assertIn("server.public_url=https://example.invalid\n",out)
            for db,store in [("a/b.sqlite","a"),("a","a/b"),("a/./b","a/b")]:
                self.assertEqual(self.run_config(root,{"BOARD_SQLITE_PATH":db,"BOARD_LOCAL_BLOB_PATH":store})[0],78)
            p=Path(root);(p/"private").mkdir();(p/"alias").symlink_to("private",target_is_directory=True)
            self.assertEqual(self.run_config(root,{"BOARD_SQLITE_PATH":"private/db","BOARD_LOCAL_BLOB_PATH":"alias"})[0],78)

    def test_migration_only_no_auth_and_raw_env(self):
        with tempfile.TemporaryDirectory() as root:
            for env in ({},{"BOARD_DB_DRIVER":"postgres","BOARD_DB_URL":"postgresql://test@localhost/test"}):
                code,out,err=self.run_config(root,env,unset=tuple(BASE),argv=["migrate"])
                self.assertEqual(code,0,err)
                self.assertNotIn("auth=",out)
                self.assertNotIn("storage=",out)
            res=subprocess.run([PROBE,"check-config"],cwd=root,env={**BASE,b"BOARD_PORT":b"\xff"},capture_output=True,timeout=5)
            self.assertEqual(res.returncode,78)
            self.assertIn(b"CONFIG_INVALID server.port",res.stderr)

if __name__=="__main__":
    unittest.main(verbosity=2)
