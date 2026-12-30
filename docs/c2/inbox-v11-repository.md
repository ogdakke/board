# V11 private inbox/follow repository candidate

This is a storage and native repository prerequisite, **not an activated
migration or worker**. The production version manifest remains V10. The
existing public inbox/follow handlers and passive producers do not use these
ports. Do not install V11 until all old aggregate writers have been replaced
or fenced, current credential/profile permits are carried through the service,
and the remaining production source capture boundary has been verified.
The pure model and upstream conformance vectors are tracked independently.

## One inbox authority, exact reader positions

- `inbox_source_positions` maps the actual, committed board source position
  to its opaque message/root/channel/actor identity and source time. This
  relation does not reference retained event rows, so event retention cannot
  destroy the meaning of an already stored unread position. It distinguishes
  message arrival, assignment and dependency-ready sources. Task badges
  and posted follows have composite FKs to the exact root and source kind.
  No chronology is inferred from a message ID, wall-clock tie, or arbitrary
  thread reply.
- `inbox_reader_heads` allocate increasing per-workspace, exact selected
  actor reader-session positions in the same writer transaction as the item,
  receipt, unread edges, projection and change marker. Board source position,
  mutable projection version, reader version, arrival order and wall time
  are separate values. No reader event payload or message text is duplicated.
- `inbox_ledger_items` extends the existing inbox row by one exact key. It
  retains source read threshold, task-source position, passive news/wake
  marker, reader version/arrival order, and unresolved historic state. The
  old inbox row is a materialized compatibility projection of exact edges
  plus explicitly unresolved data. Reading a mismatched projection fails
  closed. No simultaneous legacy aggregate and canonical writer is allowed.
- `inbox_unread_edges` contain only scoped actual message source identities,
  rooted in the item's actual thread. The adapter prunes to the newest 1,000
  exact edges. Passive arrivals deduplicate by exact recipient and source in
  `inbox_arrival_receipts`, including after a read or a removal; task news is
  independent of message count. Arrival reasons are canonical, message and
  task reasons are type-specific. The actor's own message/assignment and own
  direct task readiness change cannot notify itself; finishing a different
  prerequisite may still produce legitimate readiness news for that actor.
- Exact partial read deletes only recorded edges through a proven message
  source position. Explicit mark-unread replaces with checked actual source
  positions, not passive reconstruction. Read-all intentionally clears
  both exact and unresolved data. Manual add preserves prior unread state;
  manual unsnooze is a versioned change without arrival reordering.
- `inbox_reader_changes` stores minimal exact item markers. The private
  coalescer scans a contiguous 200-position window in the exact reader's
  log. It returns each changed currently visible item once, including final
  removals, with current item state and passive arrival/wake position where
  the page contains it. Scope/reader/transaction are bound in the private
  handle. Current can/ACL are checked before any item ID or removal projects.
  All item lists use committed arrival order before LIMIT; migrated order-zero
  items preserve old time/ID ordering only as an explicit historical fallback.

## Exact path follows and durable due-wake candidates

`inbox_path_follows` stores the literal canonical path or slash subtree,
including future authorized paths. Rename moves the messages' current channel
path but cannot move the subscription. Stem and descendants match, not a
lookalike sibling prefix; wildcard syntax is refused. Future nonexistent
paths are checked against the selected participant's current matched board
can and live consent, never fabricated channel IDs. Existing restricted
targets use the ordinary current ACL and board/consent channel filter.

`inbox_thread_follows` stores validated root, exact reader, asked/mentioned/
posted provenance, posted source position, follow order, and explicit left
tombstone. Left suppresses channel coverage until an actual post, mention or
explicit follow restores thread following. A producer-only candidate scan
starts from actual path/thread follows, never the whole actor directory.
The caller still revalidates the exact selected actor/profile, credential
scopes, current can, restricted ACL and candidate reasons before any news.
A path subscription itself is **not** a grant.

The private due-wake query selects only an exact current reader's due stored
deadlines before LIMIT. Settlement compares exact deadline, reader version
and existing projection version in the same current-policy writer. Replacing
a snooze with the same timestamp does not let an older wake clear it; duplicate
settlement does nothing. Manual unsnooze neither marks passive news nor
reorders. There is no timer, retry scheduler, transport, wake worker, or
background activation in this candidate.

## V10 → V11 data transition

The SQL uses only retained exact `message.created` rows with matching
workspace/message/channel/actor/root to establish historical message
positions. It snapshots the pre-upgrade board head as a replay floor. It
copies all old aggregate counts/first unread/task badge into explicit legacy
metadata and preserves the original projection byte-for-byte. A singleton
becomes an exact edge **only** when its exact recorded first message can be
mapped to a retained source in that same item/thread. Multi-message aggregate
and any pruned/unproven first edge remain unresolved. No quiet reply is
guessed. Exact partial read of unresolved unread/task state fails closed;
an explicit reader read-all clears it, or an explicit mark-unread replaces
the message portion with checked canonical positions. Historical task badge
without a position remains until the reader resolves it. A known singleton
whose source was pruned is still an unresolved *opaque* first message, not
fabricated history.

All positive legacy known channel/subtree follows migrate to their current
path with a slash for subtree. Legacy known thread follows migrate with
`historical` provenance (not invented asked/posted provenance), exact left
tombstone, old wall time and order zero. Unresolvable old rows remain in the
original relation, not activated as broad follows. The old follow relation is
not modified or deleted by this prerequisite. After verified service cutover
and explicit legacy reconciliation, retire the old relation rather than
writing two parallel follow models.

## Activation and resource boundary

A private source capture port is provided for a future reviewed same-writer
producer: it verifies the exact current event source and root/channel, refuses
the migration replay floor and any already captured source, and returns a
scope-bound capture. **Its active production source/event capture path is
not exercised by this assignment.** Synthetic native repository controls
construct a fixture-only permit from pre-authored exact source metadata;
they neither call active capture nor append/scan/restart the event runtime.
No F0 harness, deployed schema, production data, or actual scheduler was
used. The explicit candidate `sqlite_manifest_v11()` and `pg_manifest_v11()`
extend the exact verified V10 plans and are selected only by the D3 fixture's
`v11` / `v11-check` modes. Production `sqlite_manifest()` and
`pg_manifest()` still return V10. A future cutover must freeze those V10 plan
constructors (name them `*_manifest_v10()`) before redirecting the production
plan to a candidate extension; never create a recursive plan dependency.
The PG candidate catalog has 2,049 exact rows, exceeding the former 2,048
row ceiling by one. The bounded catalog row check now matches the maintained
native PG driver's existing 4,096-row bound. The exact ordered catalog SHA256,
field limits and 2 MiB hash-input cap have not been relaxed.

No public cursor or grant route is introduced. Transport must sign/
encrypt internal own-reader scanning cursors, bind exact selected actor and
current authorization epochs, and never expose hidden internal path keys.

The bounded read/unread projection is distinct from the minimal append-only
reader marker/source receipt history. A future retention design must retain
dedup fences/read position meaning and explicitly reject expired cursors;
do not silently delete these durable facts to enforce an arbitrary cap.
There is no new fixed MCP tool-count ceiling.

## Verified exact candidate evidence

Final V10 baseline: `9812c36f4892b8386dd26b3868c2fdd37cdbd941`
(the independently verified amended scoped-profile catalog). The V1–10
migration scripts and exact catalog hashes are unchanged by this V11
candidate.

| Engine | V11 script SHA256 | V11 catalog SHA256 | Catalog rows |
| --- | --- | --- | ---: |
| SQLite | `fffffa68f4f14052c42146e0d9a5a431bf52d5c8cac409413112edc1eb0a8ed1` | `5fc8ffaefce6065c2b5734749501eb3cbb543d226c8a67fd030aad7b999f2f5e` | 87 |
| PostgreSQL 18.7 | `afce9e15af0038ad7bf18d7eb85841b169b04ca31f3aeaca2030dd4ce92f22ef` | `9971e27af5fc5d83cf4d432af219a9d4cfdd2bb8ff47f377f280ed5d4115ab64` | 2,049 |

Reproduction commands (pinned Blood 0.0.26, maintained libpq and disposable
PG 18.7 TLS/SCRAM fixture, same dependency preparation as project native
tests; never use a real DSN):

```sh
python3 tests/inbox/v11_catalog.py "$D2_PG_NATIVE"
sh tests/inbox/run-v11-native.sh
bash tests/d3/run.sh --inbox-v11
bash tests/d3/pg/run.sh --inbox-v11
```

Actual native repository typecheck, build and execution passed on **both**
shipped bSQLite and maintained-libpq PostgreSQL 18.7 TLS/SCRAM, exact source
`4cb9a8861367cab3a15a6cf461acb83eca2f5875`, tree
`73af9d0ebf11eccc2e15eb5a06a6cd5507ef6515`. Independent catalog verification
after native candidate DDL also matched the two exact hashes above.

Native controls exercise unresolved multi-edge and pruned singleton
preservation, independently proven singleton conversion, exact partial
read across a quiet reply, duplicate receipt, independent task badge, direct
self suppression and genuine dependency-ready self-news, actual profile
vs root recipient isolation, explicit read-all/mark-unread, wrong reader and
foreign-workspace denial, manual snooze/unsnooze, stale same-deadline wake
fencing, once-only due settlement, committed arrival ordering, exact path
and slash-subtree vs sibling, future path permissions and restricted ACL,
thread left and posted/mentioned/asked provenance, current board-can denial,
rename without moving path follow, final readable removal after soft deletion
without live/deleted content, and 205 actual manual reader changes exercising
exact 200+5-position coalesced pages and current state. Exact negative failures
are asserted by failure category rather than accepting arbitrary execution
errors. All controls are private storage-only; source permits are synthetic
fixture data, with no active production capture or source-event runtime.

Actual native D3 **candidate-only** V10→11 verification passed on both
engines on the exact manifest source
`5c7dc915b6fb94646ece7b4669b45f1c044652ae` (tree
`7d2a8729e68a1ff2f1bd0034da31358f56c70070`). This includes real clean V10
install, candidate check pending, exact native upgrade and data preservation,
cross-scope relational constraint negatives, exact migration history and
catalog checks, candidate re-check/idempotence, and rejection of the candidate
database by the unchanged V10 production/check gate. The subsequent
removal/page source changes do not touch the migration manifest or schema.
Exit status was 0 on both actual native D3 checks. No production deployment,
active V11 migration, new production route, live scheduler, source/event
capture or F0 native event/restart/capture suite was run.
