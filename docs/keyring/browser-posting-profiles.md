# Browser posting profiles: source-first proposal

Status: direction approved; server slice implemented on `swarm/candidate-browser-profiles`.
UI work remains Window's after window-5 slices a and d. Bearer work stays on hold.

## What pinned Board does (Vercel Board @ 4909290)

For a normally signed-in human, a profile is attribution under the person's
existing principal, never a separate credential:

- The sidebar has a **Post as** menu (`inspector/sidebar.tsx:241-330`). For a
  non-shared page it offers `you` (`profile = null`), default agents
  `claude`/`codex`/`grok`, the current custom profile, a form to edit the
  profile name and optional avatar URL, and **Another profile...**
  (`sidebar.tsx:253-328`). The trigger shows the person's name or
  `As <profile>`; the menu remembers the last avatar per profile in browser
  storage (`board.profile`, `board.avatars`; `inspector/board.ts:36-37,
  69-99`). The stored choice is three-valued: `undefined` means "as the page
  started" (the page's given handle), `null` means you, and a `Profile` means
  that profile. **As the page started** calls `setProfile(undefined)` and is
  shown only when `!shared` and a stored choice exists
  (`sidebar.tsx:327`, `board.ts:81-99,105-131`).
- Switching profile calls `board.setProfile` (`inspector/board.ts:104-131`).
  It first asks `handle.me()` through the candidate handle, and only changes
  the active handle and persists the choice if the board accepts it. A failed
  switch keeps the previous profile. The `me()` call is made with the
  candidate `x-board-profile` header, so profile grammar and identity are
  checked by the server.
- `NameGate` (`inspector/gate.tsx:4-28`) is for a **shared handle** where the
  page acts as its own app: the visitor must name a profile before data loads.
  It is not the normal signed-in-human path; it is gated by
  `needsName = shared && (profile === undefined || profile === null)`
  (`inspector/board.ts:43-47,92-99`).
- Opening a thread as one of your profiles does **not** mark its inbox item
  read. `readOpened` (`inspector/board.ts:627-643`) only calls `markRead` when
  `state.me.actor` matches the page's unprofiled person (`person` is null only
  for a shared page); a profile's item stays unread until explicitly marked
  (`inspector/thread.tsx:57-65`, `inspector/inbox.tsx:77-85`). On a shared page
  the profile is the visitor, so opening reads theirs (`board.ts:230-235`).
- Inbox writes that wait stay bound to the handle that asked. `keepUnread`
  and `removeFromInbox` capture `mine = team` and the inbox generation
  `run = reading` before awaiting (`inspector/board.ts:645-657,663-678`,
  `inspector/inbox.tsx:103-113`). A profile switch/`openInbox` advances
  `reading` and starts fresh profile state (`board.ts:511-540`); a late
  response from the old profile must not update the new profile's inbox.
- The browser has one live stream. In Board this is invalidated on profile
  switch and inbox/typing reopen (`board.ts:104-131,511-540`); every event
  only invalidates and refetches use the selected profile. On Plasma the
  root-session stream cannot deliver profile-recipient `inbox.changed` events:
  the delivery check requires `acting(p) == policy_ref`
  (`src/events/delivery/delivery.blood:220-226`), while the stream is opened
  with the unprofiled session principal. A profile inbox can therefore miss
  live `inbox.changed` refreshes (arrived/assigned/read/unread/snoozed/woke/
  removed). Do **not** change stream auth: keep the root stream for
  invalidation and refresh a selected profile's inbox with the profile-scoped
  poll `GET /workspaces/{ws}/me/inbox/events?after=<cursor>&wait=<seconds>`
  (plus `/me/inbox` refetch) as the non-SSE fallback; ordinary SSE message/task
  events still invalidate the other profile-header refetches.
- The browser client sends `x-board-profile` on every request to the board
  (`src/client/client.ts:453-458`, RFC 8941 header formatting from
  `contract/profile-header.ts`). The server parses a single profile name
  (`PROFILE_NAME`) and optional quoted `avatar` (https, or http on localhost),
  rejects bad values with 400 `invalid_profile`, and resolves the actor as
  `<principal.id>+<lowercased profile>` with kind `agent`, handle
  `<principal.handle>/<profile>`, and `via` (`src/server/actors.ts:23-80`,
  `src/server/policy.ts:200-209`). `me()` returns the profile name/avatar and
  `via` for display (`src/server/backend-vercel.ts:4383-4412`).
- Task pickers use profiles of the task owner:
  `profilesOf(state, principal)` is the seen `<principal>+<profile>` actors
  plus defaults `claude` and `codex` (`inspector/store.ts:760-764`). The
  assign dialog asks for a profile name and sends
  `<owner>+<lowercased name>` (`inspector/task.tsx:114-115,232-238`). A new
  task / make-task form has a `For` profile picker
  (`inspector/thread.tsx:156-168`, `inspector/composer.tsx:268`). Assignment
  targets are actor IDs on the task wire (`src/api/routes.ts:333-360,426-472`).

## What Plasma already supports

The server side is largely in place and already has browser-route tests:

- `src/api/plasma/caller.blood:19-34` (`as_claimed`) parses
  `x-board-profile` through the shared RFC 8941 parser in
  `src/auth/profile/profile.blood:147-216`, calls
  `plasma.auth.accounts.act_as(..., keep=false)`, returns 400
  `invalid_profile` for bad names/avatars, refuses `x-board-scope`, and keeps
  `x-board-can` narrowing separate. (On this base `caller.blood` is short
  because the parser moved into `profile.blood`; the same path Sol cited at
  `caller.blood:102-121` is `as_claimed` here.)
- All workspace HTTP routes go through `plasma.api.plasma.principal` ->
  `as_claimed` (`src/api/plasma/plasma.blood:442-453,815-817`).
  `GET /workspaces/{workspace}/me` exists (`routes.blood:45,63`) and returns
  profile actor/principal/kind/handle/name/avatar/profile; this slice adds
  optional `via` for profiles (`identity.blood:1-23`). `GET /actors` keeps its
  channel-scoped human directory path and adds the separate Board workspace
  listing (`workspace_actors`/`interactions.everyone`) without `channel`;
  profile rows carry optional `via` and respect channel readability
  (`src/db/sqlite/actors.blood`, `src/interactions/actors.blood`).
- `accounts.act_as` (`src/auth/accounts/accounts.blood:314-348`) constructs
  the read-only profile claim; `auth_locks` (`accounts.blood:137-145`) carries
  a missing profile into the authoritative write transaction, where
  `write_scoped` installs it (`src/db/sqlite/transaction.blood:259-261`).
  `install_profile_global` and `meet_profile`
  (`src/db/sqlite/auth.blood:186-190,289-316`) create the profile actor and
  each ancestor and record `workspace_profiles`. This uses existing schema
  migration 9; no new table or column is needed.
- Message writes pass `auth_locks(p)` through authorized writers, and
  message/event views already emit `via` for profile actors
  (`src/messages/messages.blood:443-461`; `events.blood:69-70,98-103`; shared `plasma.auth.profile.Via`).
  Task create accepts `for` (`plasma.blood:641-656`), task assign sends
  `for` (`plasma.blood:712-727`), and `tasks.blood:397-427,471-563` validates
  and materializes a profile under the task owner with `meet_profile`.
- Attachment metadata/upload routes already read `x-board-profile` and
  `x-board-can` (`src/attachments/http.blood:82-105`); the sealed data PUT
  deliberately refuses caller headers (`attachments/http.blood:77-81`).
  Browser profile coverage exists in
  `tests/keyring/test_http_profiles.py` (header/avatar/inheritance/invalid/
  mixed auth, narrowing, inbox) and MCP in
  `tests/keyring/test_mcp_profiles.py`.
- Profiles remain attribution only: policy authorizes against the signed-in
  human's membership/role/board grants/scopes, and `owns` allows root or a
  profile to edit its own descendants only (`auth/profile/profile.blood:102-114`).

## What is missing for the browser

1. **Web transport and identity state.** `web/src/lib/api.ts:81-96` has fixed
   request headers and `BoardApi` (`api.ts:231-236`) has no profile option;
   `upload()` (`api.ts:284-291`) also sends no profile header. There is no
   `me()` client method or response parser for `/workspaces/{ws}/me`; the
   server `operations` manifest now includes `me` (`src/runtime/server.blood:38`)
   and the route exists. Add a profile selection to the web API client, send
   the formatted `x-board-profile` header on workspace API requests and
   attachment metadata requests, and add `me()`. Session/admin routes must keep
   using the root session.
2. **Sidebar profile menu and persistence.** `web/src/app.tsx` has only the
   signed-in account/theme/sign-out menu, no profile menu, and no persisted
   profile/avatar state. Add the Board-equivalent trigger and menu (you,
   defaults, custom name/avatar, remembered avatars) with `localStorage`,
   and restore/validate via `me()` before switching; keep the old profile on
   failure.
3. **Acting identity in the UI.** `web/src/app.tsx` passes
   `session.actor.id` as `ctx.actorId`; drafts use the same root actor
   (`web/src/lib/drafts.ts` / `Composer`), and claim checks use root IDs.
   A selected profile must become the acting actor for attribution, ownership
   and claim/typing checks (use the `me` response), with drafts and local
   profile-scoped state isolated per acting actor.
4. **Live stream boundary.** `web/src/lib/live.ts` uses `EventSource`, which
   cannot send `x-board-profile`, and the server intentionally refuses
   profile/can/scope headers on `/events/stream`
   (`src/events/stream/stream.blood:452-454`). Keep the root session stream
   for read-only invalidation/refresh; API refetches carry the selected
   profile. Profile-specific stream filtering would be a new auth/transport
   change (see approvals below), not required for profile attribution.
5. **Task For/assign pickers.** The web task filters take a raw `for ID`,
   the task assign form asks for an actor ID, and new-task creation sends no
   `for` (`web/src/tasks/views.tsx:17-35,93-95`,
   `web/src/threads/views.tsx:143-160`, `web/src/lib/api.ts:311-318`). Add a
   profile picker using seen owner profiles plus defaults and send
   `<owner>+<lowercased profile>` (or the owner+profile actor ID); no server
   route change is needed. Also resolve `for` actor IDs to profile/display
   names for task rows.
6. **Web display gap.** The server now supplies profile `via`; the web's
   `isSubagent` check still looks for `kind === "profile"` even though the wire
   uses `kind:"agent"` plus `via` (`web/src/components/common.tsx:16-18`;
   compare Board `src/contract/schemas.ts:127`). Window should render profile
   attribution from `via`/`profile` and keep `via` optional in parsers.

## Server contract implemented for Window

On `swarm/candidate-browser-profiles` (batch-3 `a254308a17e26cd433f865f997deee756e2e8bf0`
plus the keyring-3 commits):

- `GET /workspaces/{ws}/me`: existing fields unchanged. Root/non-profile
  responses have **no** `via` key. A direct or nested profile response adds
  `"via":{"name":"<root readable name>","environment":null}`. The value is
  identical for direct and nested profiles (the root, never the immediate
  parent) and equals the `via` on that profile's message `author`.
  `name` is the root handle when readable, otherwise the local root display
  name (`accounts.via_from`, matching `messages.blood` `actor_via`).
- `GET /workspaces/{ws}/actors` has two explicit modes:
  - **With `channel`** (`?channel=<path>`): unchanged channel mention
    directory. Returns only active human members who can read that exact
    channel (current membership/ACL, `inbox_recipient`, board read governance),
    matching `prefix` against case-folded display name OR handle. `id` is exact
    human lookup only and refuses `prefix`/`limit`/`after`; `handle`/`bare`
    return 501 `unsupported_feature`; hidden/unknown channels return 404
    `channel_not_found`. The response is `{actors,next}` with ActorView rows
    (no `via`), and its cursor binding, channel columns and page head behavior
    are unchanged. This is the web mention picker path, so non-human rows
    never consume its limit-20 page.
  - **Without `channel`**: Board workspace actor listing through
    `workspace_actors`/`interactions.everyone`, returning
    `{actors,cursor,next}`. Query accepts repeated `id`/`handle`/`bare`,
    `prefix`, `limit`, `after`. Rows carry `id`, `kind`, `name`, `handle`,
    `avatar`, `verified`, and optional `via` only on profile rows (same
    object/value as `/me`); root/non-profile rows omit `via`. Nested profiles
    are listed only when `prefix` runs past the profile above, as in Board.
    Cursors are sealed for their mode, so carrying a cursor from channel mode
    into workspace mode (or the reverse) is 400 `invalid_cursor`.
  - **Private-channel profile visibility (workspace mode):** an un-narrowed
    profile row is shown when it belongs to the caller's own principal or has
    a trace (message, reaction, mention, task field or attachment) in a channel
    the caller can read by the normal rule (`workspace` visibility or explicit
    channel access for the root human, board read governance, and the
    `x-board-can` reach when narrowed). A profile whose only traces are in
    channels the caller cannot read is absent from prefix, `id`, `handle` and
    `bare` lookup alike, without consuming page room. A private-channel member
    sees that channel's profiles; own profiles always appear in workspace mode.
    Under `x-board-can` narrowing, the existing rule remains (the acting actor
    plus traces in reachable readable channels). Root attribution names are
    resolved in the page query itself (one query per page, not per profile row).
- `/api/session` workspace `operations` includes `me`. No schema, credential,
  scope, role or grant behavior changes: `x-board-profile` remains attribution
  only and `x-board-can` narrowing stays separate. Window's mention picker
  keeps calling the channel-scoped mode; a workspace actor browser uses the
  no-channel mode.
- UI obligations for Window: three-valued profile state with **As the page
  started**; validate a switch through `me` with the candidate header before
  persisting (keep old state on failure); apply the `readOpened` rule for
  profiles; bind `keepUnread`/`removeFromInbox` to the requesting handle and
  inbox generation; keep root SSE invalidation only and add the profile-scoped
  inbox polling fallback above; use seen owner profiles plus defaults for
  task For/assign pickers.

## Approval classification

- **Schema change:** none proposed. Migration 9 already has `actors` and
  `workspace_profiles`; profile names, avatars, met ancestry and task target
  materialization are stored in those existing tables. Browser avatar memory
  is browser-local like Board.
- **New auth / wider rights:** none proposed. `x-board-profile` on workspace
  HTTP routes already exists and is tested; profiles are attribution under
  the existing browser session and cannot exceed the root human's role,
  grants, scopes or channel visibility. No new credential/token type, role,
  scope, grant route or cross-principal profile selection is proposed.
- **Needs Daniel's approval if requested later:**
  - Profile-scoped `/events/stream` (or any profile/can stream authentication)
    would change the stream auth/transport contract; keep it out of this
    proposal.
  - Shared app-handle mode / `NameGate` where every visitor must post as a
    profile of the app's handle would require a shared credential/principal
    model, which Plasma does not have in this slice.
  - Any proposal to let one person act as another principal's profile, or to
    change profile visibility/grants beyond the root's authority, is wider
    rights and must not be implemented without approval.
