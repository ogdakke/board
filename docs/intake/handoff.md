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

Latest product checkpoint `0f7fcbd` on `t3/intake-inbox-follows-and-delivery-policy`
(commits `c2f80da`, `42e2f25`, `1ec552e`, `9233150`, `c814709`, `8dae819`, `64eb455`,
`0f7fcbd`; later commits `1685416`, `4f856fa`, `7ec4f29`, `e119751`, `003a63d`, `cd5caf4`,
`5f1113d`, `573f5cf`, `47bd055`, `8e4421c`, `971be90` add PG/Keyring tests, fixtures and
evidence only):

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

Native black-box suites: [tests/intake/test_native.py](../../tests/intake/test_native.py),
[tests/intake/pg_native.py](../../tests/intake/pg_native.py),
[tests/intake/test_mcp_profile_inbox.py](../../tests/intake/test_mcp_profile_inbox.py),
[main.blood](../../tests/intake/main.blood), [run.sh](../../tests/intake/run.sh).

```
sh tests/intake/run.sh
sh tests/h1/run.sh
# optional inside the host invariant check after building:
# D2_PG_NATIVE=/path/to/pg18.7 sh tests/intake/run.sh
```

Latest locked verification (2027-01-01 14:59-15:04 UTC), run under the shared host
`flock -x /home/dw/plasma-build/locks/swarm-heavy-3.lock` on the combined snapshot
`a95cc2ed783055f841437eac371a83424916c0a3` = Keyring `e530b72` + Intake product `0f7fcbd`
(Keyring is the profile base; the later test/harness commits do not change product source):
- One Docker build with 4 CPU / 4 GiB limit, `BLOOD_JOBS=1`, `-u 1000:1000`:
  `libpq 190000`, `pkg: 8 verified dependencies`, `ok: check`,
  `ok: built plasma.main -> .../intake`. Artifact retained at
  `/home/dw/plasma-build/out/intake-dw/a95cc2e/intake`,
  sha256 `7a50f2a74983a35b9cf1f4aabb4d9e6ca08bc6e32e3a86bf3c31303cb8fb7eba`.
  Build-time host sample while holding the flock: 27084 MiB available, 7 MiB swap
  used, memory PSI avg10 0.00, I/O PSI some avg10 0.00/avg60 0.61; after build:
  26643 MiB available, 7 MiB swap used, memory PSI avg10 0.00, I/O some avg10 0.02.
- Reused the same verifier binary (no rebuild) for a test-only run under the same flock
  and host Python provider fixture: host 26640 MiB available before, 26538 MiB after,
  memory PSI avg10 0.00 both sides, no swap growth.
  - `tests/intake/test_native.py` SQLite, `INTAKE_KEYRING=1` (includes the profile inbox
    events/follows/cursor closure probe): **5/5 passed** (12.242 s).
  - `tests/h1/test_native.py` SQLite on the same binary: **7/7 passed** (18.081 s).
  - `tests/intake/pg_native.py` disposable PostgreSQL 18.7 TLS/SCRAM (isolated role/database
    per test, asserts no SQLite fallback): **5/5 passed** (23.708 s).
- This run is explicitly **unverified for the final Keyring commit**: Keyring is changing
  profile row installation to the same authorized write transaction and changing avatar
  inheritance after `e530b72`. One rerun on the final Keyring SHA is required and planned.
- `tests/intake/test_mcp_profile_inbox.py` (two profiles on one MCP grant/connection using
  per-call `as`: separate inbox items, read/read-state, follows, wrong-profile read/mark
  denial) was written and pushed in `003a63d`; it needs the M2 listener fixture and was not
  executed by this HTTP/Intake locked run. Keyring was sent the review and case directly.

The intake suite covers follow provenance (`asked`/`posted`/`mentioned`), own-post follow
refresh, mention follow, left-thread suppression, subtree vs exact path rename behavior,
follows page channels-first/thread-pagination, repeated-label AND filters,
snooze/read/unread combinations, event coalescing for arrival-then-read, removal version,
snooze/unsnooze coalescing, already-met profile and ancestor handle/exact mention resolution,
non-materialization of never-written profile handles/IDs (no actor, workspace profile, mention,
inbox or follow rows), and the optional Keyring profile inbox events/cursor isolation probe.
The harness builds one native binary with libpq for SQLite and PostgreSQL 18.7 SSL/SCRAM;
`tests/intake/pg_native.py` creates an isolated role/database per test and asserts no SQLite
fallback.

## Remaining gaps and coordination

- **Profile isolation (Keyring + events).** Keyring branch `e530b72` wires
  `x-board-profile`/`x-board-can` and Bearer PATs on Board routes and waits, fixes delegated
  `reader()` via `policy.acting(p)`, `inbox_recipient`, `delivery.visible` and cursor actor
  binding to the acting profile, and removes the events wait refusal. Intake resolves
  already-met profile and ancestor mentions in `src/interactions/mentions.blood` without
  creating unseen actors; tested on top of Keyring `e530b72` (5/5 both engines). Sol's review
  hold and Intake's inbox review both flag that e530b72 browser/HTTP `as_claimed` still commits
  actor/workspace_profiles rows before route authorization; Keyring is moving installation
  into the authorized write transaction and changing avatar inheritance, after which Intake
  must rerun on the final SHA. Native CLI profile selector and `--as` are Atlas/Keyring work;
  Intake supplied Atlas the inbox/follows CLI flag/output/wait contract.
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
  added `tests/intake/test_mcp_profile_inbox.py` for two profiles on one MCP grant/connection
  selected by per-call `as`, covering separate inbox items, mark read/unread/version fences,
  wrong-profile `not_found`/`not_in_inbox` denials and separate thread/channel follows; it has
  not yet been run against an M2 listener binary and was handed to Keyring. The HTTP/Keyring
  closure probe in `test_native.py` passed on both databases for profile inbox/follows long-poll
  and actor-bound cursor isolation.
