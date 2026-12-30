# Task inbox news: independently verified correction

Pinned upstream `b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478`,
`packages/board/src/server/inbox.ts`, task arrival and `readiedItThemselves`
branches. Task notification correction is separate from task lease/event
contract changes and from any inbox schema migration.

The exact current assignee receives `assigned` when another actor creates
or assigns a task to them. Assigning one's own task to one's exact actor is
not news. A real dependency-ready transition reaches the assignee and the
thread/channel followers; reasons are canonical and coalesced once per
reader. A direct needs/unblock change by its own actor is silent only to
that changing actor. Completion of a *different* prerequisite is a genuine
arrival even to its completing actor, if they follow or are assigned the
dependent. No task badge counts as an unread message. Unassign, completion,
failure or cancellation does not erase previously delivered news on behalf
of the reader. A reader explicitly marks their own item read. No fallback
recipient merely because of task authorship, and no fabricated notification
from claim release, expiry, reopen or removal of all needs.

Plasma's existing task event stream still has additional `task.ready`
records on some transitions (e.g. reopen). This patch does **not** change
that domain/event contract, task-state writes, lease generation, CAS,
clock floor, proof binding or F0 runtime. It suppresses only inbox badge
synthesis from those extra ready records. Existing historical captures
may therefore contain additional legacy inbox projection events; they remain
immutable. A complete upstream task event snapshot comparison is separate.
Task-only news still lacks the separate durable arrival position required for
exact partial read-through; see `inbox-follow-parity.md` storage design.

Actual tested product+fixtures revision
`19b71e0d952a9cc1ce99c9e08555f13d82fb247c` (tree
`61d6e13571658761c5ed11e5882862a1362d3b62`), product delta
`269ee1746fa8203229cf1f3d8c018d6db992f291` over independent V6 recipient
policy gate. Native Blood 0.0.26 M4 fixture cases:

- `test_task_inbox_exact_assignee_follower_and_historical_news`.
- `test_coordinate_graph` (existing graph and task action test, corrected
  expectation that self-assignment is silence rather than unread news).

Results: shipped native bSQLite 2/2 (16.760 s), actual PostgreSQL 18.7
TLS/SCRAM with maintained libpq 2/2 (21.734 s). The focused test uses a
signed synthetic human and two distinct DCR agents, real grants and tool
calls; includes self-assignment silence, an actual own completion that turns
another task ready, exact `task/thread/channel` reason union and one item
version per arrival, follower-only reason, unassignment/completion history,
reader acknowledgment and stale-version denial, separate human assignment,
release silence and no creator-only fallback after leaving a thread. No
F0 native event/restart execution, production write or new migration.
