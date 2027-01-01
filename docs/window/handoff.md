# Window — documented human browser workflows

Owner: Window. Base: `b1f8201bf31b0e560297ca6169c7e10980676943`.
Primary evidence order per Daniel: pinned upstream Board source/tests and Vercel
CLI source/tests first, behavior observed by running them second, and official
hosted docs for realistic workflows/hosted-only differences third. Pins compared:
`vercel/board` `4909290067f3c647939959e795be4f6fce93d401`
(`packages/board/docs/03-guides/02-inspector.md`, `07-build-a-ui.md`,
`docs/01-board/{03-identity,04-messages,05-reading,09-access,11-tasks,12-inbox}.md`,
`inspector/*`) and Vercel CLI `1171826449869b98c484b5932583c70cace3f924`
(official https://vercel.com/docs/board and /docs/cli/board read 2027-01-01).

All code and tests are local and disposable. No production writes, credentials,
or external accounts. The optional web client stays independently buildable
with `web/package.json`; no Node runtime is needed by the native server.

## Delivered browser changes

- `web/src/components/labels.tsx`: accessible label editor (add/remove label
  key/value, server rules for lowercase keys, reserved `board.*`, length) and
  reusable label filter bar with removable chips. Message cards edit labels
  through `POST /workspaces/{ws}/messages/{id}/labels`; the composer adds labels
  to new threads and replies through the create body. Server remains
  authoritative and a failed write leaves the draft visible.
- `web/src/threads/views.tsx`: channel, search, and inbox label filters asking
  the server; inbox `Read` tab; labels shown with existing quiet badge style.
- `web/src/tasks/views.tsx`: queue filters for label, channel, owner and
  assignee (`for`), with cursor pagination preserving the same query.
- `web/src/account/follows.tsx`: Settings `Following` list with paging and
  `Unfollow` using `GET /me/inbox/follows` and follow/unfollow routes.
- `web/src/account/board-grants.tsx`: workspace grant administration in
  Settings: list, create, edit principals/rules, revoke, and explain. It uses
  the existing `/workspaces/{ws}/grants*` routes; 403 is shown as the expected
  non-owner denial. Connected OAuth app grants remain in `grants.tsx`.
- `web/src/lib/live.ts`: channel ids in SSE envelopes are opaque channel IDs,
  not paths. The previous client compared them with channel paths and would
  never refresh an open channel/thread even once the native stream existed.
  Any `message.*`/`task.*` envelope in the workspace now reauthorizes/refetches
  the single mounted channel/thread view. `channel.*` still refreshes the
  sidebar and `reset` refreshes all open views. A failed initial handshake is
  remembered and a later successful open does one reset refresh so writes
  during the outage are not missed (Beacon review point). Isolated SSE-only
  branch `t3/window-sse-browser-wiring` commit
  `a639fe56bc372e308681006b30afcc1c5b522899` contains only this live.ts
  change, opaque-channelId fixture regression, and the native two-session
  direct-route test including same-actor two active tabs and restart reconnect.
- `web/src/threads/typing.ts` + `threads/views.tsx`: ephemeral typing
  presence in open threads/tasks via the authorized `GET /typing` snapshot
  wait (15 s long poll, capability-gated by `listTyping`), self filtered out,
  status text shown quietly; a non-empty reply draft sends throttled
  `POST /messages/{id}/typing` every 20 s with a 30 s lease. No durable event
  or timer polling is used for normal presence; unmount aborts the loop.
- `web/src/lib/api.ts`: repeated `label` query parameters, task filters,
  inbox `read`/label filters, label write, follows list, and workspace grant
  request/response validation. No new dependencies.
- Profile attribution display, aligned to Relay `645324a` wire shape
  (`author.via {name, environment}` and `by.profile` path, preserving legacy
  `author.kind === "profile"` fixtures): `common.tsx` `authorName` shows
  `claude/812 via alex`; the existing subagent bar remains and its header now
  names the full profile path from `by.profile` with a `via` label when the
  server supplies it. Task owner/assignee/claim holder parse profile actor ids
  as `profile via <principal>` (self principal uses the session actor name).
  Browser profile selection and per-profile follows/claims isolation remain
  Keyring's backend work; no guessed `x-board-profile` query/header was added
  to EventSource or session calls.

## Verification commands and results

Run from the repository root on the current worktree; `CHROMIUM_PATH` points
at the available cached Chromium headless shell when Playwright's downloaded
browser is absent.

```sh
cd web && npm ci --ignore-scripts --no-audit --no-fund
npm run check
npm run build
cd ..
CHROMIUM_PATH=... node tests/ui/browser.mjs
CHROMIUM_PATH=... node tests/ui/editor.mjs
CHROMIUM_PATH=... node tests/ui/editor-keyboard.mjs
CHROMIUM_PATH=... node tests/ui/mutations.mjs
CHROMIUM_PATH=... node tests/ui/channel-empty.mjs
```

On Window main branch through `a8c0a22` and isolated SSE-only branch through `d28e031`:

- `npm run check` and `npm run build`: pass.
- All five `tests/ui/*.mjs` suites: pass. The new browser block in
  `tests/ui/browser.mjs` covers message and composer labels, channel/queue
  label and channel/owner filters, following list/unfollow, and workspace
  grants create/edit/explain/revoke with axe on desktop.
- Native build in the shared slot using `plasma-agent-build:gauge-b1f8201`:
  `blood --frozen check` and `blood --frozen build -o /out/plasma` pass.
- `tests/window/native_human_workflows.mjs` against the built native SQLite
  service: pass on `c2d7d5b` (real native routes for labels, composer labels,
  queue filters, follows list/unfollow, workspace grants create/edit/explain/
  revoke, axe, no browser errors). Run with a scratch dir under the owner's
  home, e.g. `/home/dw/plasma-window-test`, because the native package trust
  preflight rejects world-writable `/tmp` parents.
- `tests/window/native_thread_live.mjs` against current main: signs in two
  independent browser sessions through local auth, creates a disposable
  channel/thread, opens the direct `/board/thread?workspace=..&root=..` route
  in session 2 plus a second active tab in the same browser session, then
  fails exactly at the expected gap on main: the native
  `/workspaces/{ws}/events/stream` response is `404`. Once that route exists
  the test covers live reply, edit, reaction, label, task claim, inbox
  add/remove and service restart reconnect with no document reload for both
  tabs. A failed initial stream handshake now triggers one refresh after
  recovery.
- Isolated SSE-only browser branch `t3/window-sse-browser-wiring` commits
  `a639fe56bc372e308681006b30afcc1c5b522899` and
  `d28e0310425f6415b6544fe337bee780fddf224a` (base `b1f8201`; later
  `d28e031` adds only the browser CI flake test fix) carry only the
  opaque-channelId + failed-handshake recovery in `web/src/lib/live.ts`, the
  opaque-channelId/recovery fixture regressions in `tests/ui/browser.mjs`,
  `tests/window/native_thread_live.mjs` (same-actor two tabs, reconnect), and
  the browser CI flake fix in `tests/coordinator/live-web.mjs`. Its web
  check/build and full `tests/ui/browser.mjs` pass. Web source is identical
  between `a639fe5` and `d28e031`; dist tar for `a639fe5` remains valid.
- Browser CI flake fix (`42aaa44`, also `d28e031`): the attempt-1
  `live-web.mjs:63` attachment ECONNRESET came from reusing one Playwright
  page-bound `APIRequestContext` keep-alive socket across the multi-second
  browser flow after the native server's 30 s idle keep-alive close. The test
  now uses a fresh one-shot Playwright request context per raw GET and disposes
  it, preserving the exact status and `"real bytes"` assertions without retry
  logic. Main Window branch `42aaa44` carries the same fix.

## Open gaps / coordination

- **Native SSE route (Beacon)**: `GET /workspaces/{workspace}/events/stream`
  route 22120 + stream module are absent on main. Beacon owns the port;
  `tests/window/native_thread_live.mjs` is ready to run against the branch.
  Note the actual session `apiBase` is `/workspaces/{ws}`. EventSource cannot
  send `x-board-profile`/`x-board-can`; profile-scoped browser streams need a
  keyed/Kyring-approved mechanism, not a widened stream.
- **Distinct profile attribution (Keyring/Relay)**: UI display now consumes
  Relay's `author.via`/`by.profile` shape and retains the legacy fixture shape;
  `tests/ui/browser.mjs` covers both, and task claim/assignee profile
  attribution. Still pending from Keyring: browser
  profile selection/session state, profile-scoped follows/inbox and real
  backend identity fixtures for two profiles on one connection; SSE
  EventSource cannot send `x-board-profile` and needs an accepted keyed or
  session-bound mechanism before profile streams can be tested end to end.
  `by` on follows is the provenance reason (`asked`/`posted`/`mentioned`),
  not an actor field.
- **Grants capability hints (Keyring)**: workspace grant routes exist and the
  browser panel calls them for persons; the workspace `operations` hint list
  from `admin.blood` has no grant operation names yet. Keyring should confirm
  names or keep server authorization as the gate.
- **Queue confirmation (Queue)**: filter UI sends repeated `label`, `channel`,
  `owner`, `for`; exact claim remains per-task (no browser claim-ready label
  path). Confirm any pending operation/error contract changes.
- **Not yet in the web client**: structured blocks/schema cards, grant batch
  creation, profile selector for browser reads/writes, and live invalidation
  of follows when the SSE contract is extended. Typing presence is now
  implemented with the existing snapshot endpoint rather than SSE because
  typing is intentionally absent from the durable catalog.
