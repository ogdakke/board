# Migration 13 (`direct_uploads`) decision

## Decision

**Recommendation: drop migration 13 (`direct_uploads`).** The hidden restricted
quarantine channel (`plasma-direct-uploads-v1`) already carries channel-less
uploads end to end using the existing `attachments` table and schema 10. No new
table, column, index, migration, schema approval or rollback migration is
needed. This package is docs and tests only; nothing was applied and no
production data or environment was accessed.

The proposal would have been the next schema change after the v11 Beacon and
v12 reaction-order proposals (production/base schema remains 10). The earlier
WIP implementation (`5072cf6`) put direct-upload metadata in a separate
`direct_uploads` table. That table would not have solved the remaining Board
behavior differences below: it still required a non-null owning actor and an
expiry, and it still materialized an attachment only on link. Keeping it would
add a migration and dual lifecycle without adding a capability.

Because migration 13 is dropped, the conditional forward-SQL/timing/lock,
old-binary-on-new-schema, new-binary-on-old-schema and rollback requirements do
not apply: the schema is unchanged, current binaries share schema 10, and there
is no downgrade step. If a future feature changes schema, it must start a new
proposal with its own SQL, measured lock window, compatibility and rollback
evidence.

## What the quarantine channel can and cannot express versus Board

Pinned upstream is `vercel/board@4909290067f3c647939959e795be4f6fce93d401`.

Represented equivalently today:

- **Channel-less upload before linkage.** Board keeps upload metadata in the
  blob store with no channel (`packages/board/src/server/blob.ts:57-60,84-102`)
  and later resolves attachments by read permission
  (`packages/board/src/server/a2.ts:463-471,515`). Plasma stages the pending and
  finished row in the fixed restricted quarantine channel with no
  `channel_access` rows (`src/db/sqlite/direct_uploads.blood:10-26`,
  `src/attachments/direct.blood:79-94,176-191`), then rebinds it to the posted
  channel only on link (`src/messages/messages.blood:200-214`,
  `src/db/sqlite/direct_uploads.blood:40-45`). The quarantine channel is not a
  message channel and gets no messages or events.
- **Per-principal ownership.** Board stores the root principal as
  `uploadedBy` and permits finish/read when `upload.uploadedBy === caller.id`
  (`blob.ts:73-77,99,115-121,164,183,191`; `a2.ts:865,870,873-874`). Plasma
  stores the acting profile actor ID in `attachments.owner_actor_id` and
  compares principals through `same_uploader`/`principal_of`
  (`src/attachments/attachments.blood:10-14`), so profiles of one principal
  share a staged upload while another principal, including another OAuth app
  of the same human, does not. This preserves Board's principal ownership.

Not expressible with the hidden quarantine channel (and not fixed by the
proposed separate table):

| Board behavior | Board reference | Quarantine limitation / consequence |
|---|---|---|
| An unlinked upload has no metadata expiry and no cleanup; only the signed PUT URL expires. `finishUpload` also does not check the ticket deadline itself. | `blob.ts:79-102,115-121,140-170,179-198` (`DIRECT_UPLOAD_TTL_MS` at 140, signed URL expiry at 158,168; finish writes metadata at 190-196 with no time check) | Plasma reuses `attachments.expires_ms` (`src/db/sqlite/schema.blood:40`): a start ticket expires after 30 minutes (`src/attachments/direct.blood:7,169,182`) and a finished unlinked upload after 15 minutes (`direct.blood:8,186-190`). Reads and links fail past expiry, and a later start lazily orphans/deletes at most 64 expired rows per call (`direct_uploads.blood:28-38`, `direct.blood:87-96`). This is an intentional retention difference already recorded in `docs/catalog/parity.md:67-69` and in the frozen batch-6 parity notes; it cannot represent indefinite retention without changing the expiry/lifecycle policy, not because a table is missing. |
| An upload can have `uploadedBy: null`: `writeUpload`'s input leaves `uploadedBy` optional, metadata omits it when absent, and `readUpload` returns `null` for omitted/unknown values (legacy/pre-record/imported metadata); a `readsAll` caller can read or attach it. The upload API passes `principal.id` (sync import callers can use `IMPORT_BYTES_MAX`), but the metadata model still admits null. | `blob.ts:73-77,84-102,115-121`; `a2.ts:383-387,463-471,859-865` (`principal.id` and `IMPORT_BYTES_MAX` at 860-865) | `attachments.owner_actor_id` is `NOT NULL REFERENCES actors(actor_id)` (`src/db/sqlite/schema.blood:40`; same PostgreSQL schema `src/db/postgres/schema.blood:40`). There is no null/unowned or not-yet-registered owner state; staged reads require a non-null owner (`src/attachments/attachments.blood:389-399`). The WIP migration-13 table also declared `owner_actor_id ... NOT NULL REFERENCES actors(actor_id)`, so a separate table would not have represented null uploaders either. |
| `access.readsAll` can read another uploader's staged upload (and attach it). | `a2.ts:383-387` | Plasma deliberately keeps staged reads uploader-principal-only (live `workspace.read` plus `same_uploader`, `attachments.blood:389-399`; documented known difference `docs/catalog/parity.md:67-69`). The hidden channel cannot simply grant an admin `channel_access` to widen this: the browser channel-list SQL treats any `channel_access` row as visible even for `restricted` channels (`(visibility='workspace' OR ca.actor_id IS NOT NULL)` at `src/db/sqlite/entities.blood:464-468` and `src/db/postgres/entities.blood:322-326`), which would expose quarantine to that admin in `/channels`. A separate metadata table could decouple staged grants from channel listing, but migration 13 itself did not implement that authorization change. |
| Upload metadata is independent of any channel row or path, and the same upload can be referenced by more than one post. | `blob.ts:57-60,84-102,115-121`; `a2.ts:463-471,515` (attachments are read and copied into the message; upload metadata is not consumed or tied to a channel) | The quarantine design requires a fixed channel row and permanently reserved path/ID (`direct_uploads.blood:10-26`), refuses caller creation of that path (`src/workspaces/workspaces.blood:39-41`), and fails closed if an older binary/user created the path first (`direct_uploads.blood:18-26`). Linking is one-time (`status='staged'` to `attached` with `message_id`, `direct_uploads.blood:40-45`; `messages.blood:200-214`), so the same attachment ID cannot be reused in a second post. A separate table would remove the reserved channel row, but it would not by itself make uploads reusable unless the attachment/link lifecycle also changed. |
| No upload-listing route exists on Board; uploads are only `POST /attachments`, upload start/finish, and `GET /attachments/:id`. | `packages/board/src/api/routes.ts:1624-1630` | Not a missing Board endpoint. Plasma likewise has no unplaced-upload listing route (`src/attachments/http.blood:10-20`); the quarantine rows remain internal. If an internal unplaced listing is ever wanted, the existing `attachments` rows in the quarantine channel can supply it without a new table. |
| Board local channel views can carry optional `threads`, `messages` and `lastIndex` counts. | `packages/board/src/contract/folds.ts:386-391`; `packages/board/src/api/routes.ts:1301-1307`; `packages/board/src/server/a2.ts:589-597` | Plasma has no stats route and its channel projection is only `{id,path,visibility,createdAt}` (`src/api/plasma/plasma.blood:282-288,459-467`; route table `src/api/plasma/routes.blood:63-111`). The quarantine channel has zero messages and threads and is never a message channel, so it cannot contribute a message/thread count. If stats are added later they must compute from visible channels only. Migration 13 is not needed for stats. |

On this branch base (`beea48c`, before the approved batch-6 changes), the
ordinary one-request `POST /attachments` still requires `x-board-channel`
(`src/attachments/http.blood:266-275`), so only direct upload start/finish is
channel-less here. The frozen approved batch-6 branch adds channel-less
one-request uploads through `upload_unplaced` using the same quarantine row and
the same schema 10. That additive code path is separate from migration 13; the
decision here does not require or depend on a schema change.

## What remains different after dropping migration 13

These are the remaining observable differences, all outside a schema
migration:

- Unlinked staged uploads expire (30-minute start ticket, 15-minute finished
  link window) and are lazily cleaned; Board keeps metadata indefinitely.
- Board can represent `uploadedBy: null` (imports/legacy) and a `readsAll`
  caller can read another uploader's staged file. Plasma cannot express a null
  owner and intentionally keeps staged reads owner-principal-only.
- Plasma's quarantine occupies a real restricted channel row and permanently
  reserves `plasma-direct-uploads-v1`; Board upload metadata occupies blob-store
  keys (`board/uploads/...`, `board/attachments/...`) and no channel path.
- Plasma links an upload once (rebinds the row to the posted channel and
  message); Board retains upload metadata independently of messages.
- Channel responses omit Board's optional local stats fields; Plasma has no
  stats endpoint.
- One-request channel-less uploads are added by batch-6 code, not by this
  base; they still need no schema change.

## Listing/leak audit (Q4)

The quarantine channel is `restricted` with zero `channel_access` rows
(`src/db/sqlite/direct_uploads.blood:10-26`). The following surfaces were
audited in code and, except `/events/stream`, exercised through the actual
listener for owner, un-narrowed member, un-narrowed admin, and MCP owner/admin
tokens with a global `*` read grant. Browser and MCP listings run in
`tests/coordinator/providers.py` (`check_direct_uploads`) on SQLite and
PostgreSQL; `/events/stream` is covered by the shared event-delivery audit
below (it has no quarantine event to replay).

| Surface | Why it cannot show the quarantine channel / rows | Added/verified assertions |
|---|---|---|
| Browser `GET /channels` (list, prefix, `limit=1` pagination, `next`) | SQL filters `visibility='workspace' OR ca.actor_id IS NOT NULL` before `LIMIT`, with board-grant/reach filters, in both SQLite (`src/db/sqlite/entities.blood:461-468`) and PostgreSQL (`src/db/postgres/entities.blood:319-326`); `list_channels` consumes each returned row (`src/workspaces/workspaces.blood:321-338`); response has no count fields (`plasma.blood:282-288,459-467`). | Visible channels are placed on both sides of the hidden path, including siblings sharing its textual prefix. Iterating `limit=1` returns every visible channel once, never hidden/restricted, never an empty/cursor gap; exact prefixes for visible siblings and the hidden path (and `plasma-direct-uploads-v1/` subtree) omit the hidden row; each channel has exactly `id,path,visibility,createdAt`. |
| Browser `GET /messages` and `POST /messages` | Missing and unreadable/restricted channels share `channel_messages`' empty page (`src/messages/feed.blood:10-44`), with route projection at `plasma.blood:481-495`; writes authorize the channel (`plasma.blood:497-...`, `workspaces.blood:172-200`). | For hidden, restricted and missing paths, `GET /messages?channel=...` returns the same empty message page (`messages: []`, `older: null`; the sealed cursor is bound to the requested channel binding); `POST /messages` to hidden/restricted returns the same 404 `channel_not_found`; a non-hidden missing path still follows Board's first-post channel creation for a caller who may create there; legacy happy path still visible. |
| Browser `GET /threads` (search, channel exact/subtree, global) | Search paths authorize the channel and use `Viewer` channel visibility (`src/messages/messages.blood:1275-1345,1352-1421`; `src/db/sqlite/interactions.blood:176-181`; `src/db/sqlite/literal_search.blood:85,99-104`). | Hidden, restricted and missing exact channel searches return the same `404 channel_not_found`; hidden/missing subtree searches return `threads: []`; hidden path/id never appears; global text search returns the visible linked post and no hidden channel. |
| Browser `GET /events` and `/events/stream` | Feed re-authorizes each event's message and channel (`src/messages/feed.blood:141-... ,235-...`); quarantine create/finish/link inserts no event (only `create_upload_intent` / attachment status updates in `direct.blood:79-96,176-191` and `messages.blood:200-214`). SSE replay uses every event with per-event visibility/authorization (`src/events/stream/stream.blood:298-300,339-340`; `src/events/delivery/delivery.blood:211-225`), and no event targets the quarantine channel. | Feed filtered by hidden/restricted/missing channel returns an empty event list (the sealed position cursor is bound per request); unfiltered feed and legacy-channel feed show visible posts and never hidden path/id; MCP `board_events_replay` (`src/mcp/tools/tools.blood:577-588`) checkpoint response is empty and returns no hidden reference. The SSE source is the same event log and delivery reauthorization; quarantine workflow never appends an event. |
| Browser stats / channel counts | No stats route (`src/api/plasma/routes.blood:63-111`); channel JSON has no counts (`plasma.blood:282-288`). | Exact channel key assertion above; no stats surface exists to disclose the hidden row. |
| Browser `GET /actors` (web) | Per-channel actors authorize the channel first (`src/interactions/actors.blood:67-87`); MCP directory resolves channel path and consumes `actor.discover` (`actors.blood:173-181`). This base has no workspace-wide `/actors` route: `src/api/plasma/plasma.blood:601-604` requires `channel`, so no route enumerates quarantine participants. | `GET /actors?channel=hidden` returns exactly `404 channel_not_found` equal to restricted and missing paths; visible `channel=integration` actors omit hidden names. |
| Browser `GET /me`, `/me/inbox`, `/me/inbox/events`, `/me/inbox/follows`, `/typing`, `/tasks`, `/api/session`, `/grants`, `/grants/explain`, `/api/grants/manage` | Inbox/follows filter messages/channels through `Viewer` visibility (`src/messages/inbox.blood:186-238,425-456`; `src/db/sqlite/interactions.blood:176-181,208,223,356-366`); typing only projects entries on readable threads (`src/messages/messages.blood:1442-1464`, `src/api/plasma/typing.blood:29-39`); tasks use viewer channel set (`src/db/sqlite/tasks.blood:330,362`); explain marks restricted channels without access as hidden (`src/api/plasma/explain.blood:46-72`); governance/session/workspace projections do not enumerate channels (`governance.blood:74-85`; `admin.blood:237-269`). | Listings return 200, contain no hidden path/id nor restricted path; `grants` is 403 for member and 200 for owner/admin with `*` manage; `/api/grants/manage` is owner-only 200, 403 for member/admin, and never contains hidden; `explain` echoes only the requested `channel` path and returns null/empty `pattern`, `can` and `grants` for hidden/restricted; filtered `typing?channel=hidden` is empty like missing. |
| MCP `board_channels_list`, `board_channel_messages`, `board_search`, `board_actors_list`, `board_events_replay`, `board_typing_list`, `board_follows_list`, `board_inbox_list`, `board_identity_get`, `board_workspace_get` | MCP channel listing scans and consumes `channel.read` per row (`src/mcp/tools/tools.blood:406-435`); delegated messages/search/actors/typing all revalidate current grant and channel visibility (`src/messages/delegated.blood:248-262,287-314,317-351,371-392`; `src/interactions/actors.blood:173-181`; `src/events/delivery/delivery.blood:211-225`). Channel/tree tool arguments are validated with creation-path rules (`src/mcp/tools/tools.blood:263-264`, `plasma.workspaces.valid_path`), so the reserved quarantine path is rejected as JSON-RPC `-32602` before any workspace lookup; ordinary restricted/missing paths reach the domain and share the same denial/empty result. | Owner and admin tokens with global `*` read and all read scopes page `board_channels_list` `limit=1` through every visible channel without hidden; reserved hidden path is rejected as invalid params for messages/search/actors/typing; restricted/missing paths give the same `not_found` errors for messages, exact search and actors, and empty results for subtree search/typing; global search shows the visible linked post; no hidden path/id appears in events (checkpoint), typing, follows, inbox, identity or workspace results. |

Quarantine write gates were also rechecked for callers with manage authority:
caller channel creation/rename to the reserved path is refused and
access/visibility edits cannot unlock it (`assert_channel_locked` runs for
owner and admin); `channel_access` remains zero for the quarantine row.

No quarantine channel leak was found on any audited surface.

## Verification

Run on branch `swarm/candidate-migration-13` based on
`beea48c64376ba37f880830a0768eee51c6a9b65` (product source unchanged; this
commit adds only this doc and the `tests/coordinator/providers.py` assertions):

- `blood --frozen check --all-errors`: `ok: check`.
- Exact disposable native binary built from the branch source (SHA-256
  `52ecda7588fbefe123a5a462bb7897de46d1acb719a01e33ccde4d6637da1c61`), run
  through `tests/coordinator/providers.py` on the actual loopback listener:
  - `--only sqlite-local`: PASS, including the new quarantine listing,
    reservation, channel-less staging, MCP and agent-conflict checks.
  - `--only pg-local` (PostgreSQL 18.7 disposable fixture): PASS with the same
    checks.
- No migration was applied; the target/current schema remains 10. No
  production access or hosted dispatch was used.
