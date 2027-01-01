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

Branch `swarm/candidate-intake-2a` is based on `origin/main` and merges Relay's
main `eb1074a` normally before push (including message-post 201 status
assertions). It keeps only the Board inbox parts that do not park rows:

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


Verification evidence for candidate 2a (merged main `eb1074a`, working tree
with the test status adaptation below):

- Locked heavy build through `/home/dw/plasma-build/heavy --lane intake --mem
  4g`: `blood pkg fetch`, `blood --frozen check --all-errors`,
  `python3 tests/coordinator/lint_gate.py` (`1` tracked unfinished integration
  port, no other warnings/errors), and `tests/intake/run.sh` build passed.
- Artifact `/home/dw/plasma-build/out/intake-cand2a/intake`, sha256
  `21d97e1e98a05448d8bb2bb0a54b34f19df11766339ef1ff7b25dc948d853373`.
- SQLite `tests/intake/test_native.py`: 8/8 passed (24.9s), including
  `test_board_inbox_page_window_and_lookahead` and
  `test_board_inbox_snooze_beyond_two_years` plus Relay's updated channel/post
  status test.
- SQLite H1: 7/7 passed (18.2s).
- PostgreSQL 18.7 TLS/SCRAM `tests/intake/pg_native.py`: 8/8 passed (43.4s).
- No `src/api/plasma/plasma.blood` or `src/mcp/tools/tools.blood` change and no
  route pin update are part of 2a.
