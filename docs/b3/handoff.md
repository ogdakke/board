# B3 reaction slice

Initial real SQLite browser-human implementation. No labels, inbox, mentions,
agents, MCP or D2 functionality is advertised by this lane.

## Public service

Namespace `plasma.interactions` owns:

- `add_reaction(p:plasma.auth.accounts.Principal, request_id, ws, message_id, emoji)`
- `remove_reaction(p, request_id, ws, message_id, emoji)`

Both return E1 `WriteResult{result_ref,replayed,changed}`. H1 authenticates the
unsafe browser request (session, origin, CSRF) via A2 before service entry.
Route C2 `POST /messages/:id/reactions`, body exactly
`{emoji: string, remove?: boolean}`, returns `{ok:true}` on success,
including no-op retries. No actor, grant, workspace, user or credential field
is accepted from the body; session-derived exact actor controls the relation.

B3 resolves exact message and channel in one D1 writer transaction, constructs
and revalidates current A2/B1 policy context there, consumes A3
`reaction.write` for actual object, then starts E1 message plan. Relation key
is (workspace, message, canonical emoji, actor). A real add/remove calls D1
`touch_message` CAS at observed version (revision unchanged) and E1 emits
exactly one `message.reaction.changed` event after state change. Duplicate add
and absent removal are no-ops; E1 validates version unchanged, no event. A
failure anywhere rolls back relation, version, event and stream-head changes.
Message tombstones reject add/remove and have empty reaction views. No automatic
retry of uncertain commit; repeating the same add/remove is intrinsically safe
in the absence of an intervening contrary write.

Error `plasma.interactions.Error.InvalidEmoji` maps to C2 400 invalid_request,
InvalidRequest likewise; MessageNotFound maps to message_not_found 404;
MessageDeleted maps to 409 message_deleted; Corrupt maps redacted 500.
A2/A3/B1/D1/E1 errors remain preserved and H1 sanitizes membership/tenant/hidden
object denials. Missing D2/backend fails closed at startup; no cross-engine
fallback.

## Alias normalization

The C2 HTTP wire accepts a lower-case short name 1–64 ASCII bytes comprising
`[a-z0-9_+-]`, not arbitrary Unicode or colon-wrapped client shorthand.
Reject `constructor`, `__proto__` to avoid inherited JS map keys. Unknown
well-formed custom names remain themselves (upstream compatibility).
Normalize all known aliases from pinned upstream Board canonical mapping
(e.g. `+1`/`thumbsup` -> `thumbs_up`, `white_check_mark` -> `check`,
`tada` -> `party`). Client display/Unicode conversion belongs to UI/client
and should reuse the pinned mapping. Canonical short names come from Chat
SDK 4.41. Data adapted from
[vercel/board @ b4e1cbd](https://github.com/vercel/board/tree/b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478/packages/board/src/contract)
`emoji.ts` and `emoji-table.ts` under Apache-2.0
(license preserved in this directory). No dependency on JS runtime or sync
adapter in native core.

## B2/D1 integration

Coordinator-approved separate D1 keyset read port
`reactions_page(scope,id,after_emoji,after_actor,limit)`, stable full
(emoji,actor_id) relation order. Filter by scope AND exact message before
LIMIT; B2 authorizes message first. B2 `MessageView.reactions` now returns
actual `Vec<ReactionView>{emoji,actor_id}` for every view (exact message,
own-key lookup, list, thread and summary). H1 projects emoji -> actor ID
array, never credential ID. Tombstones have empty arrays. Projection is
bounded across a whole B2 response (including repeated root/last summaries):
a conservative 1 MiB reaction-only encoded-size estimate, using six bytes
per source byte plus per-record overhead. Pages of 500 are internal
repository batches, not a result ceiling. If response would exceed budget,
fail `plasma.messages.Error.ReactionProjectionTooLarge` explicitly
(e.g. 413 response_too_large; smaller message page may be retried), never
truncate or substitute empty data. No schema/migration change.

Thread reply pagination fix is isolated from B3; D1 excludes root before
LIMIT for read replies, retains root-inclusive latest for write after-fence.
B2 returns root separately. H1 must consume the actual replied-to identity.

## Reproduction on merged candidate

Use pinned Blood 0.0.26, SQLite D1, A0 FFI (OpenSSL 3), B1, B2, E1, A1/A2/A3
and A2's Python dependency environment (joserfc, cryptography, requests).
```sh
BLOOD_TOOLCHAIN=local BLOOD_JOBS=1 A2_PYTHON=/absolute/path/to/venv/bin/python tests/b3/run.sh
```
Native fixture uses verified synthetic signed OIDC login and real disposable
SQLite DB, no production secrets/data. Fixture SQL only sets adversarial ACLs,
inspects storage, injects a failing event trigger, and populates an oversized
reaction set to verify bounded behavior.

## Native evidence (2026-12-29)

Combined B3 + D1 keyset + B2 reaction projection + reply pagination correction
passed `blood --frozen check --all-errors` and
`blood --frozen build --dev --opt 0 --lto off`. B3 signed synthetic OIDC/native
SQLite fixture: **4 passed, 0 failed, 0 skipped**, 47.040 seconds.

- Alias groups and exact actor add/remove, custom names, invalid emoji and
  map key rejection, revision independence, edit/delete preservation,
  actor/version/event values.
- Viewer, hidden, foreign, and stale revoked session denials.
- Event-insert failure rolls back relation and version changes on both
  add and remove; four concurrent alias-equivalent additions commit one
  event/version bump.
- Complete 501-row projection via D1 keyset, oversized 5,000-row fixture
  rejected explicitly instead of truncating.

Coordinator stages the separate B2/D1 reaction projection changes before
advertising H1. Actual upstream HTTP integration and production browser
proof remain pending; no deployment or release performed.
