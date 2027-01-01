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
