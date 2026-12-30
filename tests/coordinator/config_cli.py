"""Actual root CLI regression gate, no provider or network use."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

exe = Path(sys.argv[1]).absolute()
base = json.loads((Path(__file__).parents[1] / "c7/config-cases.json").read_text())["base_env"]
base["BOARD_AUTH_SESSION_KEY"] = base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")
base["BOARD_AUTH_CURSOR_KEY"] = base64.urlsafe_b64encode(bytes(range(32,64))).decode().rstrip("=")
with tempfile.TemporaryDirectory() as root:
    def run(args, expected, env=base):
        res = subprocess.run([exe, *args], cwd=root, env={**env, "LD_LIBRARY_PATH":os.environ.get("LD_LIBRARY_PATH","")}, capture_output=True, timeout=5)
        assert res.returncode == expected, (args, res.returncode, res.stderr)
        text = (res.stdout + res.stderr).decode()
        for key in ("BOARD_AUTH_SESSION_KEY", "BOARD_AUTH_CURSOR_KEY", "BOARD_GOOGLE_CLIENT_SECRET"):
            assert base[key] not in text, "credential disclosed"
        assert not (Path(root)/"data").exists(), "configuration unexpectedly mutated state"
        return text
    assert "sqlite" in run(["check-config"], 0).lower()
    oidc={"id":"staff","issuer":"https://idp.example.invalid/realms/staff","clientId":"local-test","clientSecret":"fixture-oidc-secret"}
    only={k:v for k,v in base.items() if not k.startswith("BOARD_GOOGLE_")}
    def oidc_config(entries, expected, base_env):
        payload=json.dumps(entries,separators=(",",":"))
        result=run(["check-config"],expected,{**base_env,"BOARD_OIDC_PROVIDERS":payload})
        assert oidc["clientSecret"] not in result and payload not in result
        return result
    assert "auth=oidc" in oidc_config([oidc],0,only)
    assert "auth=oidc" in oidc_config([oidc],0,base)
    for bad in ([oidc,oidc],[dict(oidc,issuer="http://idp.invalid")],
                [dict(oidc,id="../google")],[dict(oidc,id="google")],
                [oidc,dict(oidc,id="duplicate-issuer")]):
        oidc_config(bad,78,base)
    assert "PROVIDER_INSTALLATION_UNAVAILABLE" in run(["serve"], 70)
    # Real migration is tested separately; config validation must not create data.
    run(["migrate"], 78, {"BOARD_MIGRATIONS":"check"})
    run(["check-config"], 78, {})
    run(["invalid-command"], 64)
print("root CLI: check-config and fail-closed gates passed")
