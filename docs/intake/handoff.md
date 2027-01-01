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
(Keyring caller profiles on main), merges `origin/main` `cd13fe9` and the
content-approved batch-2 `a33dbe3a153b3f194d5df2ea277bfd4f7a1da4d5`, and will
pick up batch-2's final test/CI commits before its final local preflight.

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

- `src/messages/inbox.blood`: `inbox_window` is the one page-selection path
  shared by browser and MCP pages (limit 1..500, 500-raw-item look window,
  unread/read/snoozed and ANDed root labels, `older`/next position, unread
  count). Root labels load in one bounded `root_labels` query.
- `notifications`/`page_target` load all page root/reply messages in one
  `messages_by_ids` query, channels in one `channels_by_ids` query and
  restricted channel ACLs in one `accessible_channels` query, then still make
  every row's independent `inbox.follow_read` and `inbox.read_self` policy
  decision. The batch `page_target` matches the single-row
  `agents.channel_target`/`workspaces.channel_target` rules; tests compare it
  against the single `notification()` path for restricted channels with and
  without human/service ACL rows, mixed open+restricted pages, inactive or
  missing delegated humans, and narrowed browser callers.
- `src/mcp/tools/tools.blood::board_inbox_list` advertises and accepts optional
  `unread`, `read`, `snoozed`, `labels`, `limit` (default 50, max 500) and
  `before`, while retaining `state`, `label`, `limit` and `cursor` for existing
  clients. It returns `items`, sealed `nextCursor` (the older page token),
  sealed `cursor` (inbox position), `older` (same older page token) and
  `unread`. The description tells callers to pass `older`/`nextCursor` as
  `before` (or `cursor`) and that returned `cursor` is a position snapshot no
  tool accepts yet. The old legacy filter-bound cursor acceptance was removed;
  an old token is refused as invalid args. New tokens bind the full filter.
  Installed CLI tolerance of additive schema/result fields is Queue's separate
  work, not claimed here.
- `src/cli/*` (legacy Plasma client): `plasma inbox` lists with Board's list
  options and prints one JSON page `{items,cursor,older,unread}`; `inbox list`
  remains a compatibility alias using the sealed `nextCursor`/`cursor` fields;
  repeated `--label` is ANDed; `--limit` accepts 1..500 with server default 50;
  `--before` pages backward through `older`; `inbox mark --unread` is accepted.
  Items remain Plasma notification objects; this CLI is JSON-only (no
  human-row renderer). `inbox follows`, `--wait`/`--after` are not in this
  slice.
- Page-cost measurements through the exact fixture binary (fixture QueryBudget
  wrapping dispatch; limit 50 vs limit 500, page with 500 distinct roots and
  500 distinct replies, live handler elapsed):
  SQLite **44 / 44 SQL statements**, median handler **71.7 ms / 163.5 ms**;
  PostgreSQL **44 / 44 SQL statements**, median handler **56.2 ms / 100.8 ms**.
  `tests/intake/test_native.py::test_board_inbox_mcp_page_cost_constant`
  asserts equal statement counts and 500 distinct root/reply IDs on both
  databases.

Evidence (local, before final batch-2 SHA; final priority-5 preflight runs on
the final merged commit after Sol sends that SHA):

- Local fixture build with `tests/intake/run.sh` compiles check cleanly;
  `blood --frozen check --all-errors` and `lint_gate.py` pass on the source
  after the content-approved merge (checked before the latest test-only edits;
  final lint evidence will be refreshed with the final preflight).
- SQLite `tests/intake/test_native.py`: **12/12 passed**; PostgreSQL 18.7 TLS/
  SCRAM `tests/intake/pg_native.py`: **12/12 passed**. Includes batch-2 page
  window/snooze tests, the constant-statement/distinct-1000-ID cost test, and
  the new batch-vs-single restricted ACL, inactive/missing human and narrowed
  caller cases.
- Existing MCP clients: `board_inbox_list` keeps `state`, `label`, `cursor`,
  `nextCursor` and the sealed cursor format; new rows add only optional fields
  and extra output fields. Browser and MCP share `inbox_window`; browser still
  uses its existing `view` projection for first/last message shapes.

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
# Intake candidate 2b — parked hidden delivery

Branch `swarm/candidate-intake-2b` is stacked on `swarm/candidate-intake-2a`
and now also contains intake-3's shared inbox page/CLI/MCP alignment. It
merges main and the final batch-2 commits normally, including
`4f2337eb60c762fbf161fac0217bae2158e07dc4` and the batch-2 Atlas fixture
typing fix `308918b2694074f592b76d7fd15a4f538b64ffbc`, plus intake-3
`11eed1a97a943849e2b052f59b4ca26f951f102a`; no force push.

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

Pending-recipient review fixes:

- `pending_recipient` resolves a profile once through its persisted
  `workspace_profiles` principal/path pair and then applies the same
  `pending_principal_rule` to direct actors and profile principals alike.
  Active human principals require an active user and active membership;
  the prior `315f27c` path rejected human principals and left human-owned
  profiles unparked. Active app/service principals use `pending_app_bound`.
- `pending_app_bound` now makes two non-correlated join checks (bsqlite
  rejects the nested correlated owner lookups): a service delegation bound
  by an active `service_identities` row, and an owner delegation bound by an
  active membership, active user and active human owner actor. If OAuth
  client rows exist for the actor, at least one client must be active.
  Inactive actors/users/memberships/owner humans/service identities and
  disabled clients are excluded.
- Revoked or expired delegations still count as the workspace binding of an
  active app when its actor, owner/membership/user and (if any) OAuth client
  are active. Hidden arrivals therefore park while **all** delegations are
  revoked or expired and promote when a live grant returns. The follower
  candidate set now includes all workspace delegation rows (not only
  `revoked_ms IS NULL`), so a revoked/expired app actor's followed-thread
  replies also park; current readability still controls delivery and
  pending eligibility still controls parking.
- Board justification/citation (pinned `packages/board` commit
  `4909290067f3c647939959e795be4f6fce93d401`):
  `packages/board/test/inbox.test.ts:204-225` keeps a followed thread's
  hidden reply and mention while its reader is out and finds both after
  access is restored; `packages/board/test/inbox.test.ts:265-291` revokes
  the reader's only grant while hidden arrivals are written, shows they are
  passed over only if the reader looks while denied, and otherwise are
  found again when a later grant lets them in. The adapted 2B tests below
  cover the parking/restore half without a held long-poll wait.
- Visibility is rechecked on read: `test_intake2b_hidden_visibility_rechecked_on_read`
  hides an agent owned by an ungranted member on a restricted channel,
  verifies hidden reply+mention shadows exist, then reads while denied and
  confirms no items/unread/events and shadows are gone; after adding the
  owner's channel ACL, old arrivals stay passed over and only a new reply
  arrives.

Added probes/evidence:

- `tests/intake/test_native.py` adds parked-restore post, task-news, manual
  add, and lost-arrival-on-existing-item tests (both DBs), alongside the
  Board inbox parity cases and ledger `docs/intake/board-inbox-ledger.md`.
  New 2B review tests cover:
  `test_intake2b_human_profile_parked_and_not_inactive` (human profile
  parks; inactive user/membership/human actor do not),
  `test_intake2b_app_actor_and_profile_parked_on_revoked_or_expired_delegation`
  (app actor and app profile park followed replies and mentions with all
  delegations revoked or expired; both restore after the grant is live),
  `test_intake2b_app_actor_and_profile_not_parked_when_inactive` (inactive
  actor, disabled OAuth client, inactive owner human actor and inactive
  service identity do not park the actor or its profile), and
  `test_intake2b_hidden_visibility_rechecked_on_read` (denied read passes
  shadows over with no event leak; restored ACL delivers only new posts).
- `tests/intake/rollback_probe.py` drives a main `92712d8` fixture on the
  same SQLite/PostgreSQL database after the new binary writes parked rows,
  proving the old binary posts, lists and marks without decode failure.
- `tests/intake/prepare_cost.py` measures inbox throughput with concurrent
  posting and request latency against a held write lock; results are
  recorded below.

Verification evidence for candidate 2b on the current review-fix commit
(fixture rebuilt from the merged branch with `tests/intake/run.sh`):

- Fixture artifact sha256
  `812983dec2b827dbfa08f290c7feea6bee9ff4784a30c55f7ff7c86c63bc4930`;
  `blood --frozen check --all-errors` passed during the fixture build.
- SQLite `tests/intake/test_native.py`: **26/26 passed** (101.6s), including
  all four new 2B review tests above plus the batch-vs-single restricted ACL,
  inactive/missing human, narrowed caller and 500-limit/1000-distinct-ID
  parity tests.
- PostgreSQL 18.7 TLS/SCRAM `tests/intake/pg_native.py`: **26/26 passed**
  (201.4s), the same full suite on the disposable native PostgreSQL cluster.
- Prior rollback probe (pending shadow-row schema/encoding is unchanged by
  these review fixes; run on the earlier `eb1074a` artifact sha
  `8e5c42b4200f390743615e199f7062248ab2526010fff2f9c9448e4163b33302`):
  the new binary wrote parked shadow rows; main `92712d8` fixture (sha256
  `06b3e4543d02cb21dc193cdece7c06df66c38916b4137c157e598bbcd00037ad`)
  then posted, listed and marked on the same database, and the new binary
  read again: SQLite OK (2.8s) and PostgreSQL 18.7 OK (4.9s).
- PostgreSQL workspace-lock probe (same `stream_heads FOR UPDATE` held till
  request completion): old eager prepare waited 3596.9ms and hit 503 lock
  timeout; read-first prepare returned 101.4ms with 200.
- Final priority-5 local preflight and lint gate run on the final committed
  branch before push; no hosted dispatch is made by Intake.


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

- `tests/intake/prepare_cost.py` now holds only `stream_heads` for its
  PostgreSQL lock probe; holding `auth_clock` was removed because browser
  authentication takes that global lock before every cookie request in both
  binaries. Local final preflight on the final commit is required before the
  one hosted dispatch.
