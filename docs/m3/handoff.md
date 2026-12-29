# M3 native local stdio, one-shot core

Run `board serve --transport stdio` on a trusted service host with the
existing runtime configuration and already-applied compatible database schema.
The browser owner must first establish a normal scoped grant, then make an
authenticated same-origin CSRF-protected POST to
`/api/credentials/issue-local` with exactly
`workspaceId, grantId, scopes, ttlMs`. The current C3 grant authority,
scope subset, owner and expiry checks run in the actual mutation transaction.
The response is no-store and returns `credentialId, token, expiresMs` once.
Use an owner-readable/writeable protected regular file (0600 or tighter);
do not log, pass on argv, place in URLs, or set the token itself in environment.
Set **only its path** as `BOARD_LOCAL_CREDENTIAL_FILE`, with the explicit
`BOARD_LOCAL_WORKSPACE`. These variables are rejected outside stdio.
The server fixes audience to its configured public origin + `/mcp-stdio`.
The remote OAuth MCP HTTP endpoint rejects this credential kind. Owner
credential revocation uses the authenticated POST `/api/credentials/revoke`
with `workspaceId, grantId, credentialId` and grant authority checked under lock.
The revoked token cannot authenticate a subsequent stdio call.

This process is a server, not a local database client authorization bypass.
It uses the same authoritative scoped M4 domain handlers as HTTP, and does
not accept caller-supplied identity metadata. The operator requires local
trusted runtime access to the configured provider and DB; it is not a
remote delegated client grant to shell/database/secret access. Uses a schema
check and the existing provider lifecycle guard. SQLite requires an exclusive
server lock: stop the other server before switching to stdio mode. PostgreSQL
holds its shared schema guard on the same live verified DB connection.
No local
credential provisioning from command line or direct DB insert. No migration
or HTTP listener in stdio mode. No active concurrent stream is advertised.

UTF-8 newline-delimited compact JSON-RPC is the only stdout output; redacted
fixed diagnostics go to stderr. Up to 262144 input bytes per frame and
1048576 response bytes. Malformed UTF-8/JSON receives parse error; oversize
and partial-at-EOF terminate fail-closed; complete nonnotifications preserve
exact request ID. Each request independently authenticates live
credential/grant and uses M1 discovery and M4 current policy. Unknown or
already-completed cancellation IDs are ignored. Requests in this implemented
catalog are serialized one-shot operations; do not claim concurrent active
request or event-stream cancellation, subscription interleaving, or full M6
delivery. EOF ends cleanly once outstanding one-shot operation has ended.
No DB transaction awaits client acknowledgement.

## Actual independent integration

`tests/m3/check.py` runs the actual native root product on disposable
SQLite and PostgreSQL 18.7 TLS/SCRAM, using existing signed synthetic Google
fixture, real native actor/grant issue and real owner credential endpoint,
then official pinned @modelcontextprotocol/client 2.6.0 stdio transport.
No live accounts/keys. It checks post/idempotent retry/conflict/direct
reply/read, exact read-only SQL durable identity + credential/grant/owner
attribution, event log and receipt counts. It verifies denied unsigned,
bad-CSRF, extra audience input and local bearer on HTTP, raw request ID
correlation, malformed UTF-8, oversize/truncated frames/EOF, protected
file/symlink/wrong token/workspace/audience checks, signed credential revoke,
and no new mutations. PostgreSQL additionally verifies revocation between
calls in the same live stdio process while an owner HTTP listener is active. Native compiler/build and both fixture engines passed.
The test emits only backend labels and PASS; no raw bearer, row identifiers,
fixture paths or provider diagnostics. This is native product evidence,
not a same-revision release proof, nor a live formal F14 replay.

Example invocation (all paths are local **disposable** inputs):
```sh
python3 tests/m3/check.py --binary /path/to/board \
  --revision "$(git rev-parse HEAD)" --sdk-root integrations/executor \
  --fixture-venv /path/to/fixture-venv --pg-native /path/to/pg18-native \
  --scratch /path/to/disposable-test-dir --backend both
```

Follow up: independent formal F14 stdio capture/replay with exact build
provenance; active streams and cancellation with M6. Do not mark the entire
formal release matrix complete from this smoke.
