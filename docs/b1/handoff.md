# B1 workspace and channels

Native SQLite/browser-session product implementation; no HTTP handlers or
capability registration by this lane. Dependencies: D1
2eccd2e494996b71cb1b1baac309a0d32c1e5a6e, A2
41fc4536f4d77601241b9f444d9a65c770e2d3f0, A3
b7e782ff7b0d96ea9155633ebbc108068b6deed4, coordinator typed workspace ports,
transaction identity, and visibility-filtered path-prefix pagination through
remote integration candidate 1d318645cebed2bab5643fd2a9d7b4ddfd5d80dd (includes eb9cdd3),
plus the coordinator correction replacing the correlated channel_access EXISTS
with an equivalent visibility-filtering LEFT JOIN (native driver rejects
the original query with sql.Error.Usage).
No new root dependencies: use pinned sql + sql.sqlite + A2 Google helper.

## Integrating

Only authenticated browser sessions are currently supported. H1/H2 must call
A2 authenticate_browser for safe requests and authenticate_unsafe (same-origin,
CSRF) for unsafe requests, passing the returned opaque Principal. Never read a
principal, actor ID, credential, policy context or authorization permit from
request JSON. Use a fresh cryptographically random server request ID; not a
caller-provided header. Generate opaque channel IDs using the maintained
randomness boundary (A1 new_browser_binding or A0 trust).
Do not accept arbitrary client-supplied channel IDs as the trusted ID argument.

| Operation | Typed API in plasma.workspaces | Authorization |
|---|---|---|
| list current workspaces | list_workspaces(p,after_id,limit) | A2 exact current principal under global read; active memberships only |
| read workspace | read_workspace(p,request_id,ws) | workspace.read |
| read own membership | membership(p,request_id,ws) | workspace.read |
| list workspace members | list_memberships(p,request_id,ws,after_id,limit) | membership.list, admin/owner |
| GET /channels | list_channels(p,request_id,ws,prefix,after_path,limit) | channel.list + channel.read |
| POST /channels | ensure_channel / create_channel | channel.create: read+post at path (member+; scopes, grants, role and x-board-can clipped; Board writes.ts:894-897) |
| POST /channels/rename | rename_channel(p,request_id,ws,old_path,new_path) | channel.update, admin/owner + current channel visibility |
| internal channel lookup | read_channel(p,request_id,ws,path) | channel.read |

ChannelPage { channels: Vec<D1.Channel>, next_path: Option<str> } provides
permission-filtered **internal** keyset page; prefix empty = all, concrete
path = exact, trailing slash = descendants only. Reject wildcard, uppercase,
repeated or leading/trailing slash on concrete paths, or length beyond 2048.
Default limit 100 (H1), valid range 1–500. H1 must bind an opaque signed cursor
to workspace, actor, operation, filter and authorization epoch; never expose or
accept raw after_path/after_id as an external cursor. Channel create is
workspace-visible, not implicit on posting. Restricted channels already in
storage remain hidden from everyone without explicit access, including owners.
Rename preserves stable channel ID and all referencing content.

A2 already implements invitation issue/revoke and binding acceptance via
verified Google OIDC. Do not fork its policy or secret storage. Only human
admin/owner may invite; admin cannot invite admin, no owner invites; explicit
email (verified at callback) or issuer/subject binding, finite expiry, one-use
and revocable. Bootstrap creates the first workspace and owner atomically.
A2's credential omits workspace:create by design, so no additional workspace
creation endpoint or open signup is implemented. No membership change/removal,
restricted-access modification, delegated transport or PostgreSQL support is
advertised here; wire only the implemented operations.

## B2/shared transaction boundary

browser_context(scope,p,request_id) calls A2 revalidate_workspace within the
actual D1 transaction, loads current role and uses the D1 transaction ID/clock.
workspace_target(scope) resolves the workspace row. channel_target(scope,ctx,row)
resolves actual channel row + explicit visibility membership; set trusted
object IDs/owners/references on the returned target as required by the A3
operation. consume(ctx,op,t) authorizes and immediately consumes A3 permit,
returning trusted ActorAttribution. Do not cache it or expose it across tx
callbacks. authorize_channel(scope,p,request_id,path,op) is only for
channel-level ops without required object/refs (e.g. message.create).
Returns AuthorizedChannel { channel, actor }; B2 must resolve message/reply/
thread/etc and consume actual object target inside same original scope.

Mutations use D1 single serialized write; current auth, mutation and epoch
update commit or roll back together. No channel/workspace/invitation event
kind is registered in the C8 catalog, so B1 deliberately does not fabricate
an event or cursor. E1 handles registered message/task events. A collision
returns ChannelExists, no conflicting row/hidden metadata; not-found/hidden
and tenant-missing must map to identical external not_found per C2/C3.
Auth errors map via A2/A3; SQL/commit-unknown/internal errors redacted.
Channel path malformed -> invalid_request, duplicate -> channel_exists,
channel read missing -> channel_not_found (same for hidden). This is
domain authorization, not standalone H1 wire compatibility.

## Evidence

Run A2_PYTHON=/absolute/path/to/python tests/b1/run.sh (Python packages
from A1 requirements; signed synthetic Google fixture; no real user data).
Use distinct absolute disk TMPDIR and XDG_CACHE_HOME, BLOOD_JOBS=1, and
cooperative build lock during swarm. Tests cover signed verified principals,
owner/member privilege separation, exact and subtree list, 501 hidden
channels before visible page, restricted access, absent/cross-tenant denial,
rename stable ID, rollback on stale session, concurrent duplicate create,
and A2's invite binding/reuse/revocation. Only test fixture inserts synthetic
foreign/restricted rows directly in SQLite. An H1 HTTP cursor/wire integration
test and actual Google login remain separate acceptance gates. D2 must
implement equivalent repository ports; no runtime fallback to SQLite.
