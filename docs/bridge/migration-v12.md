# Bridge sync migration 12 design package

Status: **design package only**. No product migration, route, runtime wiring, database, credential or provider access is changed by this branch slice. The proposed DDL is in [sqlite.sql](migration-v12/sqlite.sql) and [postgres.sql](migration-v12/postgres.sql); disposable tests are under `tests/bridge/migration/`.

Pinned Board source: `4909290067f3c647939959e795be4f6fce93d401`. The engine is a
pure orchestration layer over the board's protocol (`engine.ts:191-1491`), its
Chat SDK shim (`chat-provider.ts:94-372`, `chat-sdk.ts:37-75`) and its provider
contract (`provider.ts:77-226`). It does not own a second durable state machine:
durable facts are written through `syncImport`, `syncReceipt`, `syncFind`,
`syncThread`, `syncCopies`, `inboxPush`, `inboxNext` and `inboxAck`
(`engine.ts:227-455`, `730-904`, `1059-1380`; route shapes
`api/routes.ts:731-805`; server implementation `server/a2.ts:1061-1301`).

## 1. Persisted state and atomic transitions

The table below is the complete durable state used by the pinned engine. The
in-memory maps are listed separately because none may be used for correctness.

| State | Pinned Board source | What must commit atomically |
| --- | --- | --- |
| Source entries / connection bindings | `board.ts:36-41, 472-484`; provider construction `provider.ts:77-127`; `connect.ts:47-60,134-184` | A source key and platform binding are immutable identity for every external location (`<key>:...`). Configuration or credentials may change out of band; changing a key must not rewrite existing locations. |
| Inbound delivery record and dedupe key | `engine.ts:372-389`; `chat-provider.ts:153-208`; `chat-sdk.ts:53-75`; `connect.ts:160-181`; `provider.ts:93-97` | `ReceivedEvent` requires valid `event`, `raw`, and non-empty `dedupe`. `inboxPush` rejects locations not under the source key and IDs over 300 chars (`routes.ts:803-805`); duplicate `(key, dedupe)` is an idempotent no-op. Insertion of event+raw, or none. |
| Inbound queue lease, attempt and ordering | `engine.ts:430-466`; `server/registered.ts:15-19, 26-44, 57-90, 198-301` | The oldest eligible item of one source+platform-thread lane is leased; `LEASE_MS=5min`; a live lease excludes another puller; expiry/ack error increments attempts; retry wait is `min(30s, 1s*2^(attempts-1))`; `MATCH_TRIES=5`; ack requires the exact current lease, stale ack changes nothing; success removes/acks (or marks done); error with remaining tries clears lease and sets retry time; final error marks failed. |
| Import idempotency / derived write IDs | `engine.ts:730-770`; `server/a2.ts:1061-1122, 1497-1515` | Each delivery write derives a stable ID from the delivery ID (`derivedId('board-inbound', id, n)`). A retry finds the already-landed import and returns the same message; a conflicting reuse of the same ID/place is rejected. Import row, message and origin must become visible together. |
| External thread ownership | `engine.ts:471-559`; `server/a2.ts:1413-1455` | First root claims a platform thread (both precise subthread and grouped alias); a thread cannot switch board threads. Reply requires the root/thread to already be owned (`already_synced` / `not_synced`). Claim and root message insert commit together. |
| External message -> board message link | `engine.ts:749-760, 811-829`; `server/a2.ts:1413-1437, 1457-1464` | One exact `(thread, message)` maps to one board message; an external message already mapped to another message is `already_synced`. A root import claims the precise tuple, its grouped alias when different, its thread ownership and its message in one transaction. Edits/deletes/reactions locate by this mapping or no-op if absent. |
| Board message sync metadata: `noSync`, `origin`, `from`, `importedBy`, `links` | `engine.ts:713-716, 782-830, 1290-1320`; `server/a2.ts:1077-1107, 1470-1494`; `contract/external.ts:17-24, 46-79`; `server/writes.ts` fields | Message creation writes message, origin (channel/thread/subthread/message/context), `from`, `importedBy`, `noSync` (raw flag independent of root), labels, mentioned actors, attachments, links and idempotency in one transaction. `noSync` defaults false and suppresses outbound delivery/backfill. Links keep at most 10 links, 20 files per snapshot, and copied attachments count against the 10-file message limit. |
| Edits, deletes, reactions, labels | `engine.ts:830-904`; `server/a2.ts:1123-1167` | Edit: locate; if missing no-op; apply only when text changes unless `linksOnly`; preserve file notes; update mention associations; write edit event; links replacement is separate. Delete: locate; tombstone message once; retain historical link/origin; skip if missing. Reaction: unique `(message, emoji, actor)` set; `singleReaction` removes the author's held emoji before adding; remove is idempotent. Labels: root label set/unset only for differences, with ownership (`owns` prefixes) and overrides; labels+event atomic. Any failure rolls back all mutations for that op. |
| External actor profile / person link | `engine.ts:573-642, 905-964`; `external.ts:81-101`; `types.ts:5-14` | External author ID is keyed by source key; author handle/name/avatar/isBot and optional person are recorded with the import/mention; person is re-stated by each event and may clear to none. Existing actor metadata is updated only on write (mentions do not overwrite an existing profile). |
| Target mapping: board thread <-> platform target / external thread | `engine.ts:1174-1200`; `server/a2.ts:1170-1216`; `server/targets.ts:1-4` | A `thread` receipt attaches a target (channel or thread) to a board thread after authorization and target-kind checking; root delivery to a channel records the external root thread and copy atomically (receipt + files receipt when present). `syncThread` returns root/channel/targets/external map. A `message` receipt records external thread/message and optional files, rejecting conflicts with another board thread/message. |
| Outbound copies, files receipts and final failure receipt | `engine.ts:1040-1199, 1225-1287, 1322-1378`; `server/a2.ts:1148-1169, 1497-1556` | A board message copy is keyed by `(message, target)` with external thread/message and files state (`unknown` / `refused` / `stored`). Root post must land before replies; replies wait for root external thread. `message.synced`/`message.files_synced`/`message.sync_failed` are idempotent receipts; retry after an upload may duplicate a file but never loses the text receipt. |
| Delivery attempts and give-up | `engine.ts:1130-1141, 1225-1287, 1290-1380`; `server/watch-run.ts:7-51` | `DELIVERY_ATTEMPTS=5`; an attempt that throws is retried while under 5, then the final failure is recorded as `sync_failed` and the thread lane can advance. A2's dead-letter gives fresh tries after attempt > 10; local watcher records failure at attempt 5. Edits/deletes/reactions/labels are best-effort and log/skip on failure rather than wedging the lane. |
| Inbound/outbound cursor positions | Board uses the log index/queue state (`server/a2.ts:322, 436-466`, `server/registered.ts:39-44`); self-hosted provider polling needs an explicit durable cursor | Cursor advance and its side effect (enqueue events with dedupe, or record polled position) commit together; a cursor never moves backwards; a crash before commit leaves the old cursor and duplicates are harmless through the inbound dedupe key. |
| Ephemeral Chat state | `state.ts:1-69`; `chat-provider.ts:118-132, 234-286`; `engine.ts:258-268, 303-352, 1030-1040` | Not durable: principal promise, channel resolution cache (60s failed retry), email mention cache (5min, max 1000), file-read WeakMap, Chat SDK values/lists/queues/locks/subscriptions, and webhook claims used only to release SDK claims on failed intake. Correctness must survive their loss on restart. |

### Atomic transition rules

1. **Intake and dedupe.** Verify signature first (provider adapter), validate
   `ReceivedEvent`, check all external locations carry the source key, apply
   route filtering, then insert `(workspace, source, delivery_id, event, raw)`
   with `ON CONFLICT DO NOTHING`. A duplicate delivery must not mutate an
   existing row. Malformed input is refused before insertion.
2. **Inbound claim.** In one transaction select the oldest eligible row per
   `(source, thread)` (not acked/failed, `available_ms <= now`, no live lease),
   conditionally set a fresh random lease token and `lease_until_ms = now +
   300000`, and return `attempt = attempts` (0-based on first lease). A second
   puller must observe the lease or lose the CAS. Different lanes may lease
   concurrently; one lane never has two live leases.
3. **Inbound processing.** `complete()`/person/file/link provider calls happen
   outside the DB transaction. All resulting board facts (message(s), reply
   relation, thread claim, origin/copy links, import ID, metadata, actor
   profile, labels/mentions/attachments) and the inbox result/ack commit in one
   workspace transaction. On any failure, roll back all of them, then record
   the failure attempt in a separate transaction: increment `attempts`, clear
   the lease, set `available_ms = now + min(30000, 1000 * 2^(attempts-1))`;
   after 5 failed attempts set `failed_ms` and error and let the lane advance.
   An error ack with a stale lease is rejected; a lease expiry counts as an
   attempt and is reclaimed only after `lease_until_ms`.
4. **Root/reply mapping.** Claim external thread + exact message + grouped
   alias (if any) with unique constraints; verify collision rules; insert root
   (or reply) and mappings in the same transaction. A unique collision rolls
   back the whole import, never leaving a half-created thread/message.
5. **Edits/deletes/reactions/labels/links.** One transaction per operation:
   locate target (external mapping or board ID), authorize, validate, mutate
   message/meta/reactions/labels/links plus event/idempotency record. Missing
   target is a defined no-op; conflicts roll back without partial state.
6. **Outbound enqueue.** In the same transaction as the board mutation that
   causes delivery, insert one row per `(message, target, action, revision/
   event)` with a stable `dedupe_key` and monotonic `outbound_id`. Skip rows
   that are suppressed (`noSync`, root/message no-sync, echo from same source or
   origin target) or belong to another owner. Enqueue is idempotent on
   `dedupe_key`. Rendering/provider calls happen only after commit.
7. **Outbound claim.** Per `(source, target, lane_key)` only the earliest
   incomplete row may be leased, so a reply/edit/delete cannot overtake a root
   post. Lease with a fresh token and expiry (`300000ms`), only if no live
   lease and `available_ms <= now`. This is a CAS; losing rows are returned to
   the caller as not leased. A previous expired lease is reclaimed by counting
   that try as an attempt and marking the action ambiguous if the provider may
   already have accepted it.
8. **Outbound completion and failure.** A success transaction writes the
   provider result/copy link (root external thread, message ID, optional files)
   and marks the outbound row complete, clearing its lease, in one transaction;
   the corresponding receipt/copy is never visible without the queue completion
   (or is idempotent on replay). A temporary failure or rate limit clears the
   lease, increments attempts, and sets `available_ms` (provider `Retry-After`
   where present, otherwise exponential backoff capped at 30s); a permanent
   failure marks failed immediately with error class and does not retry. After
   the attempt cap a failure is recorded as final (`sync_failed`), allowing the
   lane to progress. Stale lease acks change nothing.
9. **Crash between provider success and our commit.** The provider call cannot
   join our DB transaction. If the process dies after the provider accepts the
   write but before our result transaction commits, the lease expires and
   another worker/restart reclaims the attempt. Recovery is **at-least-once**:
   the action may be retried and can duplicate a provider message/file. This
   matches Board's explicit delivery choice (`engine.ts:1087-1092`: a duplicate
   beats a loss). The state records the attempt as ambiguous; no receipt is
   invented. Provider idempotency keys (when a provider supports one) should be
   used; operations that cannot be retried safely must be surfaced for
   reconciliation rather than silently marked failed.
10. **Cursor update.** `sync_cursors` is updated only in the same transaction
    that durably stores the polled event batch or side effect; monotonic compare
    prevents regression. Polling again after an interrupted transaction repeats
    the batch, and inbound dedupe removes the duplicates.

## 2. Proposed minimal schema (migration 12)

The DDL is exactly these 19 additive statements (11 tables, 8 indexes) in
[sqlite.sql](migration-v12/sqlite.sql) and [postgres.sql](migration-v12/postgres.sql).

| Table | Purpose / key | Smallest fields that make the invariant durable |
| --- | --- | --- |
| `sync_sources` | Connection/source per workspace; PK `(workspace_id, source_id)` | `provider` limited to `slack`, `github`, `linear`; non-secret `config_json`; `secret_ref` opaque pointer; `enabled`; timestamps. |
| `sync_channels` | Channel mapping; PK `(workspace_id, source_id, external_channel)` | Board channel FK, inbound/outbound flags, `state` (`pending`/`active`/`paused`) and reason, `updated_ms`. Index by board channel. |
| `sync_threads` | External platform thread ownership; PK `(workspace_id, source_id, external_thread)` | Unique `board_thread_id` (board root message), owner actor, `created_ms`; index by board thread. |
| `sync_targets` | Board thread -> platform target; PK `(workspace_id, board_thread_id, target)` | `source_id`, `target_kind` channel/thread, optional `external_thread` once delivered, `created_ms`; index by target. |
| `sync_message_meta` | Per-board-message sync flags; PK `(workspace_id, message_id)` | `no_sync`, `origin_json`, `from_source`, `imported_by`, `links_json`; FK to messages. |
| `sync_links` | External message link/copy; PK `(workspace_id, source_id, external_thread, external_message)` | `board_message_id`, role origin/copy, target for copy, files state and JSON; **unique** one origin per board message and one copy per board message+target (partial unique indexes); index by board message. |
| `sync_actors` | External actor profile; PK `(workspace_id, actor_id)` | source/external ID unique, platform, person, handle, name, avatar, via name, is_bot, updated_ms; FK to existing actors. |
| `sync_imports` | Replayable inbound import ID; PK `(workspace_id, source_id, import_id)` | landing message, author actor, channel, root/reply IDs, created_ms; FK to messages/channels/actors. |
| `sync_inbound` | Inbound delivery dedup + lease queue; unique `(workspace_id, source_id, delivery_id)`, identity `inbound_id` | event/raw JSON, thread lane, received/available times, attempts, lease token/expiry, acked/failed/result/error; partial ordering index by lane. |
| `sync_outbound` | Outbound action queue; unique `(workspace_id, source_id, dedupe_key)`, identity `outbound_id` | target, optional board message/thread, action, lane key, payload JSON, attempts, available time (backoff/rate limit), lease token/expiry, completed/failed times, error and error class, created time; ready index by source/target/lane. |
| `sync_cursors` | Polling/source cursor per workspace+source; PK `(workspace_id, source_id, cursor_key)` | opaque monotonic `position` and `updated_ms`. |

Why these are minimal: existing board tables already hold messages, channels,
actors, events, labels, mentions, reactions, attachments and idempotency; v12
only adds sync-specific maps/queues. A source is one row; a mapping is one row
per external channel; dedupe/retry state is one row per delivery/action; links
carry both origin and copy metadata so no separate `external_messages` plus
`copies` pair is needed. All objects are new `sync_*` tables/indexes. No existing
table, column, row, trigger, view or rule is altered, dropped or backfilled.

### Secrets

There is **no plaintext secret column** in this schema. `sync_sources.secret_ref`
is an opaque name/pointer only. Existing Plasma configuration reads secrets from
the operator environment or `*_FILE` files into memory
(`src/runtime/config/config.blood:279-331, 401-455, 479-526`) and never stores
provider tokens/signing secrets in the database. This package retains that
boundary: operator environment/file configuration remains the only existing
secret store; `config_json` is explicitly non-secret provider metadata
(API base, non-secret routing flags, workspace/team/repo identifiers).
If future per-workspace secret management is wanted, Plasma has no general
encrypted secret vault on main (the OAuth `login_attempts.encrypted_verifier` is
specific to login PKCE and is not a general secret store). That is an **open
decision** for Daniel: keep operator env/`*_FILE` references (recommended for
this migration), or approve a separate encrypted secret store and migration
later. No secret value ever appears in logs, errors, event JSON or SQLite/PG
sync rows.

## 3. Rollout and rollback checks (disposable databases only)

The tests create disposable SQLite files and a disposable PostgreSQL 18.7
TLS/SCRAM cluster; they use no existing database, server or credential.

### Requirements checked

Executed on 2027-01-01 against disposable files/databases with the live
`0a0a9d7` binary (`/home/dw/plasma-build/out/candidate-batch-1/plasma`), real
PostgreSQL 18.7 TLS/SCRAM and `tests/bridge/migration/migration_probe.py`:

- SQLite: 19 statements, script checksum
  `70dc0bc0af55f0b02d598cd3fdcfb910271c2f35384b36cd836b716a222b434f`:
  additive=true, repeat_safe=true, interrupt_safe=true, after_relay11=true.
- PostgreSQL 18.7: 19 statements, script checksum
  `34bb82005c6e98f987436241fb95cb22be786ea90e10cfb673aad4c5901ca630`:
  additive=true, repeat_safe=true, interrupt_safe=true, after_relay11=true.
- Live `0a0a9d7` on the schema-12 fixture: refused on both engines with exit
  78 and `migration: NEWER_SCHEMA current 11 app 10`. This is the rollback
  blocker described below.

1. **Purely additive.** Snapshot existing schema objects and existing rows in
   `workspaces`, `users`, `actors`, `channels`, `messages`, `labels`, etc.;
   apply v12; assert every pre-existing object/row is byte-for-byte unchanged
   and the only new objects are the declared `sync_*` tables/indexes.
2. **Independent of Relay 11.** Run the same v12 DDL against a schema-10 fixture
   and against a fixture with Relay's `messages.blind` migration applied. The
   statements never mention `blind` or any Relay object and both succeed with
   the same result.
3. **Applied twice.** A history-aware apply (marker plus DDL in one transaction)
   is a no-op on second call; a raw replay of the DDL in a transaction fails on
   the first existing table and rolls back with zero changes (safe refusal).
4. **Interrupted apply.** Start a transaction, execute a prefix of the DDL, then
   abort the connection/process without commit. Reopen: no partial `sync_*`
   objects and no marker exist, existing rows are intact; a subsequent full
   apply succeeds.
5. **Live binary `0a0a9d7` rollback check.** The current live binary is tested
   against the migrated disposable fixture and its exact result is recorded.

> **Blocking finding on the requested rollback path.** The currently live
> `0a0a9d7` binary has a strict whole-schema verifier: `verify_history` compares
> the hash of every `sqlite_schema` entry (or PostgreSQL public catalog) and
> rejects any extra object, and rejects a migration history longer than its
> plan (`src/db/migrate/migrate.blood:296-338`; PostgreSQL equivalent
> `src/db/migrate/postgres/runner.blood:186-200`). In disposable tests it
> refuses both a schema with added `sync_*` tables and a schema with only an
> added version row: SQLite `migration: SCHEMA_MISMATCH` / `NEWER_SCHEMA current
> 11 app 10` (exit 78); PostgreSQL `migration: SCHEMA_MISMATCH` (exit 78). It
> cannot run normally on a same-database schema 12 without a forward-compatible
> release. Therefore either (a) deploy a forward-compatible rollback release
> before applying v12 (the existing `swarm/candidate-schema-compat` work is the
> known starting point), or (b) place sync tables in a separate sidecar store
> so the public schema stays at 10 (adds a second database/file and is not
> recommended), or (c) accept backup/restore rollback. This requires Daniel's
> decision; see below.

## 4. Decision page for Daniel

**What changes (if approved):** one additive migration 12 after Relay 11, adding
only 11 `sync_*` tables and 8 indexes (19 SQL statements) for sources/connections,
channel mappings, external thread/message links, actor profiles, replayable
imports, inbound delivery dedupe+lease, outbound action queue+attempts+lease and
cursors. No existing table/column/row is altered or backfilled. No provider
token or signing secret is stored in the database; `secret_ref` points at
operator configuration/`*_FILE` or a future approved vault.

**Size:** 11 tables, 8 indexes, 19 statements, 8,854 bytes of SQLite DDL and
9,735 bytes of PostgreSQL DDL, zero data rewrite. SQLite and PostgreSQL 18.7
use the same logical constraints; SQLite
uses `INTEGER` booleans/identity and PostgreSQL uses `BOOLEAN`/identity with
`COLLATE "C"` text, matching existing migration style. Tests run on disposable
databases only.

**Rollback:** DDL is transactional and additive; SQLite/PostgreSQL tests show
interrupted apply rolls back cleanly and reapply succeeds, and repeat apply is
a safe no-op. **Live `0a0a9d7` cannot open a same-database schema-12 file**: its
whole-catalog/history verifier fails closed. To make live-binary rollback work
as requested, approve one of: (1) first ship a forward-compatible compatibility
release that accepts named schema 12 with frozen checksum/catalog fingerprint,
then roll back to that release (recommended); or (2) keep sync tables in a
separate sidecar database/file (more operational complexity, not recommended);
or (3) rollback by restoring the pre-migration backup (safe but not zero-data-
loss for writes after cutover). No migration is applied by this package.

**Risks / open decisions:**
- Rollout prerequisite above (compatibility release vs backup restore).
- Per-workspace managed secrets: keep operator env/`*_FILE` references
  (recommended) or separately approve an encrypted secret store.
- Provider calls are at-least-once across a crash between provider success and
  our receipt commit; Slack/GitHub/Linear may duplicate a post/file in that rare
  window unless provider idempotency keys/reconciliation are added. Board
  explicitly prefers a duplicate over loss (`engine.ts:1087-1092`).
- Actor rows: existing `actors` has no `external` kind; v12 stores external
  profile metadata in `sync_actors` and expects existing actor rows/agent kind
  or a later explicit actor extension. Confirm accepted representation.
- File bytes are not copied by v12; only file metadata/state/link receipts.
- Outbound maximum attempts (5 in Board engine; queue retry backoff capped at
  30s) and rate-limit headers should be pinned in the engine slice before wiring.
