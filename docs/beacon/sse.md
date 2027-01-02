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


## Board-compatible SSE on `/events` and `/me/inbox/events`

`GET /workspaces/{workspace}/events` and
`GET /workspaces/{workspace}/me/inbox/events` speak Board's SSE only when
`Accept` contains `text/event-stream`. Other requests keep the existing JSON
long-poll and reply shapes. `/events/stream` above is unchanged and remains
the browser UI's live stream.

- First page before headers: authentication, query, Last-Event-ID and cursor
  errors answer as ordinary JSON. With `last`, the first page is that newest
  page (then follows from its cursor); otherwise the first read does not wait.
  A malformed `Last-Event-ID` (empty or over 128 characters) is ignored; a
  Ref-shaped header is used as `after` only when the query has no `after` and
  clears `last`. A malformed query `after` still errors.
- Frames: `: connected\n\n`; each event as `id: <event cursor>\nevent: board|inbox\ndata: <event JSON>\n\n`;
  a bare `id: <page cursor>\n\n` exactly when the page cursor differs from the
  last event's cursor in that page (or from the previous page's cursor when no
  event showed; the first page has no previous cursor, so an empty first page
  always sends its bare id); `: ping\n\n` every 15 s. The stream closes after
  280 s by default (`BOARD_STREAM_MAX_SECONDS`, 1..3600, Board's
  `streamMaxMs`), with no terminal frame.
- Headers: `content-type: text/event-stream`, `cache-control: no-cache, no-transform`,
  and `x-accel-buffering: no`. The pinned native HTTP transport writes
  `connection: close` for pull streams (it rejects keep-alive framing for
  `Outcome.Pull`), so the status wire header is not Board's
  `connection: keep-alive`; all other status headers match.
- Each later page revalidates the browser session, claims and profile before
  emitting. While idle, the 500 ms recheck (`RECHECK_NS`, half the live
  stream's 1 s `CHECK_NS`) is one autocommit SQL probe (`stream_session`) that
  checks the browser session, actor, user, active membership, event head,
  retention floor and workspace/global authorization epochs without opening a
  writer transaction, extending the session clock or scanning a page. A page
  is read only when the head or floor moved, an authorization epoch changed, a
  wait expired, an inbox snooze became due (one extra autocommit probe for
  inbox streams), or the session is within five minutes of its idle margin;
  that last case performs the full browser revalidation to extend idle expiry
  as before. Revocation, expiry or removed membership closes an idle stream
  within about one second; a held read that wakes rechecks before its page.
  Denied channels still advance the cursor without exposing events, and a
  channel made private or narrowed `x-board-can` clips on the moved read
  within the same bound. The pump naps 100 ms, schedules an idle recheck 500 ms
  after the last probe, and uses the 250 ms tick after a delivered page.
- Separate pool: 8 streams total, 4 per principal (signed-in user), so these
  routes cannot starve `/events/stream`. Within the native connection budget
  (16 ordinary + 16 `/events/stream` + 8 new SSE + 8 headroom = 48), the
  worst case is 16 + 16 + 8 + 8 remaining headroom = 48. Slots release on
  client close, deadline, write error and revocation. Over-cap answers 503
  `rate_limited` with `Retry-After: 1` before any stream bytes, because Board
  clients retry 5xx but stop for good on 4xx.
- Browser session cookie only today (no bearer acceptance is added or
  prepared). Board's CLI/SDK send bearer tokens and therefore cannot use these
  routes yet; these routes are **not client-level parity** until Keyring bearer
  approval and server bearer support land.
- Idle cost measured with 8 `/events` streams (4 owner + 4 member) at the
  current head and no writes, 10 s window after 1 s warm-up. Queries are SQL
  statements counted by a `sql.QueryBudget` measurement build (excluding
  `BEGIN`/`COMMIT`); CPU is official-binary process CPU over four 10 s trials
  (mean, range). Before is `020502e08b6f45905da23f5748c8871a30b06a62`
  (`1e9b57bd…`), after is this branch (`1b812d07…`):

  | Backend | SQL statements/s before -> after | CPU ms / 10 s before -> after |
  | --- | --- | --- |
  | SQLite | 470.8 -> 15.2 (58.8 -> 1.9 per stream/s) | 647.5 (610–730) -> 292.5 (230–360) |
  | PostgreSQL | 460.8 -> 13.6 (57.6 -> 1.7 per stream/s) | 837.5 (660–940) -> 650.0 (610–700) |

  The remaining idle work is the 500 ms single-row probe (plus one inbox due
  probe for inbox streams), with no page scan or writer transaction. The
  pinned Board client retry/receive test remains green.
- Tests: `tests/beacon/test_events_sse_native.py` (SQLite/PostgreSQL: headers,
  frames, filters, `last`, resume, malformed header/query, hidden channel,
  revoke/narrow during held read, idle membership removal, channel made
  private, narrowed `x-board-can`, burst across head moves, inbox snooze expiry
  wake, idle session refresh, pool fill with live `/events/stream` and
  ordinary request, real pinned Board client 503 retry/receive,
  deadline/client-close/write-error slot release), `test_events_sse_ping_native.py`
  (`: connected` flushes before the first event; `: ping` around 15 s),
  `test_events_sse_capacity.py` (8 SSE + 16 web idle streams: RSS, CPU, DB
  connections/fds with no DB connection or transaction held per waiting
  stream, ordinary GET/write latency, health while full), and
  `test_events_sse_differential.py` (scripted frames versus pinned Board with
  `streamMaxMs`, SQLite/PostgreSQL; the pinned hash lists every classified
  non-SSE-framing difference and rejects stale or new entries: author.id
  presence, store-local revision/version counters, and `connection: close`).
  The differential permits normalizing only cursors, opaque ids, times and
  fixture names, and asserts no null-vs-absent difference remains.
