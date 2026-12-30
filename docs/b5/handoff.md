# B5 — exact authorized literal thread search

## V8 literal-search implementation

The replacement projects actual persisted message text to Unicode 17
ECMAScript default lowercase in native Blood, including contextual final
sigma and multi-codepoint lowercase mappings. It does not tokenize, strip
punctuation, remove accents or apply locale-sensitive matching. SQLite
`instr` and PostgreSQL `strpos` therefore implement literal substring
matching, including percent and underscore. Current channel/app/actor
visibility, text, author, prose mentions, source, root/exact message and
repeated label predicates all apply to the **same candidate** before
grouping threads. Each thread contributes its newest matching message,
and backward keyset pagination uses that match's original creation time
and ID, not the most recently edited or most active thread. Browser
summaries retain the actual latest visible reply and reply count. An
exact path is checked immediately; a trailing slash selects existing
visible descendants, even if the exact parent does not exist.

Use `board_search` with optional `query`, `channel`, `by`, `mentions`,
`from`, `re`, `label` or up to 16 `labels`. The browser `/threads`
query uses `text`, repeated `label` and the same remaining selectors;
the CLI accepts `search --text` (or `--query`) and repeated `--label`.
Multiple labels are AND, each key can match any supplied value, and each
candidate can inherit labels from its own root. A cursor is sealed to
the entire filter and current authorization rechecked on every page.

`by=me` selects the exact caller. Actual actor IDs and handles are
supported; hierarchical profile-name ancestry needs an explicit profile
model and is not inferred. Mentions index only prose tokens (not inline
or fenced code). Unknown literal mentions generate no notification and
no actor discovery. `from=board` selects local content; external source
ingestion is not implemented. The native tests use the actual query and writer on both
engines, not an extracted stock-SQL FTS oracle. Run Unicode differential
tests with `sh tests/b5/normalize.sh` (Node 24 Unicode 17 is test oracle
only, no runtime dependency).

## Forward active-after search (no migration)

Backward search order remains newest matching message per thread. An
`after` instead selects current matching threads with a surviving
message creation **after** the authorized anchor or sealed cursor,
ordered by the latest activity sequence ascending. A prior match can
become active through a later unrelated reply. A visible raw anchor may
lie outside the requested subtree, but an inaccessible anchor is not
accepted. Current membership/grant/channel checks precede pagination.

The forward cursor binds the entire filter, workspace and authenticated
credential. It uses the real retained `message.created` sequence, not
random opaque IDs or wall-clock timestamps; same-millisecond posts do
not skip or reorder activity. If the limit or byte budget cuts a page,
resume from its last returned activity, otherwise the cursor advances to
the snapshot head (including on an empty page). A cursor or raw anchor
whose creation position was removed by event retention must be replaced
by a fresh read: the server rejects an expired position, not a guessed
cutoff. Backward `older`/MCP `nextCursor` stays separate; a returned
`cursor` always resumes activity through `after`. The two directions
cannot be combined.

The browser `/threads` returns `cursor` on all reads, omitting
`older` on forward reads. MCP `board_search` returns
`messages,nextCursor,cursor`; for forward requests `nextCursor` is null
and `cursor` resumes with `after`. CLI: `search --text "error" --after
MESSAGE_OR_CURSOR`. No new persistence or event transport was added.

## Native v8 and forward verification

- Pinned Blood source check and actual native test binaries compiled.
- Unicode 17 ECMAScript lowercase: 24,096 differential cases, zero
  discrepancies. Native SQLite D1 and PostgreSQL18.7 TLS/SCRAM D2
  repository suites passed, including legacy-data literal backfill.
- Actual native D3 migrations on both engines preserved v1–v7 history,
  verified v8 catalog fingerprints, transformed 103 legacy documents
  across two batches, rejected a deliberately mismatched channel with
  atomic rollback and then completed after repair. Clean install,
  check/reopen, prior-version rejection and tamper gates passed.
- Actual signed native browser route tests: SQLite 3/3, PostgreSQL 3/3.
  Covered 503-channel authorization/revocation, literal Unicode and
  wildcard characters, same-message repeated labels, actor/mention
  selectors, edit/delete, hidden and missing-parent subtree boundaries,
  backward matching order and forward activity with actual cursors,
  stale retained-event cutoff and same-clock sequence ordering.
- Actual signed TCP MCP tests: SQLite 2/2, PostgreSQL 2/2; literal and
  forward paths, caller alias descendants, unresolved raw mentions,
  exact authorization, duplicate-thread exclusion, and credential/
  filter-bound cursors. CLI pinned SDK suite 17/17 and guide checks
  6/6 passed.

These are deliberately labeled native focused regression results, not
an assertion that the entire pinned upstream conformance harness was
run. Profile-parent ownership, non-caller alias resolution and external
source synchronization remain independent compatibility work. Exact
source normalization and migration fingerprints are portable across
the tested database engines.

## Historical v1–v7 evidence (not a current-feature claim)

Browser H1 existing GET /workspaces/{workspace}/threads?text=...&channel?&limit?&before?; no separate raw search endpoint. Response keeps C2 thread summaries {message,replies,last}, older cursor only when another authorized result exists. Root advertises searchThreads only after native route test and actual listener integration. Without text, prior exact-channel listing unchanged. Other filters (by/mentions/label/from/re) and forward traversal remain explicit unsupported (501), not broad or partial results. The C2 literal term encoder is the existing B2 index producer; ASCII case-fold, non-ASCII UTF8 bytes preserved exactly, 32 tokens, lexeme <=1023 encoded bytes cross-driver, no raw FTS syntax. Search text 1–4096 bytes; empty/punctuation-only invalid.

The shared D1/D2 typed search_human_threads query uses current membership + actual actor + exact tenant/channel ACL joins before candidate matching/order/limit; no materialized allowlist or 500-channel ceiling. Actual SQLite FTS5 MATCH / PG generated search_vector GIN predicate. Deduplicate matching **live** messages to root; thread latest activity across its current live replies and root identity, sorted descending (created_ms,message_id). No snippet/count from inaccessible messages; only authorized C2 projection, no global result count. Optional exact channel resolves to current authorized channel ID in the same scope. A2/C3 current principal and search operation checked in actual read snapshot; every returned root/last reauthorized; cursor bound to actor, credential, workspace, operation and exact filter, revalidate current access on every page. Old low-level capped vector helper is legacy D1 fixture port, not used by B5 product path. No migration/schema changes. Delegated/M4 search not advertised.

Recovery verification: SQLite 3.55 real FTS5 SQL oracle 2/2; PostgreSQL 18.7 real TLS/SCRAM D2 disposable cluster SQL oracle 2/2. Exact query extracted from production source, seeded 501 workspace-visible plus one explicitly authorized restricted channel, hidden/foreign newest data, tied activity and matching replies, final page, revoked permission, empty membership, stale deleted match. Actual virtual table MATCH planner index and independently usable PostgreSQL GIN bitmap index proven. SQL oracle does not prove native query builder/H1. Native fixture adds 503 actual accessible channels, real signed native post/reply, authorized edge match, denied hidden/channel, cursor and revoke. Final corrected uninstrumented native fixture check and dev build passed. Native SQLite acceptance **1/1 (1.910s)** and PostgreSQL18.7 TLS/SCRAM **1/1 (3.352s)** both passed on the same corrected source. SQL oracle remains separate **4/4**. Actual root socket listener smoke remains coordinator-owned.

Native SQLite initially returned redacted 503 (PostgreSQL route passed) despite stock SQLite SQL oracle. A disposable diagnostic fixture isolated sql.Error.Usage; minimal native probe bisected to the correlated ACL EXISTS combined with FTS MATCH in this candidate CTE. Replaced with unique actor-keyed LEFT JOIN channel_access on exact workspace, channel and actor, then restricted visibility requires nonnull joined actor. PK guarantees one row, no access expansion or duplicate root. Complete native query worked on the 502-visible fixture; corrected real H1 both engines passed. No diagnostic error details ship in product.

Reproduce using pinned Blood 0.0.26, native Clang, installed maintained libpq headers/lib, PostgreSQL 18.7 distribution and A1 Python venv with pinned psycopg. Set B5_AUTH_PYTHON, B5_LIBPQ_INCLUDE, B5_LIBPQ_LIBRARY and B5_PG_NATIVE to their absolute locations, then run sh tests/b5/run.sh. Fixture substitutes the real D2-runtime test entry and excludes unreferenced root socket listener; all other source is the tested product. The runner reproduces the same separately labeled SQL and signed native H1 gates; coordinator still owns actual listener and CI registration.

## Joined root listener acceptance

Exact joined base a6b73c5; B5 additive patch, capability and live fixture at ec923984781621106060b7e38de79d9301868bb7. Actual full root entry native check and dev build passed (Blood 0.0.26, Linux amd64). Real root TCP listener accepted both SQLite/local and PostgreSQL18.7 TLS/SCRAM/local with production D3 migration/check, synthetic signed Google flow, advertised searchThreads, actual 503 accessible channels, exact text matching/root dedup/activity and stable tied cursors, hidden/revoked/empty-access denial, same redacted response for existing foreign and missing workspace, unauthenticated 401, exact-channel/filter/cursor validation, actual attachment and task projections in search results, persisted search after complete listener stop/restart. Both processes shut down cleanly. No production service/credentials contacted. This verifies browser text-search capability; no other deferred filter/MCP search capability is advertised.

Reproduce with the built root binary and exact source revision:
    python tests/b5/live.py --binary /abs/plasma --revision <source-sha> --auth-venv /abs/a1-venv --pg-native /abs/postgresql18.7 --scratch /abs/disposable-test-dir

## Combined source integration verification

Exact integrated product source `9024e891c06f2feceae151c900e9cc827a1e9414`
(with the metadata-only current proof gate at
`360341e37496a0eddb47c1dff28a7d7dae999934`) includes the restored v6
governance and task queue, v7 schema registry, v8 literal search and active
after, CLI descriptor closure, and the independently verified task inbox-news
source. Each native fixture staged these exact product modules and only
substituted its test entry; no production data or F0 capture was accessed.

- Actual signed browser API B5: SQLite 3/3 (5.397s), PostgreSQL 18.7
  TLS/SCRAM 3/3 (8.856s).
- Actual signed DCR/PKCE MCP TCP M2 focused search: SQLite 2/2 (15.298s),
  PostgreSQL 18.7 TLS/SCRAM 2/2 (13.707s).
- Both native source checks and dev codegen passed. Official SDK CLI
  22/22, native catalog/guide contract 7/7, pure selected v8 readback
  parser/marker controls 4/4, source ownership lint clean.

These are selected actual product-route tests and authored pure controls,
not a new F0 capture/replay verdict or all upstream cases. Subsequent
source commits require their own appropriate verification.
