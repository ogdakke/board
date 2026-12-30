# Inbox and follows: pinned upstream comparison

Reference commit `b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478`,
`packages/board/src/server/inbox.ts`, SHA-256
`a2b1b9c3b503756de3fa59526248e199c3294ca33bf353be1687c0aa990b1461`;
`packages/board/src/conformance/index.ts`, SHA-256
`3b0650f7b5880168c4c87e4bb14f290b4ce5bf832022a47ba44d1304803d006c`.
Plasma audit base `3051ef2fc165e5f027ed6c3a9f066a5632c7b7b4` (prior to
profile and watcher migrations). This is a source comparison and a pure
upstream reference, not a result of the full upstream conformance harness.

## Reference model evidence

`node tests/inbox/upstream-oracle.mjs /path/to/board` checks the exact pinned
source hash and uses Node 24 type erasure to execute the actual upstream
following reducer, reader reducer, coverage rules and `changes` coalescer.
Only A2 registration, reader history and already-authorized rendering are
in-memory adapters. No product event server, network, F0/restart harness or
production data is involved. 17/17 checks passed locally using Node 24.24.0.

The model distinguishes *arrival* from *unread*: one passive delivery per
reader/message, same-thread coalescing, a bounded list of exact unread message
references (newest 1000), a last task-news event independent of unread count,
monotonic read-through except for explicit mark-unread, and exact reader
identity. A read or manual snooze/unsnooze preserves list order; a passive
arrival or expiry wake updates it. A manual addition to an existing item
preserves its order and unread edges. Last arrival/wake wins over subsequent
reader changes for the purpose of events after a cursor, but the event shows
current item state. An item removed later is reported as removed, not an old
arrival. Current visibility is checked for **both** visible items and removal.

## Fourteen pinned inbox conformance cases

| Case in pinned order | Plasma source status / precise remaining divergence |
| --- | --- |
| 1. Mention coalescing, no own messages | Exact actor recipient, root-local item and same-transaction producer exist. Re-adding a mention via edit can count the same message again; upstream does not deliver edits at all. Existing Plasma edit notification is an extension and must be explicitly classified rather than accidentally double-counted. Reasons are appended in arrival order, not the canonical order. |
| 2. Mention auto-follow, unfollow, mention resumes | Automatic positive follow exists, but provenance `mentioned`, `asked`, `posted` not stored or returned. |
| 3. Channel and own-post following | Correct exclusion of exact writer. Own-post follow upsert only changes excluded bit: posting again does not refresh its follow order/provenance. Channel follow stores channel ID, not path. |
| 4. Leave a thread while following its channel | Explicit excluded thread wins and mention/post reopen it. Keep exact actor scope. |
| 5. Read/remove/rearrival/unfollow | Tombstone preserves version; remove does not unfollow. Existing task badge may be cleared by a later task action rather than a reader read. |
| 6. Partial mark/read and unreadFrom | Summary count/from cannot preserve non-contiguous passive arrivals. `thread_unread` includes quiet intervening replies when doing a **read** (wrong); only an explicit mark-unread intentionally repopulates visible non-own messages. No monotonic exact read boundary. |
| 7. Manual add thread or separate reply | Independent item keys and add not follow are implemented. The read-through issue affects a thread containing quiet replies. Existing-item `added` reason should be canonical. |
| 8. Snooze and arrival wake | Arrival clears snooze. Manual end moves item to top (wrong). Due snooze is only projected as awake at deadline; no persisted wake/version or once-only change. |
| 9. Ordered, label-filtered pages | Authorization intersects SQL before limit. Only one label expression. Clock+random ID ties cannot preserve causal arrival order. Both page ordering and cursor must use committed sequence. |
| 10. Task assignment and ready notifications | Existing ready follower fanout marks all as `task` instead of `thread`/`channel`; assignee cannot merge reasons. Self-assignment generates own news. Unassign, completed/failed/canceled clears historical news, unassigned fallback tells creator, expiry synthesizes ready badge; upstream emits task news only for another actor's assignment or actual `task.ready`. A task badge needs its own arrival position. |
| 11. Changes after cursor, latest state, arrival retained | Current `inbox.changed` shared-feed record has version only, no reader-local list cursor, typed change or last passive arrival/wake marker. Cannot truthfully claim upstream `inboxEvents` equivalence. |
| 12. Profile inbox separate from principal | Exact actor primary keys and recipient checks currently separate DCR identities from humans. Future profile adapter must pass verified *selected* actor, not user or grant owner. |
| 13. Child profile inbox separate from ancestor | Same invariant: ownership relation for task/profile selection is not inbox identity. No ancestor or sibling fallback; test after native v10 profile integration. |
| 14. Message key and concealment | Item lookup tries own standalone reply then root; authorize exact message/current channel before notification and mutation. Existing hidden/absent cases must stay indistinguishable. |

Additional pinned behavior outside those cases: a follow is a **path** (`ci`
exact, `ci/` stem + descendants); it may be set before any channel exists.
It remains at its old path after channel rename. Items follow current root
channel identity; they do not carry the old followed path into a new channel.
Upstream lists authorized channel follows in name order on first page only,
followed threads ordered by last own post, initial mention or explicit follow.
A successful repeated follow returns the existing reason and timestamp. It
never implicitly changes reason to `asked`.

## Proposed focused storage change (not a migration yet)

Do **not** modify immutable migrations or append a new version while v9
watcher/schedule and v10 profile catalogs are under integration. The following
is a plan subject to that manifest and actual DB checks, not a schema claim.

* Keep the current reader-local item key `(workspace_id, actor_id, item_id)`.
  Add a scoped exact unread edge relation `(workspace_id, actor_id, item_id,
  message_id, source_order)`, with item and message foreign keys, unique
  message per item, an index on source order, and max 1000 unread edges.
  Insert one edge for a passive new message, not each reason; manual add
  creates an edge for the explicitly chosen newest message. An explicit
  mark-unread replaces edges with the newest 1000 non-deleted non-own
  messages from the selected position, or selected message as fallback.
  Partial read removes only actual existing edges through that position;
  root-as-read clears all edges. Recompute summary atomically from edges for
  indexed page/filter performance. Do not populate read counters from the
  general thread history.
* Preserve committed causal position rather than random IDs or wall-clock
  ties. Persist message-order markers separately from retention-prunable
  feed rows. A monotonic workspace sequence or equivalent ordered key must
  be assigned while holding the existing writer scope. Current message
  creation sometimes applies mentions before `finish_message` allocates its
  feed sequence; new ordering must not reserve an uncommitted/hole sequence,
  change feed numbering, or alter the existing task proof bindings. Persist
  a separate message order at insert, or move inbox application after exact
  message event allocation in the same scope after verifying existing event
  contracts. Use the same order domain for task-news arrival and reads.
* Add separate item order (changes on new passive arrival, new item, actual
  due wake), version (every committed item mutation), `last_change`,
  `came_order/came_change`, read-through order and task-news order. For an
  actual wake, use the expected stored snooze deadline/version CAS; changed
  snooze or intervening arrival makes old wake a no-op. No timer should be
  required for the lazy native request that first observes a due wake. Do
  not classify manual unsnooze as passive wake for the `came` marker.
* Store channel/subtree follow key as validated path stem, thread key as
  stable thread ID; keep exclusion tombstone solely for thread. Persist
  provenance (`asked`, `mentioned`, `posted`) and committed follow order.
  Repeated explicit follow preserves existing values, mention does not
  override active positive follow, post always refreshes order. Authorize
  path even without a row using current admitted board policy and independent
  caller grant mask at that exact stem, never a fabricated visible channel.
  If a real restricted channel exists, keep its existing explicit ACL
  check. For existing future descendants, recipient authorization at each
  actual write is still mandatory. Hidden/read-denied path cannot become a
  channel existence oracle. Narrowed credentials share one exact actor's
  follows but list and mutate only their authorized path/thread.
* Keep recipient-only event admission and epoch invalidation; a dedicated
  inbox change read should use scoped reader cursor, current visibility,
  coalescing and passive precedence from the pinned model. A widened
  read must not expose another actor's cursor or removals. Do not repurpose
  the general feed into implicit inbox cursor, change event retention, or
  run the previously blocked F0 event/restart suite.

Migration warning: old `unread_count` + `unread_from` is not invertible.
Two prior histories can share count, first, wall time and item version but
have different later unread message IDs (oracle case 3). Reconstructing
quiet thread replies would silently fabricate deliveries; clearing unread
state is destructive to a user's inbox and not justified by this audit.
Create a fresh canonical relation only after migration policy is decided:
retain legacy aggregate as such until reader explicitly marks read/unread,
or obtain explicit approval to discard obsolete preview inbox state. Existing
channel-follow ID rows can be translated to known channel paths under the
same catalog migration. A dangling impossible reference must fail or be
handled explicitly, not broaden to wildcard.

## Native test gates for implementation

- Exact selected actor and profile isolation, own post/assignment silence,
  no owner/sibling fallback, narrow grant hidden channel before SQL LIMIT.
- Gap sequence: add or mention root; quiet reply; later passive arrival;
  partial read root must retain later arrived ID, not quiet reply. Duplicate
  edit or multiple reasons cannot create multiple unread edges. Explicit
  mark-unread *can* include quiet visible replies as described above.
- 1000 cap uses newest edges; task-ready only increments task news and merge
  reasons; later unassignment doesn't clear earlier legitimate notification.
- Same-ms messages/follows ordered by committed sequence, deterministic
  pagination with no missing/duplicate key. Follow nonexistent path with
  admitted path permission, future eligible child visible but prefix-neighbor
  and restricted sibling excluded; rename doesn't move the follow.
- Read/remove/add exact actor, no event or visible removal beyond current ACL.
  Due snooze wakes once on next reader request, stale wake yields no change,
  arrival replaces snooze, manual unsnooze doesn't reorder.
- Pure coalescing oracle is useful before runtime implementation. It does not
  prove product polling, cross-process wake, cancellation or restart behavior.
  Actual focused native bSQLite + PostgreSQL domain/API tests are required;
  no F0 native event/restart rerun or substitute is implied here.

## Initial V6 recipient governance correction (verified)

The audit found a concrete V6 authorization bug independent of any inbox
migration: the exact recipient predicate checked live consent and channel
ACL but not the new board-wide `can` ceiling. A recipient denied at write
time could receive a durable hidden item which a later access expansion
would reveal. The same predicate fed the MCP actor directory, while the
human-only browser directory and browser mention resolution still used the
older candidate permission filter.

Product commit `093897a33e954e2bab5e986b70a35d77c31b7d2e` intersects each
actual recipient's current governance read bit with existing scoped checks.
Human admission still requires active human membership/user/actor and ACL;
apps use their own admitted board policy and a live scope+consent+ACL, never
the owner's human board mask. Browser directory/mention lookup walks only
scoped membership/ACL candidates, filling the returned page after current
policy filtering, with cursors only on returned visible rows.

The exact tested source and fixture revision was
`627238317ca6de4115c5ee8283ba6e190b778fc3` (tree
`9dd0c879984bb0f137f454fa137a51fba7527819`), Blood 0.0.26, native M4
`test_inbox_recipient_governance_denial_does_not_backfill`:

- Shipped native bSQLite: 1/1 passed (8.452 s).
- Actual PostgreSQL 18.7 TLS/SCRAM with maintained libpq: 1/1 passed (9.955 s).

The signed synthetic human and two real DCR identities retain their original
consent, membership and ACL while a named V6 rule denies only their current
board read. A denied app is absent from the other admitted agent's directory,
no durable arrival is created while denied, and regrant reveals no missed
item. A denied human receives no unread increment from the thread they
follow, neither directory returns them, and only the later authorized
reply is delivered after regrant. The test uses disposable fixtures, not a
production account. No F0 native event/restart tests were run.
