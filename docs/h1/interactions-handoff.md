# H1 follow-up: actor autocomplete and reactions

Uses exact native B3 reaction + actor/mention services and B2 bounded read
projection; not a new auth model or fake route. Root owns runtime registration
and H2 capability list.

## Registration

| operation | route ID | method | worker body plan |
| --- | ---: | --- | --- |
| actors | 22011 | GET /workspaces/{workspace}/actors | 0 bytes |
| react | 22012 | POST /workspaces/{workspace}/messages/{id}/reactions | 8192 bytes |

Coordinator extends existing H1 worker dispatch range through 22012 and
adds only `actors`, `react` to H2 session workspace operations list once the
actual combined native routes pass. No agent, MCP bearer, event feed, label,
attachment, task or inbox API support is advertised by this patch.

## Actors and editor mentions

`GET /actors?channel=<exact>&prefix=<query>&limit=n&after=<opaque>` returns
`{actors:[{id,kind,name,handle,avatar,verified}],next:string|null}`.
Current actor.list policy requires exact authorized channel and verified
human session (viewer or above). B1/D1 revalidate the caller and filter
candidate current active human actor/user/membership/channel ACL before
keyset ordering. Name or handle prefix matches case-insensitive ASCII
(exact non-ASCII outside ASCII). The optional cursor is authenticated and
confidential using A0 AES-GCM; its binding includes verified actor, user,
credential, workspace, operation, and canonical JSON of exact channel and
prefix. Every continuation revalidates current authorization; this ordinary
page cursor is not a C8 event cursor and no raw event-head is emitted.
Limit 1–500; empty prefix lists visible current humans. Exact selected actor
lookup `GET /actors?channel=<exact>&id=<opaque actor id>` returns an array
with zero or one safe actor. Reject prefix/limit/after combined with exact id;
hidden and missing actor IDs identically produce empty array. No private
email/user ID/credential/grant fields. Upstream global actor discovery, agent
profiles, handle/bare and multi-ID filters remain unsupported (501 for the
known deferred filters, 400 for malformed combinations). H1 does not accept
Authorization bearer as a substitute for a browser credential.

Editor atom uses pinned upstream `@[actor-id]`. H1 post/edit passes original
text to real B2; B3 resolves eligible unique typed @handle to stable exact
actor ID in same writer transaction and keeps unresolved text. B2 read
returns actual canonical text including selected actor IDs, so UI resolves
display through actors exact lookup. No fake mention list or synthesized
profile. Native B3 mention/inbox/follow and C8 producer are in same commit;
event feed and full inbox API remain unavailable until E2/B3 completes.

## Reactions

`POST /messages/{id}/reactions` strict body
`{emoji:string,remove?:boolean}` returns `{ok:true}`.
Actual browser session + origin/CSRF, no client actor or principal field,
known aliases normalized by B3 pinned upstream mapping. Repeated equivalent
add/remove no-op returns ok without extra event/version. Optional idempotency
header unsupported; operation's relation key supplies intrinsic repeat safety.
H1 serializes persisted complete authorized B2 reaction projection as
`reactions: { canonical_emoji: [exact_actor_id, ...] }` in exact message,
list, thread and summary views; not empty placeholders. Deleted tombstones
produce empty map. Oversized projection maps explicit 413 response_too_large,
never truncated. B2 reaction mutation advances version not revision.
Unsupported attachments, labels, task, sync metadata remain explicitly
rejected or empty only where no producer can create them.

Explicit mapped statuses include malformed reaction/actor request 400,
too many mentions 400 too_many_mentions, hidden/missing route-specific 404,
browser auth 401, forbidden 403, message deleted 409, integrity failures
redacted 500 and dependency/unknown commit redacted 503. All known error
variants are explicit; no silent catch-all or dependency detail leak.

## Reproduction

Stage coordinator's native A0 browser hotpath `9b4890b`, H1 typed lint map
`2ba9084`, exact B3 reaction/actor/mention and D1/E1/B2 integration commits
before this patch. Actual pinned native toolchain, SQLite, signed synthetic
OIDC A1/A2 helper and Python dependency environment:
```sh
BLOOD_TOOLCHAIN=local BLOOD_JOBS=1 A2_PYTHON=/absolute/path/to/venv/bin/python tests/h1/run.sh
```
H1 fixture dispatches native HTTP router with actual H2 session and cookie
authentication. Fixture SQL only creates adversarial identities, hidden
resources and revokes sessions. No real credentials/customer data, no deploy.

## Verification

2026-12-29 native check all errors and dev build passed, with A0 native
browser hotpath integrated. Native lint: no warning/error (only advice).
Signed synthetic OIDC routed SQLite suite: **4 passed, 0 failed, 0 skipped**,
6.151 seconds on final source. Existing first-post/retry, visibility/cursor and
strict scope suites retained; new route fixture covers two verified humans,
safe actor projection, prefix/id/keyset, cursor tampering, filter and
cross-session mismatch, hidden/foreign/absent channel/actor denials, no agent
listing or bearer substitution, actual settled mention text plus recipient
inbox/event rows, idempotent aliased reaction add/remove and exact actors,
list/summary projection, origin/CSRF, invalid fields, deleted tombstone and
revoked session. No real Google or live production backend access.
