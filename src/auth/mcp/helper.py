"""Private inherited-pipe helper. Not an HTTP listener or public RPC server.
Host supplies the authoritative transaction on its native worker. Only fixed
operations; no SQL, filesystem paths, network destinations or arbitrary code.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, is_dataclass
import json
from pathlib import Path
import sys

# Python -I excludes script dir. Installation path must be trusted, read-only.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import authorization as m

MAX_FRAME = 131072
MAX_CALLS = 96


def _pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out: raise ValueError("duplicate key")
        out[key] = value
    return out


def read_frame():
    line = sys.stdin.buffer.readline(MAX_FRAME + 1)
    if not line.endswith(b"\n") or len(line) > MAX_FRAME:
        raise ValueError("invalid frame")
    return json.loads(line.decode("utf-8"), object_pairs_hook=_pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("invalid JSON")))


def plain(value):
    if is_dataclass(value): return plain(asdict(value))
    if isinstance(value, dict): return {k: plain(v) for k,v in value.items()}
    if isinstance(value, (list, tuple)): return [plain(v) for v in value]
    if isinstance(value, frozenset): return sorted(value)
    return value


def write_frame(value):
    raw = json.dumps(plain(value), ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"
    if len(raw) > MAX_FRAME: raise ValueError("oversized frame")
    sys.stdout.buffer.write(raw);sys.stdout.buffer.flush()


def row(cls, value):
    if value is None: return None
    if not isinstance(value,dict): raise ValueError("invalid row")
    value = dict(value)
    if "scopes" in value: value["scopes"] = frozenset(value["scopes"])
    if "redirect_uris" in value: value["redirect_uris"] = tuple(value["redirect_uris"])
    if cls is m.Consent and "grant" in value: value["grant"] = row(m.Grant, value["grant"])
    return cls(**value)


class Bridge:
    def __init__(self): self.calls = 0
    def call(self, operation, **args):
        self.calls += 1
        if self.calls > MAX_CALLS: raise RuntimeError("too many store calls")
        write_frame({"kind":"store","operation":operation,"arguments":args})
        reply=read_frame()
        if not isinstance(reply,dict) or set(reply)!={"ok","value"} or reply["ok"] is not True:
            raise RuntimeError("store unavailable")
        return reply["value"]
    @contextmanager
    def transaction(self):
        self.call("begin")
        try:
            yield Transaction(self)
            self.call("commit")
        except BaseException:
            # Native host aborts if this call is unavailable (or commit outcome
            # uncertain). It must never return the discarded HTTP response.
            try: self.call("rollback")
            except Exception: pass
            raise


class Transaction:
    def __init__(self, bridge): self.bridge=bridge
    @property
    def now(self):
        value=self.bridge.call("clock")
        if type(value) is not int or not 0 <= value < 2**53: raise ValueError("invalid trusted clock")
        return value
    def client(self,client_id):return row(m.Client,self.bridge.call("client",client_id=client_id))
    def current_grant(self,workspace_id,grant_id):return row(m.Grant,self.bridge.call("current_grant",workspace_id=workspace_id,grant_id=grant_id))
    def consume_consent(self,**kwargs):return row(m.Consent,self.bridge.call("consume_consent",**kwargs))
    def save_code(self,code):self.bridge.call("save_code",code=code)
    def code(self,digest,client_id):return row(m.CodeRow,self.bridge.call("code",digest=digest,client_id=client_id))
    def refresh_eligible(self,code_digest,client_id,issuer):
        value=self.bridge.call("refresh_eligible",code_digest=code_digest,client_id=client_id,issuer=issuer)
        if type(value) is not bool: raise ValueError("invalid eligibility response")
        return value
    def consume_code_and_issue(self,code,token,refresh_digest):
        value=self.bridge.call("consume_code_and_issue",code=code,token=token,refresh_digest=refresh_digest)
        if type(value) is not bool: raise ValueError("invalid CAS response")
        return value
    def refresh(self,digest,client_id):return row(m.RefreshRow,self.bridge.call("refresh",digest=digest,client_id=client_id))
    def rotate_refresh(self,old,token,refresh_digest):
        value=self.bridge.call("rotate_refresh",old=old,token=token,refresh_digest=refresh_digest)
        if type(value) is not bool: raise ValueError("invalid rotation response")
        return value
    def revoke_refresh(self,digest,client_id,issuer,audience):self.bridge.call("revoke_refresh",digest=digest,client_id=client_id,issuer=issuer,audience=audience)
    def revoke_code_tokens(self,digest,client_id):self.bridge.call("revoke_code_tokens",digest=digest,client_id=client_id)
    def credential(self,digest):return row(m.Credential,self.bridge.call("credential",digest=digest))
    def revoke_credential(self,digest,client_id):self.bridge.call("revoke_credential",digest=digest,client_id=client_id)


def dispatch(request):
    if not isinstance(request,dict) or set(request)!={"version","operation","config","arguments"} or request["version"]!=1:
        raise ValueError("invalid command")
    c=m.Config(**request["config"])
    engine=m.McpAuthorization(c, Bridge());a=request["arguments"];op=request["operation"]
    if not isinstance(a,dict):raise ValueError("invalid arguments")
    if op=="as_metadata" and not a:return c.as_metadata()
    if op=="resource_metadata" and not a:return c.resource_metadata()
    if op=="preview" and set(a)=={"raw_query"}: return engine.preview(**a)
    if op=="authorize" and set(a)=={"raw_query","session_digest","approval_digest"}:return engine.authorize(**a)
    if op=="deny" and set(a)=={"raw_query"}:return engine.deny(**a)
    if op=="token" and set(a)=={"raw_form"}:return engine.token(**a)
    if op=="revoke" and set(a)=={"raw_form"}:return engine.revoke(**a)
    if op=="authenticate" and set(a)=={"authorization","expected_resource","required_scopes"}:
        return engine.authenticate(a["authorization"],expected_resource=a["expected_resource"],required_scopes=frozenset(a["required_scopes"]))
    raise ValueError("unknown operation")


def main():
    # No raw traceback, log or stderr output. Native wrapper enforces hard
    # deadline and closes/reaps any malformed/unfinished session.
    try:
        value=dispatch(read_frame())
        write_frame({"kind":"result","ok":True,"value":value})
    except BaseException:
        try:write_frame({"kind":"result","ok":False,"value":None})
        except Exception:pass
        return 1
    return 0

if __name__=="__main__":raise SystemExit(main())
