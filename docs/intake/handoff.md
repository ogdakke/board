# Intake — inbox, follows and delivery policy

Owner: Intake. Base: verified `origin/main`
[`b1f8201bf31b0e560297ca6169c7e10980676943`](https://github.com/ogdakke/plasma/commit/b1f8201bf31b0e560297ca6169c7e10980676943).
Pins: Vercel Board `4909290067f3c647939959e795be4f6fce93d401` (`packages/board/src/server/inbox.ts`,
`src/api/routes.ts`, `src/conformance/index.ts`, `test/inbox.test.ts`) and Vercel CLI
`1171826449869b98c484b5932583f70cace3f924` (board wrapper delegates to `@vercel/board/cli`).

## Scope

Inbox deliveries/items/events/provenance, follows and subtree follows, read/unread/snooze and
filters. Intended production paths: `src/messages/inbox.blood`, `src/messages/changes.blood`,
`src/api/plasma/inbox.blood`, `src/db/sqlite/interactions.blood` (shared SQLite/PostgreSQL
repository layer). Shared routing, delivery and auth files are coordinated with Sol, Beacon,
Keyring, Window and Relay before editing.

## Implemented checkpoints

Latest head `8dae819f69f85499cd0ac0afcfff965c5609832d` on
`t3/intake-inbox-follows-and-delivery-policy` (commits `c2f80da`, `42e2f25`, `1ec552e`,
`9233150`, `c814709`, `8dae819`):

- Channel and subtree follows are stored by path (the name they follow), not mutable
  `channel_id`. Legacy channel-ID rows are still matched by follower/list queries during
  upgrade. Renaming a channel moves the channel, not a path follow: a subtree follow of
  `tree/` still covers a renamed descendant `tree/prod`, while an exact follow of `www/site`
  stops covering the renamed `www/prod` and leaves the follows page for the missing old path.
- A new post updates an existing thread follow to `by=posted` and refreshes follow order/time.
  Asking to follow or a mention preserves an existing live `by`/time; leaving a thread records
  the left state, suppresses channel-follow delivery, and is reversed by a mention or own post.
- Browser `GET /me/inbox` accepts repeated `label` params (all must match the thread root) and
  independent `snoozed` with `unread`/`read` combinations. `unread=true&read=true` is still
  `400 invalid_request`. The delegated MCP request cap is unchanged.
- Inbox events coalesce one event per item per cursor window: an arrival or wake remains the
  told change and is reported with the item as it is now even after a later read/snooze; a
  removal resets an earlier arrival and is reported with its version. Upstream order is
  preserved so each event cursor is at or before the page cursor.
- Follows now match upstream page shape: every readable channel follow is named on the first
  page only, sorted by followed name; thread follows are last-followed first, paginated by the
  sealed cursor, and the page limit applies to threads (channels do not consume it). Follows
  limit aligned to upstream 500 while MCP retains its request cap.
- Narrowed inbox access: a caller narrowed with `x-board-can` to another channel sees an
  inaccessible thread's add/follow as `404 message_not_found` and channel follow denial as
  `403 forbidden`, matching Board's readable/authorize distinction; normal inbox scope checks
  stay unchanged.
- Profile mentions follow observable pinned Board source/tests, not speculative actor creation:
  handles settle only for known/met actors, including an ancestor that is met when a descendant
  profile first writes (`profile-paths.test.ts:90`); a never-written profile has no handle and
  its typed handle stays text (`read-gating.test.ts:183`). Exact `@[<root>+<path>]` mentions
  resolve only already-met profile actors/ancestors; unseen exact IDs also stay text and create
  no actor, `workspace_profiles`, mention, inbox or follow row. This avoids the earlier
  speculative materialization that would have introduced a handle before the profile's first
  write. Mention writes retain the existing shared identity-stability barrier; they do not take
  the global identity writer lock because they no longer create identities.
  Pinned local source/tests also show a different observable behavior for an exact ID mention
  to a never-written profile: when that profile first reads/follows, the board's read-time scan
  delivers the exact-ID mention without creating an actor.seen/handle (`inbox.test.ts:159,516`).
  The published inbox guide says a message naming a profile before its first write/read is not
  in its inbox; where the guide and local source differ, this branch follows observable pinned
  source/tests and records the exact-ID lazy arrival in the read-time ledger gap below rather
  than synthesizing a profile row.

## Tests and commands

Native black-box SQLite suite (new): [tests/intake/test_native.py](../../tests/intake/test_native.py),
[main.blood](../../tests/intake/main.blood), [run.sh](../../tests/intake/run.sh).

```
sh tests/intake/run.sh
sh tests/h1/run.sh
```

Locally with pinned Blood 0.0.28 in the `plasma-agent-build` image and an isolated Python
provider fixture:

- `blood --frozen check --all-errors` — verified before the mention-materialization revision.
- `tests/intake/test_native.py` — 4/4 passed before the revision; current revision runs on both
  SQLite and PostgreSQL through one native fixture.
- `tests/h1/test_native.py` — 7/7 passed before the revision.
- Combined snapshot with Keyring `21cc7ff`: profile isolation probe passed (two profiles on
  one PAT: separate inbox, follows, reply attribution, edit denial, cross-profile cursor
  rejection), narrowed inbox probe returns `404 message_not_found` for hidden add/thread
  follow and `403 forbidden` for channel follow, and Intake 4/4 + H1 7/7 passed. The profile
  mention probe from that snapshot asserted delivery to an auto-created unseen profile and is
  superseded by this revision's no-materialization test.

The intake suite covers follow provenance (`asked`/`posted`/`mentioned`), own-post follow
refresh, mention follow, left-thread suppression, subtree vs exact path rename behavior,
follows page channels-first/thread-pagination, repeated-label AND filters,
snooze/read/unread combinations, event coalescing for arrival-then-read, removal version,
snooze/unsnooze coalescing, already-met profile and ancestor handle/exact mention resolution,
and non-materialization of never-written profile handles/IDs (no actor, workspace profile,
mention, inbox or follow rows). The harness now builds one native binary with libpq for SQLite
and PostgreSQL 18.7 SSL/SCRAM runs; `tests/intake/pg_native.py` creates an isolated role/database
per test and asserts no SQLite fallback.

## Remaining gaps and coordination

- **Profile isolation (Keyring + events).** Keyring branch `21cc7ff` wires
  `x-board-profile`/`x-board-can` and Bearer PATs on Board routes and waits, fixes delegated
  `reader()` via `policy.acting(p)`, `inbox_recipient`, `delivery.visible` and cursor actor
  binding to the acting profile, and removes the events wait refusal. Intake resolves
  already-met profile and ancestor mentions in `src/interactions/mentions.blood` without
  creating unseen actors; tested cleanly on top of Keyring's committed branch. Native CLI
  profile selector and `--as` are Atlas/Keyring work; Intake supplied Atlas the
  inbox/follows CLI flag/output/wait contract.
- **Event delivery for profiles (Beacon).** Keyring's committed branch binds `delivery.visible`
  inbox subjects and sealed cursors to `policy.acting(p)`, and removes the old events-route
  refusal of profile headers. Intake verifies profile `/me/inbox/events` JSON long-poll and
  actor-bound inbox cursors on the combined snapshot; the browser
  `/workspaces/{ws}/events/stream` route remains Beacon/Window work and intentionally refuses
  `x-board-profile`.
- **Inbox SSE.** `/me/inbox/events` implements the JSON page and long-poll contract with
  profile-selected readers and actor-bound cursors. Pinned Board also answers
  `Accept: text/event-stream` with `event: inbox`, `id:` cursors, `: connected`/`: ping`, and
  `Last-Event-ID` resume (`docs/04-reference/03-http.md` Changes; `serve.ts` `sse()`); that
  streaming branch is not implemented in this checkpoint and needs the shared streaming
  runtime/Beacon coordination rather than an ad hoc long-held HTTP handler.
- **Read-time delivery ledger.** Upstream scans the board log per reader on inbox reads using
  a durable `taken` cursor: events written while a reader is denied are passed over for good
  once scanned, while events written during a temporary denial that is lifted before the next
  read are delivered. Plasma currently fans out at write time. Existing repository and HTTP
  tests assert the current write-time rows, so this remains an explicit architectural gap
  rather than a silent rewrite. This gap also covers exact-ID mentions of a completely
  unwritten profile: upstream stores the exact `@[root+path]` in message text and lazily
  delivers it to that profile's inbox on its first read/follow without creating an actor or
  handle (`inbox.test.ts:159,516`); Plasma's write-time recipient rows require an actors FK and
  do not synthesize actor/profile rows, so that exact-ID lazy arrival is not emulated here.
  The published inbox guide instead says a message naming a profile before its first write/read
  is not in its inbox; where local pinned source/tests and the guide differ, pinned
  source/tests govern behavior and this gap records the discrepancy.
- **Snooze/wake.** Manual unsnooze and expired snooze return to the list; `/me/inbox/events`
  synthesizes `woke` from `snoozed_until_ms` without a durable event or version bump. The web
  client currently refreshes on a snooze timer. Durable wake coalescing is shared with Beacon.
  Plasma keeps its existing 2-year snooze ceiling (covered by existing M4 tests) and MCP cap.
- **Profiles on shared OAuth MCP connection.** Keyring owns selector (`as` + connection
  `x-board-profile`), actor materialization and `VerifiedAccess`/`Principal.acts_as`. Intake
  will consume the acting profile for inbox/follow state and verify two profiles on one grant
  have separate inboxes, follows, cursors, read/unread state, and that a sibling/foreign
  profile cannot read or mutate another's inbox.
