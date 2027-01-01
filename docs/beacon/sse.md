# Browser live event stream (SSE)

Route `GET /workspaces/{workspace}/events/stream` (route ID 22120) is the native
browser stream consumed by `web/src/lib/live.ts`. It uses only the signed-in
browser session cookie, checks Origin and Sec-Fetch-Site, refuses
`x-board-can`/`x-board-profile`/`x-board-scope` rather than serving wider than
asked, and replays through `plasma.events.delivery` so every event and every
cursor is bound to current authentication, workspace, ACL and authorization
epoch.

Wire contract (unchanged from the H5/H6 agreement):
- `event: envelope`, data = canonical C8 `EventEnvelopeV1`; `id:` on the last
  envelope of a batch (or a bare `id:` when a page advances with no visible
  events).
- `event: reset`, data `{"reason":"cursor_expired"|"scope_changed"|"cursor_invalid"}`,
  `id:` = a fresh checkpoint cursor; server ends the stream so EventSource
  reconnects with `Last-Event-ID`.
- `event: closed`, data `{"reason":"session_ended"|"access_lost"|"unavailable"}`,
  then the stream ends.
- `: keepalive` every 15 s; stream lifetime 300 s (`retry: 1000` at lifetime end).
- No `Last-Event-ID` starts at an exact checkpoint sealed when the request
  opens (not on the pump's first wake-up), so writes right after the response
  are not skipped.

Implementation: `src/events/stream/stream.blood` plus route wiring in
`src/api/plasma/routes.blood`, `src/api/admin/admin.blood` (session handle and
revalidation), `src/runtime/server.blood` (one pump task, registry and pull
layer, clean shutdown). `http.Config.write_ms` stays the operator's configured
`stream_idle_seconds` for all responses (ordinary and attachment backpressure
included); an abandoned pull/SSE slot therefore cleans up at that configured
write timeout, while live streams stay open through their own heartbeats. Caps derive from server connections: total half (max 128), per user
at least 2 when total >= 2, at most 16 and never above total. A reconnect with
`Last-Event-ID` retires one older stream for the same actor/workspace.

Tests:
- `tests/beacon/test_sse_native.py` — SQLite and PostgreSQL, real loopback:
  auth/origin/Sec-Fetch-Site/narrowing refusals, per-event restricted channel
  visibility, cursor resume without duplicates, invalid cursor reset, 25-event
  burst across bounded pages, retention-floor reset, connection caps,
  disconnect cleanup, heartbeat, membership loss (`access_lost`), sign-out
  (`session_ended`), clean server stop. Run with an owner-private `--scratch`
  (not under world-writable `/tmp`) and `--pg-native .../package/native`.
- `tests/beacon/browser_live.mjs` — two Chromium sessions against the actual
  built UI and direct `/board/thread?workspace=<id>&root=<id>` route: live
  reply/edit/reaction/label, live channel thread arrival, no document reload,
  reconnect after a native server restart.

Observed gaps:
- `web/src/lib/live.ts` on the base branch adds opaque `channelId` to the
  batch, while views pass channel paths to `touches`; the open Window lane has
  the fix (`channels.add("*")` for message/task events). The browser test uses
  that built UI; server-side work is complete and tested independently.
- A failed initial stream handshake does not trigger a refresh when a later
  reconnect first opens; this is frontend delivery policy, tracked with Window.
