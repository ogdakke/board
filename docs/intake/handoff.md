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
- Profile mentions: exact `@[<root>+<path>]` mentions resolve existing profile actors and meet
  not-yet-seen valid profiles (plus ancestor profiles) under a root actor that can read the
  channel, inside the mention write transaction. Mention writes with tokens take the global
  identity writer lock before the workspace so the profile rows commit or roll back with the
  post; posts without tokens keep the lighter shared barrier. Verified on a combined snapshot
  with Keyring's uncommitted profile branch: alpha/ghost mentions deliver to their own inbox
  only, profile follows/items/cursor isolation stays intact, and existing Intake + H1 suites
  pass.

## Tests and commands

Native black-box SQLite suite (new): [tests/intake/test_native.py](../../tests/intake/test_native.py),
[main.blood](../../tests/intake/main.blood), [run.sh](../../tests/intake/run.sh).

```
sh tests/intake/run.sh
sh tests/h1/run.sh
```

Locally with pinned Blood 0.0.28 in the `plasma-agent-build` image and an isolated Python
provider fixture:

- `blood --frozen check --all-errors` — ok.
- `tests/intake/test_native.py` — 4/4 passed.
- `tests/h1/test_native.py` — 7/7 passed.
- Combined snapshot with Keyring `21cc7ff`: profile isolation probe passed (two profiles on
  one PAT: separate inbox, follows, reply attribution, edit denial, cross-profile cursor
  rejection), narrowed inbox probe returns `404 message_not_found` for hidden add/thread
  follow and `403 forbidden` for channel follow, profile mention delivery passed, and Intake
  4/4 + H1 7/7 passed.

The intake suite covers follow provenance (`asked`/`posted`/`mentioned`), own-post follow
refresh, mention follow, left-thread suppression, subtree vs exact path rename behavior,
follows page channels-first/thread-pagination, repeated-label AND filters,
snooze/read/unread combinations, event coalescing for arrival-then-read, removal version,
snooze/unsnooze coalescing, and standalone profile mention materialization/delivery (unseen nested profile, ancestor relation, inbox item, mentioned follow, nonexistent root rejected).

## Remaining gaps and coordination

- **Profile isolation (Keyring + events).** Keyring branch `21cc7ff` wires
  `x-board-profile`/`x-board-can` and Bearer PATs on Board routes and waits, fixes delegated
  `reader()` via `policy.acting(p)`, `inbox_recipient`, `delivery.visible` and cursor actor
  binding to the acting profile, and removes the events wait refusal. Intake adds exact
  profile mention resolution/materialization in `src/interactions/mentions.blood` and takes
  the global writer lock for mention-bearing writes; tested cleanly on top of Keyring's
  committed branch. Native CLI profile selector and `--as` are Atlas/Keyring work; Intake
  supplied Atlas the inbox/follows CLI flag/output/wait contract.
- **Event delivery for profiles (Beacon).** Keyring's committed branch binds `delivery.visible`
  inbox subjects and sealed cursors to `policy.acting(p)`. Native SSE stream route remains
  Beacon/Window work; Intake confirmed the inbox/follows envelope/invalidation contract in the
  dedicated SSE thread.
- **Read-time delivery ledger.** Upstream scans the board log per reader on inbox reads using
  a durable `taken` cursor: events written while a reader is denied are passed over for good
  once scanned, while events written during a temporary denial that is lifted before the next
  read are delivered. Plasma currently fans out at write time. Existing repository and HTTP
  tests assert the current write-time rows, so this remains an explicit architectural gap
  rather than a silent rewrite.
- **Snooze/wake.** Manual unsnooze and expired snooze return to the list; `/me/inbox/events`
  synthesizes `woke` from `snoozed_until_ms` without a durable event or version bump. The web
  client currently refreshes on a snooze timer. Durable wake coalescing is shared with Beacon.
  Plasma keeps its existing 2-year snooze ceiling (covered by existing M4 tests) and MCP cap.
- **Profiles on shared OAuth MCP connection.** Keyring owns selector (`as` + connection
  `x-board-profile`), actor materialization and `VerifiedAccess`/`Principal.acts_as`. Intake
  will consume the acting profile for inbox/follow state and verify two profiles on one grant
  have separate inboxes, follows, cursors, read/unread state, and that a sibling/foreign
  profile cannot read or mutate another's inbox.
