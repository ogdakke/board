# Relay parity gaps

## Messages-lane gaps

Comparison of `origin/main` `1461e05` against pinned Board
`4909290067f3c647939959e795be4f6fce93d401` (`packages/board/src` and
`packages/board/test`). One row per observable gap. "Board test" names the
upstream `it(...)` or `describe(...)` when one exists; `source-only` means the
behavior is stated by Board source with no direct local a2 test.

| # | Gap | Board file:line | Board test | Ours / observable difference | Severity | Migration? |
|---|---|---|---|---|---|---|
| 1 | Typing actor wire shape | `src/server/a2.ts:956-961`; `src/api/routes.ts:1369` | `typing.test.ts`: "lists who is typing in a thread, whoever started first first, until they post there or their lease runs out" (exact `.toEqual` at :35-37) | `src/messages/messages.blood:459`, `src/typing/typing.blood:90-106` emitted extra `verified`; fixed in `9729cd0` to Board's `{id,kind,handle,name,avatar[,via]}` | Medium | No |
| 2 | Typing on tombstoned/missing target and auth order | `src/server/a2.ts:953-955` | `typing.test.ts`: missing-id 404 at :63; source-only for deleted/auth ordering | `src/messages/messages.blood:863-876` found target before session/workspace check; fixed in `9729cd0` (+ follow-up ordering fix) so unreadable/missing/deleted answer identically and readable-without-post is 403 live / 404 deleted | High | No |
| 3 | Typing request strictness and `wait` coercion | `src/api/routes.ts:886-901` | source-only | `src/api/plasma/plasma.blood:75-82`, `src/api/plasma/typing.blood:15-28,52`: rejects unknown body keys (Board strips) and `?wait=`/whitespace/exponent coerce failures with 400 (Board `z.coerce.number`) | Low | No |
| 4 | Typing list cursor bound to caller/filter | `src/server/a2.ts:976`; `src/server/typing.ts:91` | `typing.test.ts`: "holds a read after a list until the list is another..." | `src/api/plasma/typing.blood:35-39` hashes caller/workspace/filter with list; Board cursor is only the list digest, so cross-caller cursor comparison differs | Low | No |
| 5 | Channel view fields and counts | `src/contract/folds.ts:386-392`; `src/server/a2.ts:589-597`; `src/server/writes.ts:894-914` | `channels.test.ts`: "makes it once..." (:17), "counts a reply..." (:101), `board.test.ts`: "posts, replies, and reads a thread" (:273-277) | `src/api/plasma/plasma.blood:277-284` emits `{id,path,visibility,createdAt}`; Board requires `{path,lastIndex,messages,threads}` (no counts locally) | Medium | No (computed from messages/events; response-contract change for web) |
| 6 | Channels list query limits and cursor form | `src/api/routes.ts:97-101`; `src/server/a2.ts:589-597` | `backend-vercel-across.test.ts:268`: "lists the channels under a prefix by name, and reads on from a page to the last" (backend matrix; no local a2 raw-path test) | `src/api/plasma/plasma.blood:450-459` accepts prefix up to 2049 vs 501, requires sealed `after` and returns opaque sealed `next`; Board uses raw path strings and would accept raw/malformed after as a path | Low | No (H1 tests pin sealed cursor; likely keep) |
| 7 | `GET /messages` query surface and error code | `src/api/routes.ts:84-88` | `board.test.ts`: "posts, replies, and reads a thread" (:262) | `src/api/plasma/plasma.blood:473-487` keeps documented Plasma additive `label` and `before` query extensions plus `older`; every other unknown parameter (including `text/by/mentions/from/re`) is 400 `invalid_request`. The additive extensions are documented local features, not Board parity | Medium | No |
| 8 | `GET /messages/:id` thread query, default limit and bad `after` | `src/api/routes.ts:134-137`; `src/server/a2.ts:655-681` | `backend-vercel-across.test.ts:181`: "vercel(): a thread's replies in a range"; `:253`: "refuses a message of another thread as where to read on from" | `src/api/plasma/plasma.blood:503-516`, `src/messages/messages.blood:622-640`: fixed to return all replies when `limit` is absent (web still requests `limit=100`), 400 `invalid_request` for wrong-thread `after`, and 404 `message_not_found` for missing `after`. `limit`, `after`, `before` (after+before 400), and `older` are documented additive extensions, not Board parity; every other unknown parameter is 400 `invalid_request` | Medium | No |
| 9 | Reaction ordering | `src/contract/folds.ts:170-198`; `src/contract/folds.ts:386+` reaction fold | `emoji.test.ts:20-26`: "groups a reaction stored under an old name with its canonical one"; `board.test.ts:318-327`: "edits, reacts, labels, and tombstones" | `src/db/sqlite/interactions.blood:288-291` orders by emoji,actor; `src/messages/messages.blood:380-425` preserves that order. Board preserves insertion order per emoji (julian before ada in emoji test, ada before julian in board test) | Medium | Yes (reaction order/seq not stored; or event-log replay) |
| 10 | Reaction body/emoji validation/error messages | `src/api/routes.ts:902`; `src/contract/schemas.ts:104-110` | `inherited-names.test.ts`: "are refused as emoji and label keys" (:38-53) | `src/interactions/reactions.blood:8-34`, `src/interactions/emoji.blood`: strict body rejects unknown fields with 400 (H1 pins), reserved names/aliases match; error text is redacted code vs Board prose | Low | No |
| 11 | Edit/delete response payload shapes | `src/api/protocol.ts:153-155`; `src/server/a2.ts:689-708` | `board.test.ts`: "edits, reacts, labels, and tombstones" (only status checked) | `src/api/plasma/plasma.blood:518-535` adds `message` to edit/delete (`mentions` too); Board edit is `{ok:true,mentions?}`, delete `{ok:true}`; C2/relay local tests depend on `message` | Low | No (response-contract decision) |
| 12 | Delete accepts an empty body without JSON/content-type | `src/api/routes.ts:879`; `src/server/routing.ts:120-127` | `board.test.ts`: "edits, reacts, labels, and tombstones" (:332 sends delete with no body) | `src/api/plasma/plasma.blood:75-82,528-534` required `Content-Type: application/json` and decoded a body, so bodyless delete was 400; fixed in `a19b90d` (empty body treated as `{}`) | Low | No |
| 13 | `Idempotency-Key` header handling | `src/server/serve.ts:1239-1252`; `src/server/a2.ts:398-410`; `src/server/writes.ts:283-300` | `h1/test_native.py:62-64` (local contract pins header/body equality) | `src/api/plasma/plasma.blood:180-191,462,467,519,529,602,657,670,695`; `src/api/plasma/inbox.blood:109-111`: header is accepted as post id or matched to body id, and rejected with 501 `unsupported_feature` on other writes; Board ignores the header and uses only body id | Medium | No (local contract conflict) |
| 14 | Post idempotent replay keyed by request digest instead of place | `src/server/writes.ts:283-300` | `reply-after.test.ts:48-55`: "gives a retry with the same ID the reply that landed, whatever its `after` says now"; `post-id.test.ts:18-39` | Fixed in `2459fd7`: replay is keyed by author + place (channel/root/replyTo), ignores changed text/labels/attachments/after, refuses another actor/profile or another place with 409 `duplicate_id` in one actor-join statement over the idempotency primary key, and preserves the old stored digest for no-migration compatibility/rollback. Tests cover edit/delete replay, old-digest rows, lost-read refusal, and non-task post via task create | High | No |
| 15 | Label filter syntax/value/alternative caps | `src/api/routes.ts:53-59` | `inherited-names.test.ts`: "fold from a log that already holds them, and the board keeps answering" (:56-85, `?label=constructor`); `board.test.ts`: "filters by source, text, a label key or any of its values, and a thread root's labels" (:391-410) | Fixed in `28454b2`: read filter key validator accepts `constructor`, value/alternative syntax has no write-value cap or 16-alternative cap; write keys still reject inherited names | Medium | No |
| 16 | Label write empty patch/no-op event/total cap | `src/api/routes.ts:912-929`; `src/server/writes.ts:812-892`; `src/contract/schemas.ts:94-102` | `label-if.test.ts`: "a label write with `if`..."; `label-values.test.ts`: control chars; M4 local test pins 64 total | `src/messages/labels.blood:13,59,94-133`: rejects `{set:{}}`/`{unset:[]}` 400, no-ops identical labels with no event/version bump, caps total labels at 64; Board accepts empty patch and appends a `labels.changed` event even for identical set (version bump) | Medium | No |
| 17 | Unknown request-body keys: strip vs reject | `src/api/routes.ts:173,878,886,902,914` (`z.object` non-strict) vs `:908-910` strict channels | source-only (no local unknown-key test) | `src/api/plasma/plasma.blood:75-82`, `src/api/plasma/inbox.blood:198-201`: rejects unknown keys with 400; Board strips unknown keys on post/edit/delete/react/label/typing and is strict only on channel create/rename | Medium | No |
| 18 | Channel create/rename authorization before existence | `src/server/writes.ts:894-946` | `channels.test.ts`: "refuses a caller that posts where it can't read, alike whether the channel is there or not" (:47-62); "needs manage where the channel is and where it goes..." (:134-149) | Fixed in `9c7d833` and `264c435`: channel create uses read+post at the destination path, create/rename authorize paths before lookup, hidden ensure answers 403 instead of 409, and rename checks both paths before existence/from==to (from==to 400 after both manage checks). Stored post-only creation remains a deliberate Plasma difference noted below | High | No |
| 19 | `GET /posts/:id` key length/error code | `src/api/routes.ts:1598`; `src/server/a2.ts:681-687` | source-only | `src/api/plasma/plasma.blood:536-543`; `src/messages/messages.blood:641-652`: >200 UTF-16 units returns 400 `invalid_request`; Board `byEventId` returns 404 `post_not_found` for any nonmatching key | Low | No |

## Fixed in this slice

- #1 and #2: `swarm/candidate-messages-1` `9729cd0` (`typing` actor wire shape,
  tombstoned target 404), `32b8a22` (authorize caller before target lookup) and
  `2891511` (translated HTTP/MCP tests plus this inventory). Tests:
  `tests/coordinator/typing_wire.py` (HTTP) and
  `tests/coordinator/typing_mcp_wire.py` (delegated MCP), both SQLite and
  PostgreSQL in local preflight.
- #12: `a19b90d` (bodyless `POST /messages/:id/delete` parity, covered in
  `tests/relay/test_native.py`).
- #14, #15, #7, #8 and #18 are implemented on `swarm/candidate-messages-2`;
  `#9` has a migration-12 proposal only at
  `docs/relay/reaction-order-migration-proposal.md`.
- Documented additive extensions (not parity gaps): `GET /messages` `label` and
  `before`/`older`; `GET /messages/:id` `limit`, `before`/`older`; all only
  accepted alongside Board query fields, with other unknown parameters 400
  `invalid_request`.

## Channel-create notes

- `POST /channels` follows Board `writes.ts:894-917`: stored authority
  (role, board grants and delegated grant) and the caller's `x-board-can`
  both need `read` and `post` at the destination path; an existing visible
  channel returns `created: false`; refusal is identical for existing,
  hidden and missing paths and writes no row.
- A first post that creates a channel (`open_channel`) follows Board
  `writes.ts:186`: stored authority still needs `read` and `post` at the
  destination path, while the caller's own `x-board-can` narrowing only
  needs `post` for the post operation. Thus `x-board-can: *=post` can start
  a channel; read-only, other-path and empty narrowing cannot.
- Known deliberate difference: a caller whose stored grant gives only
  `post` at the destination path still cannot start a missing channel in
  Plasma because stored `read+post` is required, while Board `writePost`
  asks only `post`. Do not widen Plasma to stored post-only creation
  without separate approval.
