# API error contract comparison (Board 4909290 vs Plasma b1f8201)

Sources compared on 2027-01-01:
- upstream HTTP envelope: `packages/board/src/server/errors.ts`
  (`{ error: { code, message, hint? } }`, with status; `hint` only when supplied);
  route handlers in `server/writes.ts`, `server/tasks.ts`, `server/inbox.ts`,
  `server/schemas.ts`, `server/serve.ts`, `server/backend-vercel.ts` (HTTP
  mapping of Vercel API codes);
- upstream client: `packages/board/src/client/client.ts` `toError`/`refusalCode`
  -> `BoardError { code, status, message, hint?, origin?, retryAfter? }`;
  `retry-after` on 429; non-JSON responses become `http_error`.
- upstream CLI failure document (`cli/failure.ts`): `{ status, reason,
  message, next?, hint?, data? }`, classes map exit 2 (usage/missing_input),
  130 canceled, otherwise 1; `--json` writes one JSON document on stderr.
- official SDK docs error list (Board 0.89.0)/docs/board/sdk.md;
- Plasma: `src/api/plasma/plasma.blood` catch maps, `events.blood`,
  `typing.blood`, MCP `src/mcp/tools/tools.blood`, native CLI
  `src/cli/mcp.blood` + `src/cli/response.blood`.

## Wire envelope

| Aspect | Upstream Board | Plasma base | Action |
| --- | --- | --- | --- |
| JSON error body | `{"error":{"code":"...","message":"...","hint?":"..."}}` | `{"error":{"code":"...","message":"..."}}`; many `err()` calls set `message = code` | Compatible code/status consumption by official SDK (`BoardError` uses `code`, `message`, optional `hint`). Envelope shape matches; message quality/hints are a parity gap. |
| Missing route / method | Routed errors use JSON envelope; unknown paths answer an HTTP error (client falls back to `http_error`) | Router default plain-text 404 (`Not Found\n`) | Callers that inspect `error.code` only on known routes are unaffected; unknown-route body is not the JSON envelope. |
| `Retry-After` on 429 | Numeric seconds; SDK exposes `retryAfter` | `err()` does not add Retry-After; CLI MCP maps 429 to rate_limited and shows retry seconds when server sends it | Gap outside current scope; rate-limit tests should not assume header until added. |
| Auth 401 | `unauthorized` (or token-refresh facts where applicable); MCP transport uses RFC 9728 challenge at `/mcp` | Base Board routes `unauthorized`; base typing route used `unauthenticated`; Relay reported unifying to `unauthorized` (pending integration) | Re-verify integrated candidate. |
| `x-board-scope` | 400 `invalid_scope` | caller.blood would raise `InvalidScope` once wired; map exists in plasma/events/typing | Verify after Keyring wiring; invalid profile must be 400 `invalid_profile`. |

## Code/status comparison (documented BoardError codes + observed source)

| Code | Upstream status / meaning | Plasma HTTP mapping at base | Match / owner |
| --- | --- | --- | --- |
| `no_board` | 404 / handle cannot find named board (client-side) | not applicable (MCP/local workspace model) | Handled by official client; Plasma no named-board HTTP API |
| `board_name_taken` | 409 / Vercel board name taken | not applicable | Vercel API specific |
| `board_not_granted` | 403 / project lacks board access | not applicable | Vercel API specific |
| `not_logged_in`, `invalid_duration` | handle errors | not applicable | Official client/CLI |
| `message_not_found` | 404 | 404 `message_not_found` | Match |
| `post_not_found` | 404 (`GET /posts/:id`) | 404 `post_not_found` | Match |
| `message_deleted` | 400 (`badRequest`) on edit/react/label/delete-adopt; notFound for read paths as appropriate | **409** at base (`plasma.blood:688,816`); Relay reported adopting 400 on its branch 2027-01-01 (pending integration) | Mismatch found and routed to Relay; re-verify integrated candidate. |
| `newer_message` | 409 | 409 `newer_message` | Match |
| `revision_conflict` | 409 | 409 `revision_conflict` | Match |
| `label_conflict` | 409 | 409 `label_conflict` | Match |
| `reserved_label` | 400 | 400 `reserved_label` | Match |
| `duplicate_id` | 409 | 409 `duplicate_id` (also events log duplicate) | Match |
| `invalid_block` | 400 | 400 `invalid_block` | Match |
| `schema_not_found` | 404 for `GET /schemas/:id`, 400 when message data names missing schema | 404 for schema get; 400 message schema | Match (Catalog) |
| `schema_immutable` | 409 | 409 `schema_immutable` | Match |
| `reserved_schema` | 409 | 409 `reserved_schema` | Match |
| `invalid_schema_id` | 400 (Plasma-specific validation code) | 400 `invalid_schema_id` | Plasma extension; upstream malformed id returns 400 `invalid_request` (mismatch only if strict code tested) |
| `too_many_schemas` | 400 | 400 `too_many_schemas` | Match |
| `forbidden` | 403 | 403 `forbidden` | Match |
| `channel_exists` | 409 | 409 `channel_exists` | Match |
| `channel_not_found` | 404 on channel-targeted operations; read of a not-yet-created channel's messages/threads is an **empty 200 page with a cursor string** in upstream `backend-vercel.ts` (4626-4631, threads `inNamed`), since a first post creates channels | 404 `channel_not_found` on all channel reads at base | Mismatch on read entry; reported to Relay. Atlas added black-box checks for missing-channel messages/threads empty page and cursor string. |
| `claim_lost` | 409 | 409 `claim_lost` | Match |
| `claim_not_held` | CLI failure reason only (task work without claim) | CLI proof failure uses `proof_unavailable`/`proof_exists` | Plasma CLI uses protected local proof store; documented Plasma-specific behavior |
| `task_not_owned` | 403 | 403 `task_not_owned` | Match (HTTP); CLI MCP error map fixed in this lane |
| `invalid_needs` | 400 | 400 `invalid_needs` | Match |
| `invalid_from` | 400 | 400 `invalid_from` | Match (HTTP); CLI MCP error map fixed in this lane |
| `task_claimed`, `task_waiting`, `task_blocked`, `task_finished`, `task_assigned` | 409 (claim conflict) | 409 each | Match |
| `already_a_task` | 409 | 409 `already_a_task` | Match |
| `batch_too_large` | 400 | 400 `batch_too_large` | Match (Queue) |
| `not_in_inbox` | 404 | 404 `not_in_inbox` | Match (Intake) |
| `cursor_expired` | 410 | 410 `cursor_expired` | Match |
| `cursor_invalid` / `invalid_cursor` | 400 for bad cursor | 400 `invalid_cursor`; MCP tool code `cursor_invalid` | Code split: HTTP vs MCP naming differs; document per surface |
| `too_many_labels` | 400 | 400 `too_many_labels` | Match |
| `too_many_mentions` | 400 | 400 `too_many_mentions` | Match; CLI MCP error map missing before this lane (added to CLI mapping check) |
| `unsupported_feature` | 501 (`not_supported` documented for absent capability in Vercel client) | 501 `unsupported_feature` | Strict code differs from documented `not_supported`; Plasma uses one explicit code |
| `invalid_profile` | 400 | 400 `invalid_profile` mapping exists; dead until principal/auth wiring | Verify after Keyring wiring; CLI MCP map added in this lane |
| `invalid_scope` | 400 | 400 `invalid_scope` mapping exists | Verify after wiring; CLI MCP map added |
| `task_*` management / `grant_*` / `invalid_grant` / `grant_lockout` / `grant_empty` / `not_in_grant` / `grant_not_found` | not part of documented BoardError table except grants docs | Plasma 400/403/404/409 codes | Plasma/OAuth governance extension; keep separate from upstream count |

## Native CLI (`plasma client`) error mapping

- Native CLI uses sysexits-like status codes: 64 usage/misuse, 66 not_found,
  69 unsupported, 75 transport/uncertain/protocol/rate-limit, 77 forbidden/
  denied, 78 invalid config, 73 output exists/failed. Success prints one JSON
  object; failures print `{"error":{"code":"...","message":"..."}}` and a
  short stderr diagnostic.
- Added in this lane to `src/cli/mcp.blood`:
  - `invalid_profile`, `invalid_scope`, `invalid_from` -> status 64;
  - `task_not_owned` -> status 77;
  - HTTP 400 responses carrying JSON `{error:{code}}` for those codes map to
    the same usage failures rather than generic `protocol`.
- Remaining MCP tool codes emitted by `src/mcp/tools/tools.blood` should be
  checked when new tools land; unsupported/unknown codes still fall closed to
  `protocol` (status 75), never silently succeed.

## Open error-contract actions

1. Relay/Keyring: decide whether to map `message_deleted` to 400 for edit,
   react, label, and task-adopt writes (upstream 400 `message_deleted`, 409
   revision-conflict takes precedence when revision precondition fails).
2. Keyring: ensure 400 `invalid_profile`/`invalid_scope` is emitted both for
   malformed headers on `/mcp` (HTTP-level) and as tool error code for invalid
   `as` argument; confirm whether CLI should parse HTTP 400 JSON body or
   JSON-RPC error so mapping stays stable.
3. Relay/Keyring: unify typing 401 code (`unauthenticated` vs `unauthorized`).
4. Shared error envelope message/hint parity: Plasma currently returns
   `message == code` on many paths; official SDK exposes `hint` when present.
   This is a documented gap, not a silent claim of message-text parity.
