# Relay page-read batching

Base: `swarm/candidate-messages-2` `56aaeaa8bf7bd38f3c83bf079058f419b4153291`.
No schema, index, wire-shape or permission change.

## Baseline statement ledger

One `GET /messages/:root?limit=2` on the base binary (PostgreSQL 18, all
statements logged; each SQL execution has parse, bind and execute log lines).
The read transaction executes 64 SQL statements: 4 transaction/clock statements,
1 root lookup, 4 authorization chains at 9 statements each (36), 1 reply page
query, 3 message projections at 7/6/6 statements (19), 1 head, 1 older lookahead,
1 commit. The separate write-transaction credential touch/refresh adds 12 more
statements for that signed HTTP request.

Per reply (2 replies on the measured page): 15 SQL executions = 45 PostgreSQL
statement log lines.

| Source | Statement | Count per reply |
|---|---|---|
| `src/auth/accounts/accounts.blood:227` -> `src/db/sqlite/auth.blood:398` | credential by digest | 1 |
| `accounts.blood:230` -> `auth.blood:402` | browser session | 1 |
| `accounts.blood:232` -> `auth.blood:510` | actor | 1 |
| `accounts.blood:235` -> `auth.blood:148` | user | 1 |
| `src/workspaces/workspaces.blood:73` -> `src/db/sqlite/entities.blood:130` | membership | 1 |
| `workspaces.blood:92` -> `src/auth/governance/read.blood:5` -> `src/db/sqlite/board_matched.blood:8` | board rules | 1 |
| `src/messages/messages.blood:142` -> `entities.blood:102` | message channel | 1 |
| `workspaces.blood:118` -> `workspaces.blood:109` -> `entities.blood:349` | workspace record | 1 |
| `workspaces.blood:119` -> `entities.blood:102` | channel re-read | 1 |
| `messages.blood:478` -> `entities.blood:102` | projection channel | 1 |
| `messages.blood:479` -> `entities.blood:169` | projection author | 1 |
| `messages.blood:481` -> `src/db/sqlite/feed.blood:18` | unsynced count | 1 |
| `messages.blood:429` -> `src/db/sqlite/interactions.blood:288` | reactions page | 1 |
| `messages.blood:124` -> `src/db/sqlite/attachments.blood:40` | attachments | 1 |
| `messages.blood:89` -> `interactions.blood:15` | labels | 1 |
| `messages.blood:481` -> `src/tasks/tasks.blood:1103` -> `src/db/sqlite/tasks.blood:41` | task lookup (root only; 1 extra) | 1 per root |

The authorization chain (9 statements) runs once in `authorize_message` per
message (`messages.blood:165` -> `browser_context` / `message_target` /
`channel_target`). The projection (6 statements) runs in `view` per message.
A non-empty task root adds the task projection's own authorization and view
queries: bounded but proportional to task roots.

## Batch design

`read_thread_page`, `list_channel_page`, `list_labeled_threads`,
`search_threads` and `active_search_threads` now:

- authenticate once (`browser_context`) and resolve the workspace row once per
  page; channel pages consume `workspace.read` outside the channel-error catch
  (so non-members and removed members still get the old 404 refusal rather than
  an empty 200 page), then consume the channel rule once. Thread/search rows
  reuse that context with the per-channel target built from the channel rows
  loaded in the same transaction. Missing channels still fail `corrupt` in
  message order; hidden, narrowed and restricted channels still take the same
  decision path as the single-message helper (`channel_target_known` mirrors
  `channel_target`).
- restore per-row authorization in pure CPU: every channel page row calls
  `batch_auth_message(...,"message.read")`; every labeled/list/search/active
  thread row calls `("thread.read")` for its root and `("message.read")` for its
  last reply; `read_thread_page` authorizes its requested message and root
  `thread.read` plus every reply `message.read`. `batch_view` refuses any row not
  marked authorized, and refuses a restricted channel missing from the page's
  explicit-access set; `src/messages/read_batch_tests.blood` locks that guard.
- load page support rows with set queries and group them once into maps:
  channels and `channel_access` for the exact channel set, `page_actors`
  (authors, profile roots and task owner humans), `unsynced_for_messages`,
  `reactions_for_messages` (canonical order, total across chunks capped at
  16385 rows just past the 1 MiB reaction budget), `labels_for_messages`
  (per-message key order/500 cap, total across chunks bounded by 500 per live
  message), `attached_to_messages` (per-message 11-row sentinel, total bounded
  by 11 per live message; labels/attachments chunk at 1000 ids and reactions at
  511 ids to keep keyset paging within PostgreSQL's 1024-parameter cap, and
  each SQL statement returns at most the PostgreSQL driver's 4096-row frame),
  `tasks_for_messages`,
  `task_setters_for`,
  `dependencies_for` (per-task 21 cap), dependency messages, dependency tasks
  and `all_schema_versions` only when a non-builtin fence is present. Deleted
  messages are excluded before reaction, label, attachment and task loading so
  stale rows cannot increase page work.
- validate and build views in message order, preserving deleted/tombstone
  empties, reaction budget order/error (`ReactionProjectionTooLarge`, same
  413 `response_too_large` as the single-message path), attachment and task
  corruption checks, and the same JSON output fields. All per-row lookups use
  hash maps keyed by channel/message/actor/task ids; grouped reactions, labels,
  dependencies and attachments are stored once per parent instead of scanning
  all rows per message. PostgreSQL's 1024-bind-parameter cap is handled by
  bounded 1022-id chunks per statement, so a 2000-reply full page executes 28
  read-transaction statements (23 for 10/50/200/500 replies); no per-reply SQL
  work remains. The 10 vs 200 regression test asserts identical counts: 23
  read-transaction statements, 35 including the HTTP credential refresh
  transaction. The test excludes database connection setup statements from the
  SQL execution count; raw PostgreSQL duration lines can also contain connection
  setup lines when a fixture opens a new connection.
- keep root/replies projection in one batch for `read_thread_page`, one batch per
  channel/thread/search page. Cross-channel search rows authorize each row's own
  loaded channel; no channel decision is inherited across channels.
- Mentions are not part of `MessageView`. The search mention filter remains the
  existing single set query on `search_mentions`; no per-message mention query
  existed on these read paths.

The read transaction stays under the 30-statement page budget on every page
size measured; the 10 vs 200 reply regression test
(`tests/relay/read_batch_count.py`, PostgreSQL statement log) fails if either
page differs or the read transaction exceeds 30 SQL executions.
