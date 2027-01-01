# Catalog parity: schemas, blocks, attachments, search

Base verified `b1f8201bf31b0e560297ca6169c7e10980676943`; pinned upstream
`vercel/board@4909290067f3c647939959e795be4f6fce93d401` (`packages/board`
unchanged from the earlier body) and `vercel/vercel@1171826449869b98c484b5932583f70cace3f924`.
The Board CLI in that pin is the `@vercel/board` CLI wrapped by `vercel board`.

## Attachments

`src/attachments/attachments.blood` now follows `contract/files.ts` for stored
names and media types:

- `upload_name` takes the basename after `/` or `\`, strips ASCII controls,
  trims ECMAScript whitespace, bounds to 255 UTF-16 units, and defaults to
  `file`; it rejects dotfiles and Unicode `Cf`/U+2028/U+2029 invisible marks.
  The `invalid_attachment` response carries Board's reason and quoted stored
  name, such as `attachment names can't start with a dot: ".npmrc"`.
  One deliberate edge difference: an astral character straddling the 255-unit
  cut is omitted instead of storing a lone surrogate.
- `normalize_media` strips parameters, trims/lowercases, checks the media-type
  grammar and falls back to `application/octet-stream`.
- `upload`/transfer mint reject empty files with `invalid_request` and mint
  22-character base64url IDs that never start with `-`. Existing IDs remain
  readable.
- Range handling mirrors `server/byte-range.ts`: malformed/multi/other-unit or
  reversed ranges return the whole file with 200; only unsatisfiable ranges
  return 416 `range_not_satisfiable` with `Content-Range` and `Accept-Ranges`.
- Downloads serve the stored media type, use `inline` only for the pinned safe
  list (raster images, mp4/webm, text/plain), otherwise `attachment`. CSP
  sandbox, nosniff and no-store remain local policy.
  - Upstream `serve.ts` uses `encodeURIComponent(attachment.name)`, which
    leaves ASCII apostrophe, parentheses and `*` raw inside `filename*`. Those
    bytes do not conform to RFC 5987/8187 `attr-char`: an actual Chromium 1260
    download of `filename*=UTF-8''report%20(final)'s*data.txt` fell back to
    the URL basename, while the RFC-safe encoded form recovered the name
    (Chromium still sanitizes `*` to `_` on disk). Plasma deliberately
    percent-encodes `'()*` so clients receive the intended filename; the test
    asserts the exact header bytes and that percent-decoding yields the
    original name.
  - Stored legacy dotfile metadata remains readable for authorization checks,
    but its download header still uses the safe fallback `filename*=UTF-8''download`
    (a divergence outside upstream write parity because new dotfiles are refused).
- Raw Board upload names/media are normalized at ingress (`upload`/`mint`).
  Sealed transfer ticket fields must already be normalized when redeeming a
  new upload; `../x` or unnormalized media returns 400 `invalid_attachment`.
  Legacy staged/pending rows keep their old IDs, names and media types
  through retry/reconcile (including old leading-`-` IDs and legacy invisible
  names/uppercase media readable by `view_of`); new IDs use 22 chars.
- The upload, uploadStart, uploadFinish and attachment GET/HEAD routes parse
  `x-board-profile` and `x-board-can` through the same profile grammar,
  account profile naming and `narrow.blood` policy checks as messages.
  Malformed values and the retired `x-board-scope` name are refused
  (`invalid_profile`/`invalid_scope`), never ignored, including on Range and
  HEAD requests. Start requires `post` or `sync` somewhere, linking a staged
  upload requires `post` in the destination channel, and finish follows
  Board's read-plus-ownership check (`a2.ts:872-875`), so a read-only
  narrowing or changed grant still finishes its own ticket. Uploads store the
  acting profile as `owner_actor_id`. Board owns uploads by principal
  (`a2.ts:865,870,873-874`, `blob.ts:77,183`), so profiles of one person share
  finish/link/read while a different principal, including another OAuth app
  actor of the same human, is refused. Every staged read rechecks the live
  workspace principal (`workspace.read`) and ownership, so a removed member or
  a revoked OAuth grant can no longer read a staged file (including between
  the two readability checks in a download). Attached GET/HEAD follows channel
  read and restricted-channel visibility under the caller's narrowing; the
  uploader principal may still read its own staged file even when narrowed
  away from the staging channel. Known difference: Board `attachmentReadable`
  (`a2.ts:383-384`) also lets `access.readsAll` read another uploader's staged
  file; Plasma keeps staged reads uploader-only and does not widen this. The
  signed direct-PUT `/data`
  URL still refuses caller-narrowing headers because it carries only its
  sealed ticket. The sealed `/mcp/files` PUT/GET routes also refuse
  caller-profile/narrowing headers; the GET revalidates its ticket credential,
  profile, live grant scope `board:read`, grant `can` and channel visibility;
  MCP file reads likewise use the live grant `can` and authorized channel.
  Known difference: Board keeps a finished unlinked small upload indefinitely
  (`blob.ts` `writeUpload` has no expiry or cleanup), while Plasma expires an
  unlinked staged upload after 15 minutes: reads and links fail past expiry,
  and a later `upload_unplaced` or `direct_start` runs the existing bounded
  cleanup (up to 64 expired unlinked quarantine rows per call, deleting the
  object and marking the row deleted; linked and unexpired rows are never
  touched).

Existing `tests/s3/test_native.py` expectations were updated for stored type,
safe inline disposition, normalized names and empty-file refusal.

## Schemas and blocks

- Invalid schema input (name, version, empty or over-2000-UTF-16 description,
  non-object schema, unknown field) returns `invalid_request`; only structural
  definition validation returns `invalid_schema`. Reserved, immutable,
  too-many-schemas and not-found codes are unchanged.
- Schema, block and attachment-name errors include the pinned human-readable
  `message` for the drop-in client: schema definition problems name the
  keyword and path, immutable versions say whether the `definition` or
  `description` differs, block errors quote the fence problem or the field
  path and rule (for example `action must be "started" or "stopped"`), and a
  missing block schema says `the <id> block names a schema this board doesn't
  have`.
- Built-in definitions, structural keyword/depth/size limits, block fences
  and value evaluation already match the pinned differential suite in
  `tests/schemas`. No workspace-wide schema event transport is claimed.

## Search

- `by=` follows Board `whoIs`/`covers`: exact actor ID or handle, and with a
  trailing `/` descendants by principal `+` ID prefix, profile `/` ID prefix or
  handle `/` prefix. It never crosses principal or sibling prefixes.
- Mentions now follow `mentionTerm`/`mentionFilter`: exact atoms keep case only
  when they contain `:`, otherwise fold like handles; trailing `/` matches
  handle/client prefixes and resolved actor ID prefixes; a met actor visible in
  the workspace resolves its alternate ID/handle form without creating a
  cross-tenant directory. Existing local B5 fixtures' slash actor alias remains
  accepted alongside the pinned `+` profile prefix.
- Backward compatibility for schema-10 persisted `search_mentions`: prior
  code stored exact `@[actor-id]` verbatim, so mixed-case base64url IDs remain
  searchable through `me`, exact handle alias queries and trailing-slash
  descendants alongside the new folded forms. Raw variants are added only for
  the caller or a workspace-visible resolved actor; hidden actors do not resolve
  through handle aliases.
- Mention scanning matches pinned `extractMentions` boundaries, unclosed
  exact openers, colon/dot endings and email exact atoms. Mention search terms
  are stored on message write/edit; old messages keep the terms stored before
  a scanner change until they are edited.
- Direct upload compatibility implements Board's three-step flow under the
  workspace API base: `POST /attachments/uploads`, signed `PUT` to the returned
  URL with its headers, then `POST /attachments/uploads/:id` returning the
  attachment. Start validates name/media, positive size up to the 100 MiB
  direct cap, and optional base64 SHA-256, and expires after 30 minutes. It
  requires Board's upload-start authority: an active member with
  `attachment:write` scope and `post` or `sync` somewhere in effective Board
  access, matching `packages/board/src/server/a2.ts:859-870` (and the Board
  permission table in `SPEC.md:828-829`). Before Keyring caller
  handling lands, `x-board-can` and `x-board-profile` are refused with 403
  `forbidden` on all three routes, as `/events` does. The signed `PUT` requires
  a body whose length equals the ticket size; a short or long body does not
  claim the object key and a later exact retry succeeds.
  Pending and finished rows reuse the existing attachment quarantine lifecycle
  (no schema migration) in a fixed, server-owned restricted channel
  (`plasma-direct-uploads-v1`) with no `channel_access` rows, so the normal
  restricted-channel ACL hides it in browser lists, governance, actors, search,
  events, MCP channel lists, older binaries and all owner/admin views. The
  reserved path is refused for caller-created channels; a pre-existing user
  channel with the legacy name `plasma-direct-uploads` stays ordinary and
  visible, and an occupied reserved path fails closed. A staged direct upload
  is readable only by its owner until posted; posting rebinds the row to the
  target channel only by its owner. Expired abandoned uploads are orphaned on
  the next start and their object bytes are removed before the row is marked
  deleted. Overflow guards use `i64` max minus the TTL constants
  (`DIRECT_UPLOAD_TTL_MS`, `DIRECT_LINK_MS`).
  Board status/body parity: start answers 200
  `{id,url,headers,expiresAt}` (`server/blob.ts:151-171`,
  `api/routes.ts:875-876`), with malformed/non-positive body 400
  `invalid_request` (`api/routes.ts:868-873`), a well-formed size above the
  100 MiB Board start cap 400 `invalid_request` (`api/routes.ts:868-873`;
  `test/attachments.test.ts:274-278`; the 413 at `server/blob.ts:157` is not
  reachable through that route), and upload-start permission denial 403
  `{error:{code:"forbidden",...}}` (`server/a2.ts:867-870`,
  `server/errors.ts:35-36`). A size above an operator-configured lower
  `upload.max_bytes` has no Board equivalent and remains 413 `too_large`.
  Finish answers 201 `{attachment:{id,name,type,size}}`
  (`server/serve.ts:96,1250`, `server/blob.ts:190-195`), missing/foreign/expired
  ticket 404 `upload_not_found` (`server/blob.ts:183`), no bytes yet 409
  `not_uploaded` (`server/blob.ts:185-186`), wrong size 400 `size_mismatch`
  (`server/blob.ts:187-188`), and a second finish 201 with the same
  `{attachment}` body (`server/blob.ts:190-196`; `test/attachments.test.ts:246-250`).
  Unlike upstream `local()` (which answers `no_direct_uploads`), both Plasma
  storage drivers sign and verify direct uploads.
  Known limits: the effective direct maximum is
  `min(MAX_FILE, upload.max_bytes)`; `MAX_FILE` is 100 MiB like pinned Board's
  `DIRECT_UPLOAD_BYTES_MAX`, so an operator-configured lower `upload.max_bytes`
  makes our maximum smaller than Board's constant and answers 413 `too_large`
  above that lower cap. There is no background
  attachment sweeper: expired pending/staged direct uploads are orphaned and
  their stored object bytes are removed only when the next direct upload starts
  in that workspace (the existing `orphan_uploads`/`orphan_expired_upload`
  helpers are not wired to a worker). Until then they cannot finish or link,
  but stored bytes remain in quarantine.
- Literal/filter/search pagination behavior (same-message filters, root label
  fallback, filter-bound older cursor, forward activity-after cursor) remains
  the B5 design and is exercised by the new black-box test.

## Tests

- `tests/catalog/differential.mjs` loads the pinned TypeScript `contract/files.ts`
  and `server/byte-range.ts` and asserts `tests/catalog/vectors.json` matches
  all 18 name vectors, 9 media vectors and 34 range vectors.
- `tests/catalog/test_native.py` runs an actual fixture listener on SQLite/local
  and, with `--pg-native`, real PostgreSQL 18.7/local. It exercises every vector
  over HTTP plus headers, schema validation/errors/blocks, literal/filtered
  search, cursors and profile ancestry via disposable actor/profile rows.
- Pure Blood tests in `src/attachments/attachments_tests.blood` and
  `src/attachments/http_tests.blood` cover normalization and range parsing.

## Remaining differences / follow-ups

- MCP/CLI schema and attachment calls reuse the same domain functions, but this
  lane does not add a separate new OAuth MCP fixture; existing M4/U4/OAuth suites
  cover wire behavior and should be rerun on the integrated candidate.
- Profile ancestry search is implemented against `workspace_profiles`/actor ID
  and handle prefixes agreed with Keyring; its HTTP/MCP profile selector path
  must be rechecked after Keyring and Relay integrate.
- `/workspaces/{ws}/attachments` now returns Board's `{attachment: …}` envelope
  and 201 Created. The local web client accepts both wrapped and legacy bare
  fixture payloads; MCP transfer `/mcp/files` remains a bare attachment for the
  Plasma CLI transfer contract.
- Full upstream `vb conformance` and pinned CLI/SDK harness rerun remain Sol/Gauge
  integration gates.

## Verified checkpoint

At `552d889f56d7566f58b3cf2f825978750a88078c` (product code
`123abbbf4dca238a6da6b8bc61e9e9310b28bd93`; the last commit only moves the test
entrypoint below its definitions) on branch
`t3/catalog-schemas-uploads-and-search`:

- `blood --frozen check --all-errors`: ok.
- `blood --frozen test --engine native` (0.0.28): 61 passed, 0 failed, 0 skipped.
- `node tests/catalog/differential.mjs <pinned-board>`: 18 names, 9 media,
  34 ranges match the pinned TypeScript implementations.
- `python tests/catalog/test_native.py --binary ... --repo . --revision <head>
  --venv ... --scratch ... --pg-native ...`: SQLite/local and PostgreSQL 18.7
  actual listener PASS. Covers attachment vectors/headers, schema
  validation/errors/blocks, literal/filtered search, cursors, profile ancestry,
  schema-10 legacy mention rows, RFC filename and legacy dotfile headers, and
  legacy staged/pending transfer retries plus refusal of unnormalized ticket
  fields (`../x` -> 400 `invalid_attachment` with no row created).
- `python tests/b5/live.py ...`: SQLite/local and PostgreSQL 18
  TLS/SCRAM/local PASS.
- `python tests/coordinator/attachment_parity.py ...`: PASS at 104857600 bytes
  including cap-plus-one no mutation, range forms, dotfile rejection and task
  root attachment.
- `python tests/coordinator/u4_cli.py ... --backend sqlite`: 103 checks PASS.
- `python tests/coordinator/u4_cli.py ... --backend postgres --pg-native ...
  --weed ...`: 105 checks PASS on PostgreSQL 18.7 TLS/SCRAM + disposable
  SeaweedFS S3, including the previously failing observation 76 invalid
  transfer negative control. Result artifacts:
  `/home/dw/.t3/scratch/catalog-u4/sqlite.json` and
  `/home/dw/.t3/scratch/catalog-u4/pg-s3.json`.
- Dev binary `/tmp/opencode/catalog/plasma` sha256
  `7dbcd1d3361a3fb01150cf745dc4398137954a253c25136a0d172f6feea0cfc0` was
  compiled from that tree with Blood 0.0.28 in the toolchain container. Host
  `/tmp`/cache paths are rejected by the trusted provider verifier, so fixture
  scratch and cache copy used private paths owned by the runtime user without
  group/other write bits.
