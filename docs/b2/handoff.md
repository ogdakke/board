# B2 — authenticated message slice (SQLite, browser only)

## Boundaries and integration

This lane owns only `src/messages/`, `tests/b2/` and this document.
Use with the coordinator's D1/A2/A3/A0 integration, B1 workspaces, and
E1 message-plan transaction primitives. It does not open a database, fall
back to another DB engine, mint a fake browser principal or expose a route.
D2 is not present; reject PostgreSQL at startup until its actual scoped
repository and E1 transaction implementation exist.

1. Authenticate each request using A2; unsafe verbs require verified browser
   session, exact origin and CSRF. Pass only the resulting A2 `Principal`,
   service-generated request ID and explicitly selected workspace to B2.
2. B2 resolves channel, root and exact reply-to from D1 inside the same
   transaction; B1 reconstructs current policy context; A3 binds and consumes
   the actual target and referenced resources. Role, current membership,
   channel visibility/explicit access, credential validity, exact author and
   moderation checks remain authoritative inside D1. Never create an A2
   principal from JSON, a client header or a requested actor ID.
3. `create` generates opaque message/thread/event IDs with A0. The optional
   idempotency key is actor+workspace scoped in E1's `post.create` namespace.
   Digest is SHA256 of a fixed-position JSON array of operation, target kind,
   actual requested path (or exact parent ID and optional after ID) and
   preserved text, not raw request JSON. Replay rechecks read access to the
   actual persisted original result, before returning its ID. A successful
   retry never writes another event or advances message version. If a
   previously requested channel path has since been renamed, the old path
   fails closed; own-key GET still resolves visible content by stable ID.
4. Message state, search projection, retry record and exactly one C8 event
   commit with one D1 writer lock. Use `begin_message`/`finish_message`
   rather than nested generic callback forwarding (Blood compiler limitation).
   All errors propagate to the transaction boundary. No automatic retry of
   unknown commit outcomes; clients may retry creation with the same key.
   Edit/delete compare actual revision and rely on D1 CAS; deleted messages
   return a tombstone without private content. Direct replies store null
   reply_to; nested replies store exact parent's ID and stable root/thread.
   After-fence requires same-thread latest row, using D1's strictly monotonic
   message creation order rather than random-ID ordering on tied wall clocks.
5. The native text validator counts UTF-16 code units, rejects NUL and
   all-whitespace text, preserves original whitespace. Text-only slice:
   attachment, label, structured/sync/block/task writes must explicitly be
   rejected by H1, not treated as text posts. Root/reply creation rejects a
   deleted parent/root; thread identity remains readable. Deleting a root with
   live task state remains D1 conflict pending B4 task fencing.

## H1 service API

Namespace `plasma.messages`.

- `create(p, request_id, ws, target:PostTarget, text, key:Option<str>)`
  returns E1 `WriteResult{result_ref,replayed,changed}`. Target is
  `.Channel(path)` OR `.Reply{parent_id,after:Option<str>}`; after fence
  belongs only to reply. H1 must reject invalid XOR or unsupported options.
- `edit(p, request_id, ws, id, text, revision:Option<i64>)`,
  `delete(p,request_id,ws,id,revision:Option<i64>)` return WriteResult.
- `read_message(p,request_id,ws,id)`, `read_post(p,request_id,ws,key)`
  return actual safe MessageView, second looks up only current actor's
  creation key. Credential, grant, private attachment object keys and
  raw DB rows are never returned.
- `list_channel(p,request_id,ws,path,after:Option<str>,limit)` newest
  bounded page oldest-first by default, after validated as same-channel ID.
- `read_thread(p,request_id,ws,id,after:Option<str>,limit)` resolves root
  even for a nested input ID, returns `ThreadPage{root,page}`. Page contains only replies; D1 excludes the root before LIMIT. The root
  is returned separately and remains valid as a forward-pagination anchor.
  Page fields `messages,next_after,event_head` – next_after is internal last
  observed message ID, event_head internal committed log position. Seal
  appropriate scope/actor/operation/filter/authorization epoch in opaque
  C2/C8 transport cursors. Do not send raw event_head/count as a client cursor.
- `list_channel_threads(p,request_id,ws,path,before:Option<ThreadCursor>,limit)`
  only an exact channel (scope enforced before D1 ranking), newest activity
  descending and backward pages. `ThreadSummary{message,replies,last}`,
  `ThreadSummaryPage{threads,next_before,event_head}`, cursor
  `ThreadCursor{ms,id}` internal activity timestamp and last message ID.
  Deleted root remains visible; deleted replies excluded from count/activity.
  Other filters, global list, forward traversal not advertised until genuine
  authorized query ports exist.
- `MessageView`: id, channel path, channel_id, thread_id, root_id,
  reply_to_id, actor_id, safe author (actor, optional principal, profile),
  text (tombstones empty), created_ms, edited_ms, deleted, revision, version.
  Author profile maps human to person; no credential identifier.
- Explicit error types: B2 InvalidRequest/TextTooLong/MessageNotFound/
  InvalidAfter/NewerMessage/RevisionConflict/MessageDeleted/Corrupt/
  UnsupportedFeature; A2/A3/B1 auth and E1 DuplicateId errors are preserved.
  H1 maps hidden or missing objects to their same route-specific sanitized
  404; distinguish permission errors and conflicts without leaking details.

## Search projection (original v1–v7 implementation; superseded by v8)

See [B5 literal search](../b5/handoff.md) for the current Unicode substring projection.

`literal_terms(s)` lowercases ASCII A–Z, splits on ASCII punctuation and
whitespace, retains ASCII alphanumerics and exact non-ASCII UTF-8 bytes.
Each token becomes `t` plus lowercase hex bytes; whitespace separates
encoded tokens. The terms are data, not raw FTS syntax. Text is already
bounded and validated before the index is updated. B5 must reuse the same
function for the supported literal query baseline or coordinate a migration
for any broader Unicode-aware normalization; no Unicode NFC/casefold claim.
B5 query limit and permission filtering are required separately; search is
not advertised by B2. Index mutations are in the same commit as the message
and event.

## Reproduction

Use actual pinned Blood 0.0.26, SQLite-backed D1, A1 helper Python dependency
environment (joserfc, cryptography and requests), and OpenSSL 3 development
library. Merge A0, B1, E1, A2/A3 and coordinator D1 read/order ports first.
From merged branch:
```sh
BLOOD_TOOLCHAIN=local BLOOD_JOBS=1 A2_PYTHON=/absolute/path/to/venv/bin/python tests/b2/run.sh
```
This uses the actual native source and signed synthetic OIDC exchange fixture
(A2). It runs independent fresh SQLite databases; no production credential,
Google traffic or live customer data. Fixture-only SQL inspects persisted rows,
creates adversarial ACLs and aborts event insert after a real mutation.

## Scope gaps

PostgreSQL D2, A4/A5 agent and remote principals, B3 reactions/labels/mentions/
inbox, S3 attachment write/linking and B4 tasks are not implemented or
advertised by B2. Full C2 thread filters/forward traversal and portable
Unicode search are outstanding. Actual H1 wire conformance, browser HTTP
session/origin and event cursor sealing require integrated H1/E2 tests.
No deployment or release in this lane.

## Native evidence (2026-12-29)

Native source compiled with `blood --frozen check --all-errors` and
`blood --frozen build --dev --opt 0 --lto off`, compiler pin
`5e39bf1df33b6f948a10ad29dc8060682bf0233d`.
Fixture result: **3 passed, 0 failed, 0 skipped**, 46.910 seconds with
A2 signed synthetic Google exchange, actual SQLite, A3, B1 and E1.
- Creation/retry, exact author and direct/nested parent, own-key lookup,
  latest summaries/backward page, rename preserving stable IDs, wrong-parent
  after, normalized search projection, revision conflict, moderation,
  tombstone and 6 exactly-matching events.
- Newest channel page, forward page keys, cross-channel cursor rejection,
  hidden channel denial and retry visibility restoration, foreign workspace
  denial and stale revoked principal.
- UTF-16/NUL/whitespace validation, SQLite trigger-aborted event insert proving
  message/search/idempotency/event/head rollback, retry once, four concurrent
  after-fenced replies (one winner, three newer-message conflicts).

Tested coordinator local D1 read/order/summary port commit
`043b906f96790b18b3c81c3cf267c9c79dd75f0e` with frozen D1/A2/A3 and A0
source integrated; E1 remote `7a5e454e3b6349fded8a5751606a6647dc6e21fe`.
B1 producer was supplied directly by B1 owner at test time; source Git blob
hash recorded below. Coordinator should rerun on combined remote candidate.

B1 source blob: `005dc4e38eccb391eb463b60fe4635e4be7d77d4`. D1 entity source blob: `31bd8d9c3e419105782f13e7482b707d57197036`. E1 source blob: `1b456f3aa4484660149ea287f3ae1a66d6f4a5b6`.
