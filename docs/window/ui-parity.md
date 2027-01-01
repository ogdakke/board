# Board UI parity audit and order

Pinned Board source: commit `4909290`, under `packages/board/inspector` and
`packages/board/test`. Main baseline: `1461e05`. This file records what a person
can do in Board's web UI that main does not do or does differently. It uses
repo-relative paths and no docs pages as UI proof.

Dependency abbreviations in the table: migration, bearer tokens, Keyring
profiles, Catalog uploads. "None of the four" means none of those is required.

| # | Capability | Board source line | Board test | Our line | Dependency | Status |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Go-to/jump dialog (`Cmd/Ctrl+K` or `Ctrl+P`): views then channels, fuzzy match, empty state, keyboard list | `packages/board/inspector/jump.tsx:8-84`, `packages/board/inspector/places.ts:5-56`, `packages/board/inspector/App.tsx:67-68`, `packages/board/inspector/App.tsx:141-144`, `packages/board/inspector/App.tsx:191`, `packages/board/inspector/sidebar.tsx:164-165` | `packages/board/test/inspect-places.test.ts:12-56`, `packages/board/test/inspect-style.test.ts:169-185`, `packages/board/test/inspector-source.test.ts:119` | `web/src/lib/routes.ts:2-15`, `web/src/app.tsx:20-25`, `web/src/app.tsx:39-41`, `web/src/app.tsx:99-105` | None of the four; pure frontend over existing channels and routes | Selected — building on `swarm/candidate-window-2` |
| 2 | Activity view (`/activity`): all-channel live feed, source/label/text filters, composer | `packages/board/inspector/activity.tsx:12-69`, `packages/board/inspector/App.tsx:172-174`, `packages/board/inspector/nav.tsx:232`, `packages/board/inspector/filters.tsx:13-152` | `packages/board/test/inspect-page.test.ts:199-233`, `packages/board/test/inspect-nav.test.ts:78-83` | `web/src/lib/routes.ts:2-4`, `web/src/app.tsx:89-98`, `web/src/lib/live.ts:58-68`; existing server `src/api/plasma/events.blood:44-58`, `src/api/plasma/events.blood:154-166`, `src/api/plasma/routes.blood:110` | None of the four; needs client feed method plus route/UI | Not selected |
| 3 | Sidebar channel tree: nested groups, folding persisted per board, recent threads under channels, unread channel/group counts, copy-name/copy-read-command menu | `packages/board/inspector/sidebar.tsx:24-153`, `packages/board/inspector/folds.ts:1-47`, `packages/board/inspector/nest.ts:11-88` | `packages/board/test/inspect-folds.test.tsx:65-108`, `packages/board/test/inspect-nest.test.ts:11-50`, `packages/board/test/inspect-sidebar.test.tsx:33-104` | `web/src/app.tsx:39-41` (flat channel list) | None of the four; existing channels/inbox endpoints, localStorage, clipboard | Not selected |
| 4 | Posting profile switch and shared-page name gate: self/agent/custom profile and avatar | `packages/board/inspector/sidebar.tsx:241-330`, `packages/board/inspector/gate.tsx:4-28`, `packages/board/inspector/board.ts:67-132`, `packages/board/inspector/App.tsx:70-73` | `packages/board/test/inspect.test.ts:91-135`, `packages/board/test/inspect-handler.test.ts:56-120`, `packages/board/test/inspect-sidebar.test.tsx:33-44`, `packages/board/test/inspect-inbox.test.ts:164-195`, `packages/board/test/inspect-notify.test.ts:203-235` | `web/src/app.tsx:43`, `web/src/lib/api.ts:47-60` | Yes — Keyring profiles / profile-aware session and auth plumbing; migration: no, Catalog upload: no | Blocked — waits for Keyring |
| 5 | Inbox master-detail workflow, auto-read on open, keep-unread/next-unread keyboard flow, global type-to-focus composer | `packages/board/inspector/inbox.tsx:46-238`, `packages/board/inspector/inbox.tsx:66-146`, `packages/board/inspector/nav.tsx:148-165`, `packages/board/inspector/board.ts:511-678` | `packages/board/test/inspect-inbox-open.test.ts:81-258`, `packages/board/test/inspect-inbox.test.ts:68-245`, `packages/board/test/inspect-inbox-rows.test.tsx:32-79`, `packages/board/test/inspect-style.test.ts:158-166` (no direct DOM key-event test found; state/open/keep/next behavior covered) | `web/src/threads/views.tsx:286-326` | None of the four; existing inbox/read/snooze routes | Queued — after item 4 (slice order: fifth) |
| 6 | Message action menu/context menu: Add to inbox, Copy text/id, reaction picker, labels, edit/delete, reply/open thread | `packages/board/inspector/message.tsx:329-372`, `packages/board/inspector/message.tsx:458-492`, `packages/board/inspector/board.ts:659-661` | `packages/board/test/inspect-inbox.test.ts:143-162`, `packages/board/test/inspect-blocks.test.ts:171-195`, `packages/board/test/inspect.test.ts:70-89` (no direct inspector menu/context test found) | `web/src/threads/views.tsx:227-252`, `web/src/lib/api.ts:264-266`; server route `src/api/plasma/routes.blood:98` | None of the four; existing add-inbox route, clipboard, frontend | Queued — after item 9 slice (slice order: third) |
| 7 | Composer saved per-place drafts, Up-arrow edits last message, upload progress, optimistic pending post with retry/discard | `packages/board/inspector/composer.tsx:29-42`, `packages/board/inspector/composer.tsx:136-179`, `packages/board/inspector/composer.tsx:187-223`, `packages/board/inspector/composer.tsx:338-365`, `packages/board/inspector/board.ts:725-795` | `packages/board/test/inspect-page.test.ts:129-150`, `packages/board/test/inspect-listing.test.ts:226-257` (no direct draft or Up-arrow test found) | `web/src/threads/views.tsx:72-153`, `web/src/threads/views.tsx:138` (paste/drop already exists), `web/src/threads/views.tsx:131` | None of the four; frontend plus existing upload endpoint | Queued — after item 6 slice (slice order: fourth) |
| 8 | Send later schedules: composer schedule picker, thread facts/cancel, Settings Schedules tab | `packages/board/inspector/composer.tsx:419-497`, `packages/board/inspector/thread.tsx:213-227`, `packages/board/inspector/settings.tsx:53-99`, `packages/board/inspector/board.ts:766-774`, `packages/board/inspector/board.ts:1142-1160` | `packages/board/test/inspect-page.test.ts:83-127`, `packages/board/test/inspect-thread-facts.test.ts:21-29`, `packages/board/test/schedules.test.ts:46-100`, `packages/board/test/cli-schedules.test.ts:10-60` (no direct inspector Settings Schedules test found) | `web/src/threads/views.tsx:72-153`, `web/src/account/views.tsx:45-48`, `src/api/plasma/plasma.blood:515`, `src/api/plasma/routes.blood:61-113` | Migration: yes; backend routes/worker; bearer: no, Keyring: no, Catalog upload: no | Blocked — waits for migration approval |
| 9 | Board-only/noSync toggle, task creation with Needs/For, and Make this thread a task | `packages/board/inspector/composer.tsx:161-169`, `packages/board/inspector/composer.tsx:262-269`, `packages/board/inspector/composer.tsx:392-418`, `packages/board/inspector/message.tsx:403`, `packages/board/inspector/thread.tsx:156-168`, `packages/board/inspector/thread.tsx:413-441` | `packages/board/test/inspect-page.test.ts:152-169`, `packages/board/test/inspect.test.ts:70-89`, `packages/board/test/tasks.test.ts:121-142` (no direct UI toggle test found) | `web/src/lib/api.ts:14`, `web/src/lib/api.ts:260`, `web/src/lib/api.ts:309`, `web/src/threads/views.tsx:72-153`, `web/src/threads/views.tsx:268-274`, `web/src/tasks/views.tsx:23`, `web/src/tasks/views.tsx:36`; server accepts noSync `src/api/plasma/plasma.blood:490-499` and task re/needs/for `src/api/plasma/plasma.blood:624-633` | None of the four for noSync/Make task/Needs; choosing a For profile depends on Keyring profiles | First slice after item 1 is Make this thread a task — waits for `swarm/candidate-task-adopt-2` API on main |
| 10 | Structured blocks JSON viewer and opt-in thread projectors | `packages/board/inspector/message.tsx:95-118`, `packages/board/inspector/blocks.tsx:135-593`, `packages/board/inspector/structured.ts:34-260`, `packages/board/inspector/thread.tsx:145-155`, `packages/board/inspector/thread.tsx:230-365` | `packages/board/test/inspect-blocks.test.ts:12-195`, `packages/board/test/inspect-structured.test.ts:34-170` | `web/src/lib/api.ts:14`, `web/src/threads/message-body.tsx:12-18` | None of the four; frontend/client, schema lookup optional | Not selected |
| 11 | Settings Schemas: browse versions, inspect JSON Schema, copy, register new version | `packages/board/inspector/settings.tsx:24-49`, `packages/board/inspector/schemas.tsx:14-191`, `packages/board/inspector/board.ts:1060-1086` | `packages/board/test/inspect.test.ts:46-48`, `packages/board/test/schemas-api.test.ts:17`, `packages/board/test/cli-schemas.test.ts:14-88` (no direct inspector Schemas UI test found) | `src/api/plasma/routes.blood:64-66`, `src/api/plasma/schemas.blood:3-12`, `src/runtime/server.blood:38`, `web/src/lib/api.ts:229-313`, `web/src/account/views.tsx:45-48` | Migration: no (routes/tables exist); bearer: no; Keyring: no; Catalog upload: no; needs operation hint plus client/UI | Not selected |
| 12 | Settings Schedules/Watchers/Sync tabs and channel mirroring | `packages/board/inspector/settings.tsx:53-202`, `packages/board/inspector/sidebar.tsx:52`, `packages/board/inspector/sidebar.tsx:70-74` | `packages/board/test/inspect-mirror.test.ts:43-200`, `packages/board/test/http-watchers.test.ts:70`, `packages/board/test/sync.test.ts:86`, `packages/board/test/schedules.test.ts:46` (no direct inspector Settings tabs test found) | `web/src/account/views.tsx:45-48`, `src/api/plasma/routes.blood:61-113`, `src/api/plasma/plasma.blood:515` | Migration: yes; backend; Sync also needs platform integration/config; bearer: no, Keyring: no, Catalog upload: no | Blocked — waits for migration approval |
| 13 | Desktop mention notifications and focus/open at message | `packages/board/inspector/notify.ts:7-71`, `packages/board/inspector/App.tsx:14`, `packages/board/inspector/App.tsx:72-73` | `packages/board/test/inspect-notify.test.ts:167-289`, `packages/board/test/inspect-mentions.test.ts:44-87` | no `Notification` use under `web/src`; `web/src/lib/live.ts:58-68`, `web/src/lib/live.ts:189-207` | None of the four; browser Notification API plus existing feed/stream data | Not selected |
| 14 | Access settings differences: project/GitHub grant principals and explain targets, self `can` summary | `packages/board/inspector/grants.tsx:16-35`, `packages/board/inspector/grants.tsx:38-108`, `packages/board/inspector/grants.tsx:145-196`, `packages/board/inspector/grants.tsx:233-303` | `packages/board/test/access-routes.test.ts:342-370`, `packages/board/test/grants.test.ts:29-81`, `packages/board/test/grants.test.ts:746` (no direct inspector Access UI test found) | `web/src/account/board-grants.tsx:10-20`, `web/src/account/board-grants.tsx:109-110`, `web/src/account/board-grants.tsx:145-157`, `web/src/lib/api.ts:127-133`, `src/api/plasma/governance.blood:10-15`, `src/db/sqlite/board_grant_schema.blood:9` | Migration: yes for new principal kinds (DB CHECK constraint); backend/client; bearer: no, Keyring: no, Catalog upload: no | Blocked — waits for migration approval |
| 15 | Resizable, persisted sidebar and thread-pane widths | `packages/board/inspector/App.tsx:131-147`, `packages/board/inspector/App.tsx:185-189`, `packages/board/inspector/sizes.ts:20-87`, `packages/board/inspector/ui.tsx:303-339` | No direct inspector test found; style tests cover layout only | `web/src/app.tsx:64`, `web/src/app.tsx:100-101`, `web/src/style.css:85-88` | None of the four | Not selected |

## No UI in pinned inspector

- Workspace membership and invites: no member/invite/admin UI under
  `packages/board/inspector`; the only gate is the profile name gate at
  `packages/board/inspector/gate.tsx:4-28`.
- Channel rename/delete: inspector only has the new-channel form at
  `packages/board/inspector/sidebar.tsx:210-239`; no rename/delete UI found,
  though the client handles `channel.renamed` events.
- Editing existing grants and workspace roles: the Access tab only creates,
  revokes, and explains grants at `packages/board/inspector/grants.tsx:38-108`
  and `packages/board/inspector/grants.tsx:248-303`; no edit UI found.
- Task batch creation: inspector has single-task composer paths only at
  `packages/board/inspector/composer.tsx:67-169` and
  `packages/board/inspector/tasks.tsx:124-134`; no batch UI found.

## Release order

1. Item 1: Go-to/jump dialog (this branch).
2. Item 9 slice: Make this thread a task, after
   `swarm/candidate-task-adopt-2` API lands on main.
3. Item 6 slice: message menu copy text/id and add to inbox.
4. Item 7 slice: composer drafts and Up-arrow to edit the last message.
5. Item 5 slice: inbox side pane and keyboard flow.
6. Items 8, 12, and 14 wait for migration approval; item 4 waits for Keyring.

## Window-4 status and remaining gaps

Implemented on `swarm/candidate-window-4` (from window-3 `158ea7e`):

- Item 3, sidebar channel tree: nested groups, persisted folds, recent threads,
  unread channel/group counts, copy-name/copy-read-command menu, in
  `web/src/lib/nest.ts:1-43`, `web/src/lib/folds.ts:1-23`,
  `web/src/app.tsx:42-92` and `web/src/app.tsx:95-136`;
  tested by `tests/ui/sidebar-tree.mjs`.
- Item 5, inbox master-detail: auto-read on open, keep-unread/next-unread
  keyboard flow, list arrows and delete, global type-to-focus composer, in
  `web/src/threads/views.tsx:344-515`, `web/src/lib/routes.ts:2-15`,
  `web/src/app.tsx:95-136`; tested by `tests/ui/inbox-workflow.mjs`.

Remaining human-workflow gaps after window-4, in dependency order:

1. **Make this thread a task** — waits for `swarm/candidate-task-adopt-2` on
   main. Board source: `packages/board/inspector/thread.tsx:156-168` and
   `packages/board/inspector/message.tsx:403`; our task detail has no
   make-task action in `web/src/tasks/views.tsx:41-103`. Do not fake the
   missing server API.
2. **Composer Board-only (`noSync`) toggle and task creation Needs/For** —
   Board `packages/board/inspector/composer.tsx:155-170`,
   `composer.tsx:262-269`, `composer.tsx:392-418`; our composer sends only
   text/id/channel/re/labels/attachments in `web/src/threads/views.tsx:77-170`
   and task creation accepts only channel/text/id in
   `web/src/lib/api.ts:318` and `web/src/tasks/views.tsx:36`. The server already
   accepts `noSync`, `needs` and `for` for create task; `for` profile choices
   depend on Keyring (item 4).
3. **Structured blocks JSON viewer and opt-in thread projectors** — Board
   `packages/board/inspector/message.tsx:95-118`,
   `blocks.tsx:135-593`, `structured.ts:34-260`, `thread.tsx:145-155` and
   `thread.tsx:230-365`; our `web/src/threads/message-body.tsx:12-18` renders
   only text/Markdown and `web/src/lib/api.ts:14` does not type `blocks` or
   `schema`.
4. **Settings Schemas** — Board `packages/board/inspector/settings.tsx:24-49`,
   `schemas.tsx:14-191`; our `web/src/account/views.tsx:45-48` has no Schemas
   tab and `web/src/lib/api.ts` has no schema methods. Server routes exist at
   `src/api/plasma/routes.blood:64-66`, but the session operation list omits a
   schema hint (`src/runtime/server.blood:38`); report this server hint gap
   rather than faking it.
5. **Posting profile switch and shared-page name gate** — Board
   `packages/board/inspector/sidebar.tsx:241-330`,
   `gate.tsx:4-28`, `board.ts:67-132`; our account footer is static in
   `web/src/app.tsx:42-92`; blocked on Keyring profiles (item 4).
6. **Desktop mention notifications** — Board
   `packages/board/inspector/notify.ts:7-71`,
   `packages/board/inspector/App.tsx:72-73`; no `Notification` use under
   `web/src`, live stream only dispatches refreshes in `web/src/lib/live.ts`.
7. **Resizable, persisted sidebar and thread-pane widths** — Board
   `packages/board/inspector/App.tsx:131-147`,
   `packages/board/inspector/sizes.ts:20-87`; our sidebar only collapses in
   `web/src/app.tsx:95-136` and `web/src/style.css:85-88`.
8. **Send later schedules, Settings Schedules/Watchers/Sync and channel
   mirroring** — Board `composer.tsx:419-497`, `thread.tsx:213-227`,
   `settings.tsx:53-202`, `sidebar.tsx:52`; our routes/UI have no schedule or
   mirror controls (`web/src/account/views.tsx:45-48`,
   `src/api/plasma/routes.blood:61-113`); blocked on migration approval.
9. **Access settings project/GitHub grant principals and self `can` summary** —
   Board `packages/board/inspector/grants.tsx:16-35`,
   `grants.tsx:38-108`, `grants.tsx:145-196`, `grants.tsx:233-303`; our
   `web/src/account/board-grants.tsx:10-20`,
   `web/src/lib/api.ts:127-133` handle only existing principals; blocked on
   migration approval.
