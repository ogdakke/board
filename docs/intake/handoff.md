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

# Intake candidate 2 — Board inbox test parity (non-profile, non-migration)

Branch `swarm/candidate-intake-2` starts from `swarm/candidate-intake-1`
`dcc463f4d55ff10d0e32982b70f539d06483569c` (which already contains
`origin/main` `89186c1d6655a4d02e5b4f042072429e8cd93f0d`), without new
migrations or workflow/CI edits.

Changes on top of candidate 1:

- Board inbox pages now look at up to 500 raw items in `inbox_browser`, then
  filter root labels on that window, and advance `older` to the last looked
  row. A narrowed page can be short or empty and still return `older`; an
  unfiltered limit-500 page returns 500 with `older` when more exist.
  Pinned `packages/board/test/inbox.test.ts:1169`, `src/server/inbox.ts`.
- Hidden arrivals are parked without a migration as inbox rows whose
  `reasons_json` carries a `P:` prefix. They stay invisible to every inbox
  read/unread/follow/event query. On the reader's next inbox request (browser
  and MCP inbox/follow routes), `inbox_prepare` promotes a parked row when its
  channel is readable again (stripping the prefix, bumping version, emitting
  `inbox.changed` arrived and restoring a mention follow), or deletes it when
  the reader is still denied, so old hidden posts are passed over for good.
  Existing delivered rows keep normal version/reasons and stay hidden/restored
  by current channel visibility without a rewrite. Pinned delivery cases
  `inbox.test.ts:178,204,413,538` (restricted-channel equivalent of the
  workflow-grant cases).
- Snooze no longer rejects times more than two years ahead; past times remain
  400 (`inbox.test.ts:1280`).
- `POST /messages` accepts and persists `noSync` and the message wire reports
  `m.no_sync` instead of hardcoded true (`inbox.test.ts:486` person note
  delivery; profile half waits on Keyring). This is a small overlap with
  Relay's wire work; keep whichever lands first.
- Task wire fields include `assignedBy` and `needsBy` Author shapes
  (`inbox.test.ts:622,762`; adapted member-recipient task test).
- `tests/intake/test_native.py` adds Board inbox parity cases covering item
  fields/reasons, follow provenance and path rename, unread/read/snooze,
  coalesced events, add/remove, label filters, page 500 lookahead, and task
  assigned/ready/snooze/left-thread cases, run on SQLite and PostgreSQL 18.7.
  Per-test statuses and upstream line citations are in
  `docs/intake/board-inbox-ledger.md`.

Verification evidence for candidate 2 (working tree on `dcc463f`, before
merging newer `origin/main`):

- Locked heavy build (`swarm-heavy-3.lock`): `blood pkg fetch`,
  `blood --frozen check --all-errors`, `python3 tests/coordinator/lint_gate.py`
  (`1` explicitly tracked unfinished integration port, no other
  warnings/errors), and `sh tests/intake/run.sh` build passed.
- Artifact `/home/dw/plasma-build/out/intake-cand2/intake`, sha256
  `aa224a1acf6e47370733abb897368ab10a598d8d366f5804a2125aba7e4a2f44`.
- SQLite Intake `tests/intake/test_native.py`: 12/12 passed (48.1s).
- SQLite H1 `tests/h1/test_native.py`: 7/7 passed (18.1s). Its raw
  `inbox` row-count assertion now counts active rows (`reasons_json NOT LIKE
  'P:%'`) so parked hidden arrivals, which stay invisible through every read
  route and are promoted/deleted by `inbox_prepare`, are not counted as
  visible items.
- PostgreSQL 18.7 TLS/SCRAM Intake `tests/intake/pg_native.py`: all 12 of 12
  passed (91.8s).
- The profile/unseen-profile cases and delivery rules remain deferred until
  Keyring's transactional profile-row install/avatar lands on main; held-wait,
  workflow/deployment grant, and Board internal store/log hook cases remain
  documented as not applicable in `docs/intake/board-inbox-ledger.md`.

Merged-main verification: merged `origin/main` `0914e21` (including the
security grant-permission fix and Catalog changes) normally with no
conflicts at `2468fd3`; the merged tree passed the same locked build
(`blood --frozen check --all-errors`, lint gate `1` tracked unfinished port,
build) and all tests on artifact
`/home/dw/plasma-build/out/intake-cand2-merged/intake` sha256
`03d8f95f0f211e64c7abe2a68e86d641dfb369492378a08c73a62dc2517ee9da`:
SQLite Intake 12/12 (44.2s), SQLite H1 7/7 (18.5s), PostgreSQL 18.7 Intake
12/12 (86.9s).

Final push head also merges `origin/main` `92712d8` (Gauge CI fixture-reuse
and lane-splitting changes) normally with no conflicts; those commits change
CI/docs and `tests/intake/run.sh` only, not Intake product code or test cases,
so the artifact and test evidence above still apply.
