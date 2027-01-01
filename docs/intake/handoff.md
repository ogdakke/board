# Intake candidate 1 — non-profile inbox/follows slice

Owner: Intake. Base: latest `origin/main`
`b1f8201bf31b0e560297ca6169c7e10980676943`.

This candidate contains only the Intake work that does not depend on Keyring's
profile identity changes:

- Channel/subtree follows stored by path (not mutable channel id) with legacy
  channel-id matching during upgrade, rename semantics, left-thread state,
  posted/asked/mentioned provenance, own-post follow refresh and channel-first
  follows pagination with upstream limit 500.
- Independent `snoozed`/`unread`/`read` inbox filters and repeated `label` AND
  filters (MCP cap unchanged), plus `unread=true&read=true` rejection.
- Coalesced inbox events (arrival/wake precedence, removal version) and
  due-snooze wake precedence over row change.
- Narrowed `x-board-can` inaccessible thread add/follow `404 message_not_found`
  and channel follow denial `403` (normal inbox scope checks unchanged).
- Legacy channel-id follow rows remain readable and are converted only when
  that actor touches the row: status and delivery read path and channel-id
  keys, the follows list dedupes to one row per followed name, re-follow
  replaces the legacy row with the path row without a duplicate or false
  `changed`, and unfollow removes both forms in the same transaction.
  `tests/intake/test_native.py` seeds legacy channel and subtree rows on both
  databases and covers status, list, delivery, re-follow, unfollow and
  no-delivery-after-unfollow, plus rename with both legacy and path rows.
  Pinned upstream follow-by-path: Board `src/server/inbox.ts:56-60,852-857,
  874-878`, `test/inbox.test.ts:1691-1702`, `docs/01-board/12-inbox.md:59-88`.
- Rollback note for the path-keyed follow rows: rolling back to the previous
  binary leaves path-keyed channel follows ignored until the new version is
  back on; no follow rows are deleted or rewritten by a migration, so no rows
  are lost.
- Native SQLite + disposable PostgreSQL 18.7 TLS/SCRAM fixture and tests.

Pinned Board `4909290067f3c647939959e795be4f6fce93d401` profile mention/actor
behavior, composited profile inbox/events closure probes, and the two-profile
MCP black-box case remain on `t3/intake-inbox-follows-and-delivery-policy` and
must land after Keyring's profile transaction/avatar work. No profile slice or
mention-materialization change is included here.

# Intake candidate 2a — non-parking inbox slice

Branch `swarm/candidate-intake-2a` is based on `origin/main` (Relay's pending
merge is folded in before push). It keeps only the Board inbox parts that do
not park rows:

- **Page window and lookahead**: `inbox_browser` reads up to 500 raw items
  from `inbox_rows_window` before applying thread-root label filters, advances
  `older` to the last looked row even when the filtered page is short or
  empty, and returns a 500-item unfiltered page with `older` while more
  remain. Pinned Board `4909290067f3c647939959e795be4f6fce93d401`
  `packages/board/test/inbox.test.ts:1169` (and `src/server/inbox.ts` page
  window; `docs/01-board/12-inbox.md:51-54`).
- **Snooze limit**: removes the two-year maximum; future dates are accepted,
  past dates still return `400 invalid_request`. Pinned Board
  `packages/board/test/inbox.test.ts:1280` (`docs/01-board/12-inbox.md:105-114`).
- `tests/intake/test_native.py` adds focused tests for both behaviors, and
  `tests/intake/pg_native.py` adds the same bulk seeding helper for
  PostgreSQL 18.7 so the page-window test runs on both databases.

Assigned task author fields (`assignedBy`/`needsBy`) and `noSync` are dropped
from this slice because Queue's `swarm/candidate-queue-2` owns both the
message wire `noSync` and task wire author fields (`src/api/plasma/plasma.blood`,
`src/api/plasma/inbox.blood`, `src/tasks/tasks.blood`).

Parked hidden delivery is split to `swarm/candidate-intake-2b` and is not part
of this branch.

# Intake candidate 2b — parked hidden delivery

Branch `swarm/candidate-intake-2b` is stacked on `swarm/candidate-intake-2a`
(`75e7d39`, with Relay's main merged before push). It adds only parked hidden
delivery and the review fixes; the page window and snooze limit stay in 2a.

Design (no schema migration):

- A hidden arrival for a reader who may later be let in is parked in a
  synthetic inbox shadow row (`item_id="@pending:<root>"`), version `1`.
  Its `reasons_json` is valid inactive JSON `'[]'`, its
  `snoozed_until_ms` is the negative sentinel `-1`, and its reasons are
  encoded in `unread_task` until promotion. Main `92712d8` therefore ignores
  the row in every read/list/mark path and never fails decoding it.
- `pending_notify` parks or coalesces hidden arrivals without touching an
  already delivered item, so a hidden reply added to an existing thread is
  counted when access returns before the reader looks (Board
  `inbox.test.ts:204`).
- `inbox_prepare` first does a read-only pending check; only if parked rows
  exist does it open a write transaction. It promotes readable shadows into
  the visible item (merging reasons/count/unreadFrom, emitting arrived, and
  restoring mention follow) and deletes still-hidden shadows so hidden posts
  are passed over permanently. `inbox_add` promotes a shadow before applying
  manual add; task news on the root is preserved through the same merge.
- Browser/MCP inbox, follow, add and events routes call `inbox_prepare`.
- Comment/code agreement: parked rows are version `1`, not `0`.

Added probes/evidence:

- `tests/intake/test_native.py` adds parked-restore post, task-news, manual
  add, and lost-arrival-on-existing-item tests (both DBs), alongside the
  Board inbox parity cases and ledger `docs/intake/board-inbox-ledger.md`.
- `tests/intake/rollback_probe.py` drives a main `92712d8` fixture on the
  same SQLite/PostgreSQL database after the new binary writes parked rows,
  proving the old binary posts, lists and marks without decode failure.
- `tests/intake/prepare_cost.py` measures inbox throughput with concurrent
  posting and request latency against a held write lock; results are recorded
  below.

Cost evidence (artifact built on merged `eb1074a`; before is the eager-write
candidate-2 artifact at `2468fd3`):

- SQLite concurrent posting (1 poster, 3 inbox readers, 4.1s each):
  before 20.21 reads/s, p50 135.2ms, p95 295.2ms, p99 342.8ms, max 347.6ms,
  12.42 posts/s; after 25.14 reads/s, p50 121.7ms, p95 171.5ms, p99 185.6ms,
  max 200.1ms, 13.05 posts/s; no errors either side. One inbox GET wrote
  `stream_heads` (write transaction) before and wrote 0 after (SQLite
  fixture's own configure() takes a common Immediate transaction before
  dispatch, so the lock-wait signal is the concurrent p95/max tail plus this
  write audit).
- PostgreSQL concurrent posting: before 17.00 reads/s, p50 174.2ms, p95
  232.1ms, p99 239.7ms, 8.38 posts/s; after 16.98 reads/s, p50 181.9ms, p95
  230.5ms, p99 235.0ms, 7.89 posts/s; no errors either side. Holding the
  workspace `stream_heads` row `FOR UPDATE` until the request completes (the
  lock eager `inbox_prepare` takes): before 3596.9ms then 503 lock timeout;
  after 101.4ms and 200. (Holding `auth_clock` blocks every cookie request in
  both binaries because browser authentication takes that global lock before
  the inbox route, so that is not an inbox_prepare measure.)
