# No-schema inbox parity fixes

Reference: pinned upstream `b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478`,
`packages/board/src/server/inbox.ts`, verified hash
`a2b1b9c3b503756de3fa59526248e199c3294ca33bf353be1687c0aa990b1461`.
The pure oracle in `tests/inbox/upstream-oracle.mjs` directly checks the
upstream reason union, manual unsnooze ordering and reader reducers.
`takeIn` handles task news and new `message.posted` events, and skips other
message events instead of delivering edited prose retrospectively.

Product commit `b22bbf8466858fa076692d9d84be9ae90a03c08d` over the verified
V6 recipient gate:

- The ordinary message arrival and explicit-add reason union is normalized
  in upstream order: mention, task, thread, channel, added. Old stored rows
  also render canonically; their next update writes canonical reasons.
- Ending a live snooze manually is an owner action, not new news: it does
  not alter arrival time/order. Elapsed snoozes still use the existing
  deadline projection until the separate durable wake revision. This fix
  does not claim exact wake event or elapsed-snooze version semantics.
- Edits still consume the existing mention permission when needed and
  settle the actual authorized mention relation for current rendering/search.
  They never create passive inbox news, update a historical unread count,
  end a snooze, or auto-follow/rejoin a thread. Re-adding a mention to an
  older post therefore cannot count that old message twice. This intentionally
  changes the old edit-only notification behavior to match upstream. A new
  post with an actual mention still arrives and follows once.

Exact tested native M4 product+fixtures checkout
`5b88fa9d6beff5dcaae0d91554e616d52dae763f` (tree
`ba14bf3a80d60f1c41ca76f2c704b18490c8b537`), Blood 0.0.26:

- `test_inbox_reason_union_manual_unsnooze_and_edit_silence`.
- `test_edit_react_delete_and_task_recovery` (intentional replacement of the
  old edit notification expectation by the actual mention relation + silent
  inbox assertion).
- `test_follow_snooze_and_inbox_actions` (unchanged existing regression).

Actual shipped native bSQLite: 3/3 passed in 31.000 s.
Actual PostgreSQL 18.7 TLS/SCRAM with maintained libpq: 3/3 passed in 44.569 s.
The new test uses two real DCR identities with separate grants, one reader,
one writer, and tests the persisted canonical JSON as well as native MCP
views. It proves unread count, first unread reference and order remain stable
when an existing item is added or an early snooze is ended; quiet edits add
or remove relations without inbox or follow; a later actual post arrives
once, and its edited/re-added mention neither increments nor reorders it.

No new persistence migration, task-proof/CAS modification, production action,
or F0 native event/restart execution. Exact unread arrival edges, committed
causal order, due-snooze wake and dedicated inbox event coalescing remain in
the separate storage plan (`inbox-follow-parity.md`).

Additional actual signed-human B3 fixture validation:
`test_settle_mentions_inbox_and_retry`, shipped native bSQLite, 1/1 passed
in 2.749 s. A human edit that removes and re-adds an originally delivered
mention retains the current mention relation but produces no second inbox
arrival/event/version. The next actual reply still delivers precisely one
arrival. This independently covers the browser-domain author path, in
addition to the two-engine M4 delegated path above.
