# Channel-scoped actor autocomplete and mention/inbox producer

Narrow coordinator-approved amendment of C2/C3/A3. Native SQLite browser-human
slice only. A4 delegate visibility and PostgreSQL D2 are not implemented here.

## Actor lookup (H1)

Namespace `plasma.interactions`:
```
list_actors(p,request_id,ws,path,prefix,after:Option<ActorCursor>,limit)
  -> ActorPage {actors:Vec<ActorView>,next:Option<ActorCursor>,event_head:i64}
read_actor(p,request_id,ws,path,id) -> Option<ActorView>
ActorCursor {handle_key:str,id:str}
ActorView {id,kind,name,handle,avatar,verified}
```

H1 exact channel mandatory; `GET /actors?channel=<path>&prefix=<query>&limit=n`
and opaque after cursor. Empty prefix enumerates authorized current human
members. Exact ID via `id` lookup for mention atom rendering. Limit 1–500,
prefix <=300 Unicode scalar values, no controls/NUL. Prefix matches safe name
or handle with SQLite ASCII case folding and exact Unicode outside ASCII.
Ordering lower(handle), stable actor ID tie break; seal cursor with current
actor/workspace/channel/filter/authorization epoch. Do not expose raw
`event_head` or unsealed internal cursor. H1 supports only actual implemented
query combinations; global actor search, agent/service identities, bulk handle/
bare/upstream profile enumeration remain unadvertised.

A3 now has `actor.list` explicit `board:read` with exact-channel target,
object not required, human only, viewer and above. B1 consumes permit after
current A2 session/membership revalidation inside D1 read. D1 joins actual
workspace member, active user, active human actor and exact channel visibility
(including explicit ACL) BEFORE filtering/ordering/LIMIT. Safe fields only;
no email, user ID, credentials, grant metadata or foreign/hidden actor counts.
Absent/hidden/inactive target ID yields identical None. Restricted channel
itself remains route-specific redacted 404 for unauthorized caller.

## Editor wire and mention semantics

The pinned upstream Board
[`mentions.ts`](https://github.com/vercel/board/blob/b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478/packages/board/src/contract/mentions.ts)
supports `@[actor-id]` and typed `@handle`. UI autocomplete selected atom
uses exact opaque actor ID; serialize `@[actor-id]`, not display label or an
author identity assertion. The UI can resolve/display safe profile through
exact current channel-scoped actor lookup. Typed case-insensitive ASCII
`@handle` resolves only when exactly one currently visible user matches.
Ambiguous, missing, inactive and hidden matches stay as originally written.
An explicit exact selected ID still requires actor's current visibility in
the same channel and workspace. No automatic email mention or global actor
lookup. Punctuation, email addresses, escaped @, inline and fenced code
don't generate notifications. Unclosed fences conservatively suppress code
content. This is native bounded prose scanning, not full upstream Markdown
parser (structured blocks remain unsupported). Maximum 128 mention token
occurrences and 50 distinct resolved recipients per message; explicit
`MentionError.TooManyMentions` if exceeded. Existing C2 text limit applies
to original and canonicalized text.

B2 creator/edit author is A2/A3 verified. In D1 writer:
- authorize actual message create/edit, resolve candidates with a fresh
  channel-scoped A3 actor.list permit; canonicalize uniquely recognized prose
  mentions to exact `@[actor-id]`. E1 creation idempotency digest remains tied
  to original validated request semantics, so retries never re-settle.
- persist message, search projection, mention relation set (stable actor IDs),
  consume A3 mention.write on actual persisted message. Remove stale
  relations on edit; insert only newly mentioned actors. Recipient's visibility
  rechecked in same transaction; never send notifications to self.
- On a **new post**, mentioned recipients follow the actual thread
  (un-exclude if left); create/update their thread inbox item (recipient+root
  key) with mention reason, preserve existing reasons/earliest unread,
  increment unread_count, clear snooze, CAS version. Editing prose (including
  removing or re-adding a mention) changes only the current relation, not
  passive news/follows. Historical already-delivered notification remains
  historical, not retracted or duplicated.
- E1 emits message.created/updated as usual, then one recipient-only
  inbox.changed event for each newly changed inbox. Same D1 transaction,
  event version from actual persisted recipient item, sender from verified
  actor, event payload version only. Immutable policy_ref is recipient actor
  ID, channel_id actual root channel. Any failure rolls all state, projections,
  version, outbox, stream head and idempotency back. No naked event call,
  no approval from client actor IDs. Thread identity remains unchanged.
- Exact self mention may persist relation but doesn't produce inbox event.
  Read-only actor-list calls do not create mention state.

Update: follows, snooze and inbox management now exist. A new message reaches
everyone who follows its thread or channel, in the same transaction as the
post. See `src/messages/inbox.blood` and docs/h1/inbox.md. The paragraph below
describes the first version.

C8 recipient-only producer is local and **not exposed in a catalog/event
feed** until E2 implements exact recipient AND current channel visibility and
proves replay/live isolation. Full inbox read/mark/snooze/follow management and
task notification semantics are still outstanding, no fake capability. B2
delete already removes mention relation; C8 message tombstone remains
authoritative. No claim that old inbox records are rewritten/deleted on an
edited/deleted mention.

Errors preserved to H1: `ActorError.InvalidRequest` 400, Corrupt redacted
500; `MentionError.TooManyMentions` 400 too_many_mentions, Corrupt 500.
A2/A3/B1/D1/E1 route-specific sanitized responses remain intact. B2 create/edit
gain MentionError in fails row, CI harnesses and H1 must propagate/map.

## Source boundaries

Separate coordinator integration patches: C2/C3/A3 narrow actor.list + policy
tests, D1 actor visibility query, D1 mention relation read, E1 recipient-only
inbox event producer, B2 atomic mention hooks and B3 actor/mention service
implementation. No schema/migration edits. PostgreSQL unsupported. No deploy
or release publication.

## Reproduction

Actual native pinned Blood 0.0.26, SQLite-backed D1, A0 maintained OpenSSL 3,
A2/A3/B1/B2/E1 sources, A2 signed synthetic OIDC fixture helper and isolated
Python environment (joserfc, requests, cryptography).
```sh
BLOOD_TOOLCHAIN=local BLOOD_JOBS=1 tests/a3/run.sh
BLOOD_TOOLCHAIN=local BLOOD_JOBS=1 A2_PYTHON=/absolute/path/to/venv/bin/python tests/b3-mentions/run.sh
```
Native fixtures use no live credentials or production data; fixture-only SQL
creates adversarial visibility/ambiguous actors and aborts recipient event
injection to prove rollback. Run integrated H1/UI HTTP tests separately.

## Native evidence (2026-12-29)

Exact pinned compiler native check and dev build passed. A3 fixture:
**127 passed, 0 failed, 0 skipped** (five new actor.list cases; existing agent
denial retained). Native signed-identity actor/mention fixture:
**4 passed, 0 failed, 0 skipped**, 38.461 seconds after adding explicit
self-mention and token/recipient-bound assertions. Existing B2 native
regression **3 passed, 0 failed, 0 skipped**, 40.344 seconds.

- Exact channel actor autocomplete by safe name/handle and scoped ID, keyset
  pages, restricted/foreign/inactive/agent denial and no private profile
  fields.
- Unique bare handle settles to exact opaque ID; duplicate explicit/bare
  target yields one mention relation and one recipient-only event. C8 exact
  version/subject/recipient policy reference; retry no duplicate. Edit
  removes relation without retracting history; new reply increments unread
  and clears snooze, thread follow retained.
- Ambiguous names, hidden recipients, escaped/code/email tokens do not
  produce notifications. Exact self mention persists relation but only the
  original message event. More than 128 tokens or 50 visible recipients
  rejected before a partial write.
- Inject recipient event failure after real message/search/mention/follow/
  inbox work: all records, idempotency, events and head rolled back; retry
  produced exactly one message and one inbox event.

Coordinator integration patches (from isolated test checkout, apply in order):
`8122dfb` (C2/C3/A3 and generator), `582a958` (D1 actor port),
`475f8d1` (D1 mention read), `82706bf` (E1 inbox producer),
`b2a38f7` and `6a239ee` (B2 hooks/fresh actor.list), followed by
B3 actor/mention sources. When integrating reactions too, preserve the
extra MentionError in tests/b3/main.blood (local patch `128bfa0`).
