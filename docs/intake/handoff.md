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

# Intake candidate 3 — MCP/CLI inbox alignment

Branch `swarm/candidate-intake-3` starts from `4a9ed59fcbbe74e0383d47162d8b09f57628c328`
(Keyring caller profiles on main) and merges batch-1 (including Intake 2a's
browser page window/root-label query) before its final local preflight.

Pinned Board behavior (`packages/board` at
`4909290067f3c647939959e795be4f6fce93d401`):

- `api/routes.ts:810-835`: inbox limit defaults 50 and accepts 1..500; repeated
  root labels are ANDed; unread/read contradict; `before` pages back.
- `server/inbox.ts:683-719`: one page looks at at most 500 raw items before
  applying thread-root labels; a narrowed page may be short or empty while
  `older` is non-null, and `older` is null only on the last page; `unread`
  counts the inbox's unread awake items regardless of filters/page.
- `cli/commands.ts:220-233`: `vb inbox` runs without a subcommand with
  `--unread/--read/--snoozed/--label/--before/--limit` (and waits separately);
  `cli/main.ts:2548-2568` passes those filters to the page API, prints JSON
  `{items,cursor,older,unread}` and uses `older` as the previous `--before`;
  tests `test/cli-inbox.test.ts:72,143,187,195,259` cover the page JSON shape,
  narrowed empty first pages with `older`, the 500 limit and paging.

Changes:

- `src/messages/inbox.blood::inbox_delegated` accepts limit 1..500, applies the
  same 500-raw-item look window for unread/read/snoozed and ANDed root labels
  as the browser page, loads labels for the at-most-500 looked roots in one
  `root_labels` query, returns `InboxPage` with next `older` position, `unread`
  count and inbox position. The browser path in batch-1 (2a) uses the same
  shared `root_labels`/`root_matches_labels` helpers.
- `src/mcp/tools/tools.blood::board_inbox_list` advertises and accepts optional
  `unread`, `read`, `snoozed`, `labels`, `limit` (default 50, max 500) and
  `before`, while retaining `state`, `label`, `limit` and `cursor` for existing
  clients. It returns `items`, sealed `nextCursor` (the older page token),
  sealed `cursor` (inbox position), `older` (same older page token) and
  `unread`. Cursors sealed by the previous binary under the legacy
  state/label filter binding remain accepted when no new filter field is
  present; new tokens are bound to the full filter. Installed CLI tolerance of
  additive schema/result fields is Queue's separate work, not claimed here.
- `src/cli/*` (legacy Plasma client): `plasma inbox` lists with Board's list
  options and prints one JSON page `{items,cursor,older,unread}`; `inbox list`
  remains a compatibility alias using the sealed `nextCursor`/`cursor` fields;
  repeated `--label` is ANDed; `--limit` accepts 1..500 with server default 50;
  `--before` pages backward through `older`. Items remain Plasma notification
  objects; this CLI is JSON-only (no human-row renderer). `inbox follows`,
  `--wait`/`--after` are not part of this slice.

Evidence (local preflight through heavy: build/fixture 4096m, priority 5;
SQLite suite 2048m, PostgreSQL suite 1536m; exact code commit `b71bc7c` before
the final `origin/main` merge `cd13fe9`):

- `blood --frozen check --all-errors` and `tests/coordinator/lint_gate.py`
  (`1` tracked unfinished integration port, no other warnings/errors) passed.
  Native unit tests `76/76` passed. Root artifact sha256
  `52bbdb9c49bf0c091ba4d9d11e43accc126b3dfd82f5e80794d99079d940ecdd`;
  fixture queue/ intake built from the same tree (`65701cf8…`,
  `babf44cf…`).
- `ci_plan.py --baseline 4a9ed59` selected `cli-u4, core-domain,
  migration-db, protocol-mcp` with fixtures `queue,intake` (no unmapped
  fallback).
- SQLite selected suites: `cli-u4` PASS 113 checks (including the new
  paging/filter/window assertions); `core-domain` providers local PASS,
  queue 9/9, intake 6/6 and H1 7/7; `migration-db` migrate CLI PASS;
  `protocol-mcp` MCP OAuth 163 checks, c2 11/11, c8 10/10.
- PostgreSQL 18.7 TLS/SCRAM selected suites: `cli-u4` PASS 115 checks;
  `core-domain` providers PG PASS, queue 9/9, intake 6/6; `migration-db`
  deduped to identical core-domain command; `protocol-mcp` MCP OAuth 165
  checks (c2/c8 are SQLite-only).
- Both local suite scripts passed and exited 0. The final branch also merges
  `origin/main` `cd13fe9` (timestamp formatter, CI dispatcher, H1 PG test)
  cleanly; its local preflight is repeated on the merged commit before push.
- Existing MCP clients: `board_inbox_list` keeps `state`, `label`, `cursor`,
  `nextCursor` and the sealed cursor format; legacy filter-bound cursors are
  accepted when no new filter field is sent. New rows add only optional fields
  and extra output fields; installed CLI tolerance of additive schema/result
  fields is Queue's separate change.

# Intake candidate 2a — non-parking inbox slice

Branch `swarm/candidate-intake-2a` is based on `origin/main` and merges Relay's
main `eb1074a` normally before push (including message-post 201 status
assertions). It keeps only the Board inbox parts that do not park rows:

- **Page window and lookahead**: `inbox_browser` reuses
  `inbox_rows_filtered` with an empty label list (limit 501 is allowed for
  this raw lookahead), reads up to 500 raw items before applying thread-root
  label filters, advances `older` to the last looked row even when the
  filtered page is short or empty, and returns a 500-item unfiltered page
  with `older` while more remain. Root labels for the at-most-500 page roots
  are loaded together in one bounded `root_labels` query (not one query per
  row); the per-root label cap is 64, so the query is exact and no label can
  be missed. Pinned Board `4909290067f3c647939959e795be4f6fce93d401`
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


## Deferred to the next Intake slice: MCP/CLI inbox list alignment

The browser HTTP `inbox_browser` path above now follows Board's `items()`
window/`older` rule, but `inbox_delegated` / MCP `board_inbox_list` is not
aligned and is explicitly the next slice, not claimed done here:

- Pinned Board HTTP and CLI: `GET /me/inbox` accepts `limit` default 50, max
  500 (`packages/board/src/api/routes.ts:810-830`), returns
  `{ items, cursor, older, unread }` with `older` null only on the last page
  (`routes.ts:1455-1459`; docs `04-reference/03-http.md:615-660`); repeated
  root labels are ANDed and a narrowed page can be short/empty while `older`
  remains non-null. Board CLI `vb inbox` exposes `--limit N` default 50
  (`src/cli/commands.ts:220-230`, `docs/04-reference/01-cli.md:368,1037`),
  passes it straight to `board.inbox.items(...)`, and prints `page.older` as
  the next `--before` (`src/cli/main.ts:2548-2566`; tests
  `packages/board/test/cli-inbox.test.ts:72,143,187,195,259`).
- Pinned Board's own checkout has no MCP server implementation; its docs point
  to hosted Vercel MCP board tools (`docs/03-guides/01-coding-agents.md:109-140`),
  so the hosted MCP schema cannot be pinned from this checkout. No MCP parity
  is claimed.
- Plasma currently: MCP `board_inbox_list` schema uses `.Page` limit max 50
  (`src/mcp/tools/tools.blood:47,121,244-246,538-543`);
  `inbox_delegated` (`src/messages/inbox.blood`) still filters labels in SQL,
  caps limit at 50, and returns only sealed `nextCursor` rather than Board's
  `older`. Aligning the MCP/CLI path to the same 500-item look window,
  root-label filtering and `older`/limit contract is the next slice.

The bulk root-label query reads all labels for at most 500 page roots in one
statement (`RootLabel` / `root_labels` in `src/db/sqlite/interactions.blood`).
A root can carry at most 64 labels (`MAX_LABELS` in
`src/messages/labels.blood:13`, enforced at `:59,94,129`), and `root_labels`
does not truncate per root, so a root with more labels than an arbitrary
per-row read limit cannot be misjudged.

Verification evidence for candidate 2a (intake artifact/tests built after
merging main `852bce7` and the review fixes; the final branch also merges
main `1461e05` normally before the local preflight and push):

- Snooze-limit test proof: `test_board_inbox_snooze_beyond_two_years` now
  uses 1100 days (beyond the old 730-day cap). Against the exact main
  `852bce7` intake fixture (artifact `ada9b7f3b91b4ab701c3025f63f25e8282caf048271941e89308f12893d1d532`,
  downloaded from hosted run 53170634905), it fails at the snooze call with
  `400 invalid_request`; it passes on this branch.
- Locked heavy build through `/home/dw/plasma-build/heavy --lane intake --mem
  4g`: `blood pkg fetch`, `blood --frozen check --all-errors`,
  `python3 tests/coordinator/lint_gate.py` (`1` tracked unfinished integration
  port, no other warnings/errors), and `tests/intake/run.sh` build passed.
- Artifact `/home/dw/plasma-build/out/intake-cand2a/intake`, sha256
  `a2579e17c5694d903950dc1f61bb88691dacd7e8d0c35dd47244bce5163e1789`.
- SQLite `tests/intake/test_native.py`: 8/8 passed (24.0s), including
  `test_board_inbox_page_window_and_lookahead` and the 1100-day snooze test
  plus Relay's updated channel/post status test.
- SQLite H1: 7/7 passed (18.0s).
- PostgreSQL 18.7 TLS/SCRAM `tests/intake/pg_native.py`: 8/8 passed (43.1s).
- Bulk root-label page cost (501 labelled rows, filter matches none so the
  500-row look returns `{items: [], older: non-null}` without item-view
  rendering; 5 runs each, median/max ms): SQLite before (per-row label query,
  artifact `21d97e1e98a05448d8bb2bb0a54b34f19df11766339ef1ff7b25dc948d853373`)
  137.1/147.9 -> after (bulk query, artifact `a2579e17c5694d903950dc1f61bb88691dacd7e8d0c35dd47244bce5163e1789`)
  97.8/102.4; PostgreSQL 18.7 before 282.1/293.5 -> after 200.4/213.4.
  `tests/intake/inbox_label_cost.py` is the measurement script.
- No `src/api/plasma/plasma.blood` or `src/mcp/tools/tools.blood` change and no
  route pin update are part of 2a.
