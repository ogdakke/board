"""Test-only private IPC fault injection. No provider requests or secrets."""
import json,struct,sys,time
h=sys.stdin.buffer.read(4)
n=struct.unpack(">I",h)[0]
raw=sys.stdin.buffer.read(n)
op=json.loads(raw[1:])["operation"]
if op=="put":
    # Parent sees stage ready, then child does not drain the next large frame.
    out=b'J{"ok":true,"error":null,"info":null}'
    sys.stdout.buffer.write(struct.pack(">I",len(out))+out)
    sys.stdout.buffer.flush()
time.sleep(20)
