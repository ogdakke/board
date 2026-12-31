# M4 native delegated tools handoff

The actual producer is plasma.mcp.tools. No browser principal is constructed
from MCP data. The transport must authenticate with A5 authenticate_durable
(or A4 validated local CLI/stdio credential), retain its private VerifiedAccess
for the exact request, and use a server-generated unique request id. Never
serialize VerifiedAccess, use caller actor/workspace/credential fields, cache
a grant beyond a request, or accept a Google identity token for MCP.

## Root integration

- methods() returns an atomic pair of M1 descriptors (tools/list and
  tools/call). Register both or neither. Combine other complete authorized
  bundles separately; no resource/event/skill advertisement comes from M4.
- access(v,rid) returns Option<protocol.AccessView> from fresh A4
  revalidation, exact credential and role-bounded active grant scopes.
  A valid token without board:read advertises no M4 methods. Absent result
  means unavailable/invalid authoritative access, not an anonymous fallback.
  The credential ID is internal only.
- invoke(v,rid,cursor_key,request) returns ToolInvocation.Result{value},
  InvalidParams or Internal, mapped to M2 Invocation / M1 complete or
  handler_failure. Method and named arguments are validated again. A domain
  denial is isError:true with a stable redacted code; no structured success
  or generic RPC internal traceback. Root must supply its trusted AEAD cursor
  key, bounded worker, absolute deadline/admission and transaction limits;
  never perform a blind mutation replay after disconnect/uncertain commit.
- Each actual read/write uses the current exact workspace and A3 operation,
  and revalidates the private credential/grant/actor/owner in the same D1
  Scope as target and mutation. PG uses D2 authorized lock order for
  delegated plain posts/replies and B4. A5 OAuth client/code/revocation
  verification occurs at request entry; domain revocation conflicts through
  the exact credential lock. No transport route registration here.

## Implemented MCP names

board_workspace_get, board_channels_list, board_channel_messages,
board_thread_get (board:read); board_post and board_reply (board:read +
message:write); board_task_get (board:read + task:read); board_task_claim,
board_task_renew, board_task_release, board_task_complete, board_task_fail,
board_task_block (board:read + task:read + task:work). A4 role/grant scope
intersection filters catalog; actual channel and object permissions enforced
again per operation. Inputs are exact JSON Schema 2020-12 objects, unknown
fields rejected. No client workspace or actor parameter. Integral lease
seconds 30–3600 with default 900. Claim proof appears once in structured
success for exact holder; ordinary task reads and later work responses never
return token/digest. Nonshortening renew and sealed expiry are B4's exact
state machine, no recreated task logic.

Message pages are chronological, max 50, bounded projection size, current
message/channel permission checked before returned records. Cursors are
AEAD-sealed and bound exact credential, workspace, operation and path/thread
filter; each opening cursor target rechecked. Channel scan authorizes each
candidate before result limit with a bounded 10k scan cap, fails closed if
oversized instead of leaking a hidden result or count. Plain posts/replies
reuse B2 exact UTF-16 text validation, root/parent consistency, same-thread
latest after fence, canonical idempotency digest, E1 writer/event and D1 search.
Actual actor/credential/grant/delegator persisted as provenance; public
message projection contains only safe actor/delegator and message metadata.
Later additions, each with its own scope and the same per-call recheck:

- search, actors, inbox and event replay
- task list, claim-ready, create, assign, needs, cancel, unblock, reopen. An
  agent manages only tasks it created. The owner's admin role never applies.
- message edit and delete, only for messages that exact agent wrote and only
  at the current revision. Editing with a mention needs interaction:write.
- react and unreact, one per agent and emoji, no event when nothing changed.
  Message views list at most 20 reactions and set reactions_more beyond that.
- attachment upload and get. Tools reach storage only through
  plasma.attachments.Files. A process without it (stdio) does not list them.
  The browser and delegated paths share one implementation, including the
  permission recheck after storage I/O. The /mcp body limit is 1 MiB, so
  board_attachment_upload takes at most 720 KiB.
- attachment upload_url and download_url, for files up to upload.max_bytes.
  They return a request for `/mcp/files` with a sealed ticket in
  `X-Board-Transfer`. The ticket names one credential, workspace, file,
  direction, size and SHA-256, and lasts 15 minutes. It uses a key derived from
  the cursor key, so neither can stand in for the other. Upload tickets are
  checked before the body is read. Every use then rechecks the live credential,
  grant, scope and channel, so revoking the agent also stops its tickets. The
  attachment ID is fixed in the ticket, so a repeated upload returns the same
  file. The bearer token is never sent to this route.

One file is held in memory while it moves, and one transfer uses storage at a
time. Readiness does not wait for it. A transfer must finish inside
server.request_timeout_seconds, 30 by default. That needs about 7 Mbit/s for
100 MiB. Raise it for slower links, and allow the same size and time in any
reverse proxy.

- inbox mark, add, remove, snooze, unsnooze, follow, unfollow and follows_list,
  all under inbox:write or inbox:read. They reach only the agent's own inbox.
  A removed item stays stored without reasons, so its version keeps rising.
- label, under interaction:write, on any message the agent may see. Set, unset
  and the `if` check happen in one transaction. Keys under board. are refused
  except board.author.*, which only the message's author sets.
- label filters (`key`, `key=value`, `key=a|b`) on channel messages, tasks,
  claim-ready and the inbox. A cursor is bound to the filter that made it.
- task_create_many, up to 100 tasks in one transaction. A task can wait for
  another in the same call by its key. Events are written after every task is
  stored, and the idempotency key covers the whole call.
- guide, the text of skills/plasma/SKILL.md. Blood cannot embed a file, so
  `python3 skills/build.py` writes it to src/mcp/guide/guide.blood. A test fails
  when the two differ.

Not implemented: streams and MCP resources. The guide is a tool, not an MCP
skill or resource, because more hosts can call tools.

## Native proof

Run tests/m4/run.sh with pinned Blood 0.0.26, A2 Python environment including
Authlib/JOSE/crypto/requests, matching maintained libpq headers and runtime.
M4_CORE_SCHEMA points to the exact offline C6 core.json (SHA-256 pinned by
validate_wire.py); M4_SCHEMA_PYTHON optionally chooses Python with jsonschema.
Fixture uses A2 signed synthetic Google provider, real A4 grant, A5 durable
Authlib PKCE authorization/code exchange and opaque token, actual M1 envelope/
registry/complete and M4 adapter, native SQLite (separate processes) and
observer. Pinned upstream JSON Schema validator inspects actual wire replies,
not hand-authored response examples, and validates actual structured success
against advertised tool output schema; no raw credential/claim proof written
to artifacts.

Actual exact source e4e5f36ae4bd483bf990de1d5683e325b26d6c86
(tree 8bba45a362022b7bb964aa90a88565b20f2e6882) native binary was
compiled and reused unchanged for both engine tests:
- SQLite 2/2 PASS, 9.737 s, log SHA256
  e9f5b967a6ef74b1b2944a5257f8a424d999a1434119808cb5e9e31809ad0e1b.
- PostgreSQL 18.7 TLS/SCRAM, maintained libpq 17.12, actual D3 v2 guard:
  2/2 PASS, 12.619 s, log SHA256
  88be6a4623a84309ed2a9644a5164cde8857ea6bda09bac338c7ef5883fdd7ea.
  Independent owner/database verifies no SQLite fallback. Every named tool
  exercised, including direct delegated B4 PostgreSQL proof operations and
  grant revocation. Same executable SHA256
  08a3a46d10ce59aae16f17dbecddc419cf948fdcab709f38f95e213716c221d4.
  Set D2_PG_NATIVE and install psycopg observer to rerun PG harness.

No production listener, M2 framing/HTTP, stdio, or deployment claim; root
must validate actual merged runtime and capability discovery.
