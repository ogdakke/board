# Proposal: persisted reaction insertion order (#9)

Status: proposal only. No migration, schema bump, or reaction-read change is
included in the messages-2 candidate.

## Gap

Board (`contract/folds.ts` reaction fold, `emoji.test.ts:20-26`, and
`board.test.ts:318-327`) preserves the order in which actors added a reaction
for each emoji: a reaction map is `emoji -> [actor, ...]` in insertion order.
The local `reactions` table has primary key
`(workspace_id, message_id, emoji, actor_id)` and no sequence column, and both
SQLite and PostgreSQL read it with `ORDER BY emoji,actor_id` (see
`src/db/sqlite/interactions.blood:21-24,288-291` and
`src/messages/messages.blood:429`). Re-adding after a removal is a new
insertion and must move to the end; removing the middle actor must keep the
relative order of the others. Lexicographic actor order cannot represent that.

## Required durable fact

For each live `(workspace, message, emoji, actor)` reaction, persist a
workspace-local monotonically increasing insertion ordinal. It must be
allocated in the same authorized write transaction as the reaction row and
event, and preserve the event append order:

- new add in a still-unused message/emoji/actor slot: allocate above every
  existing reaction ordinal in the workspace (or message/emoji namespace; a
  workspace-wide ordinal is simplest and matches event order);
- duplicate add/no-op: retain the existing ordinal and version;
- remove: delete the row (and ordinal) so a later re-add gets a new ordinal;
- reaction row, event append, message version bump, and ordinal allocation
  commit or roll back atomically.

Reads then return reactions ordered by `(emoji, ordinal)` rather than
`(emoji, actor_id)`. Pagination/filter cursors for reactions must key on
`(emoji, ordinal, actor_id)` or an opaque bound cursor; current response
projection caps at 20 reactions per message with `reactions_more`, so the
projection boundary also needs a deterministic order over the persisted
ordinal.

## Schema proposal (target schema 12, subject to schema approval)

SQLite and PostgreSQL both add a non-null integer ordinal column to
`reactions`, for example `reaction_seq INTEGER/BIGINT NOT NULL CHECK
(reaction_seq >= 1)`, with an index on
`(workspace_id, message_id, emoji, reaction_seq)` and a uniqueness constraint
on `(workspace_id, reaction_seq)` if workspace-wide ordinals are used.

This changes the target schema version from 11 to 12. It must not ship inside
the schema-10-compatible release or the schema-11 compatibility window. A
separate `deploy/schema-approval.json` entry naming the exact target 12,
approver, and reason is required before the migration can be applied.

## Backfill of existing rows

Existing reaction rows have no ordinal. The current local
`message.reaction.changed` event stores only `{rootId, version}` in its
`data_json` (`src/contracts/events/v1.md:53`); it does not retain the emoji or
whether the event added or removed, so the exact historical insertion order of
existing rows cannot be reconstructed from the retained local log. The
migration should therefore be explicit about that limit:

1. Add the column/index and allocate ordinals for newly written rows from the
   workspace/event sequence.
2. Backfill existing rows deterministically, preserving today's read order
   (`ORDER BY emoji, actor_id`) as a contiguous ordinal range per
   `(message, emoji)`, or with an `order_known`/epoch marker if the product
   wants to distinguish pre-migration rows. Do not claim historical Board
   insertion order for rows that predate this migration.
3. If exact historical order for old rows is required, that needs a separate
   decision to capture emoji/action in future reaction events plus an
   approved operator data source; the existing local event log alone cannot
   supply it.
4. Make the migration transactional and idempotent under the normal migration
   lock; fail closed rather than leave a partial backfill.

## Compatibility and rollout

- Old rows without order remain readable under the old lexical order until
  the approved migration lands; this is the known #9 parity gap.
- After schema 12, old binaries must fail closed at the schema check rather
  than read un-ordered rows. Rollback requires the approved rollback plan and
  schema-12 compatibility, not an automatic downgrade.
- New binaries reading a schema-11 database must keep the existing lexical
  fallback until schema 12 is applied; do not silently claim insertion order.
- Tests required before implementation: Board `emoji.test.ts:20-26` and
  `board.test.ts:318-327` translated to SQLite and PostgreSQL, removal/re-add
  order, concurrent add ordering, event/row rollback, migration backfill from
  retained events, retained-history fallback, and schema/rejection checks in
  the D3 migration suite.

This document is only the proposal requested for #9; no implementation is
made here.
