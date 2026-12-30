# Channel and label lifecycle parity

Baseline: Vercel Board source `b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478`, especially `packages/board/src/api/routes.ts` (`ChannelsQuery`, `CreateChannelBody`, `RenameChannelBody`, `LabelBody`), `src/server/writes.ts` (`writeChannel`, `writeRename`, `writePost`, `writeLabels`), `test/channels.test.ts`, `test/label-values.test.ts`, `test/author-labels.test.ts`, and `test/label-if.test.ts`.

The active route authority is documented in [C3 channel lifecycle supplement](../c3/channel-lifecycle-v1.2.md).

## Channel behavior

- Channel discovery `prefix` is **literal startsWith**, with a 501 UTF-16-unit bound; `dev` includes `dev`, `dev/x`, `development`, and `dev/` excludes `dev` itself. This is intentionally distinct from the trailing-slash subtree semantics of grants and thread selectors. The repository applies access filtering and literal prefix before limit, and channel discovery retains the existing actor/workspace/filter-bound signed page cursor.
- Explicit creation is a read+post operation, not a manage operation. The same verified invite-only membership, role, credential scope, current path rules, and private ACLs apply. Existing channel: 200 `created:false`; newly inserted channel: 201 `created:true`. The workspace writer serializes races with posts and other creates; no second channel exists at the same path.
- A first valid post or root task/batch creates its channel in the same writer. Actual channel row and operation permits are checked in that write, and any denial or later operation failure rolls back the row, authorization epoch and domain mutation. Retrying an old root post key after rename/reuse does not commit a newly empty channel or disclose a different channel's post.
- DCR delegated post-only grants can materialize their future path without gaining read scope. Explicit create stays on the authenticated browser API; delegated root posts need `message:write` and the actual `post` permission. Until the separate blind-write projection is implemented, browser post-only writes that cannot produce a full readable response are denied **before** committing; they do not falsely return a 404 after writing.
- Rename requires both paths' manage rights and existing workspace-role/token upper bounds before existence checks. Same path is 400 `invalid_request`; taken destination 409 `channel_exists`; genuinely missing authorized source 404 `channel_not_found`; grant carry impossibility 409 `channel_granted` with redacted details. The current transactional v6 path-rule carry and existing legacy private ACL still apply. Stable channel/message IDs and message revision/version survive rename.

Pinned upstream exposes channels list/create/rename only: there is no separate channel delete or channel edit operation to invent. Its channel summaries include message/thread counters and last index; Plasma's existing channel projection uses stable opaque IDs and metadata, not those counters. This slice does not claim matching that projection. The current journal has no reviewed `channel.created` or `channel.renamed` event type, so this slice does not advertise those or fabricate evidence for them.

## Label behavior

Upstream labels are per-message key/value maps with ordinary labels, reserved `board.*`, and author-only `board.author.*`; there is no label-definition registry. Plasma's existing literal key validation, 64-character keys, 256 UTF-16-unit values, write-time control-character refusal, conditional `if` with at most 16 keys, atomic conflict and ordinary message-label lifecycle remain in use. The prior conversation slice introduced per-matching-message/root AND for repeated read label filters. The product still has a finite per-message label cap and bounded query/response allocations; no claim of unbounded parity.

The separately coordinated profile/author lane owns exact upstream `wroteAs` author-only label access: the writing actor or owning ancestor principal/profile, not an arbitrary administrator. This slice does not change author/authorship policy or implement blind browser message projections, external sync labels, or a new journal event type.

### Combined V8 acceptance and active task-source binding

Native check/build on combined V8 source passed; the actual one-shot signed
browser/DCR channel fixture ran 14 groups on each SQLite and PostgreSQL
18.7 TLS/SCRAM, including literal search across rename/path reuse and
unknown/invalid structured-schema rollback for browser post/task/batch and
DCR first post. The selected existing-channel task control created the
channel explicitly, then observed the same stable identity and unchanged
authorization epoch across task creation, exactly two events (`message.created`,
`task.created`) with the same authorized actor/subject/channel and ready
version 1. The sole task timing-source edit is `.New`'s existing-channel
binder, now permitting transactional materialization of a new path; no lease
CAS, claim token, protected proof, event payload or timing parser changed.
The browser source edit touches only channel listing/create/rename routes.
Active reviewed source pins updated for those two files only; historical
contract hashes and evidence are untouched. Fresh creation's 201/created:true
wire is handled by the separate current F14 v4 adapter, not relabeled as
historical 200 or evidence of a fresh capture/restart.
