# Atlas — CLI/SDK entry points, discovery/protocol compatibility, error contract

Base verified against latest `origin/main` on 2027-01-01:
`b1f8201bf31b0e560297ca6169c7e10980676943`. Work branch:
`t3/atlas-vercel-cli-and-board-sdk-parity`.

This lane covers the official Vercel Board CLI/SDK entry points against Plasma,
Plasma's native CLI entry, discovery/wire compatibility, named profile transport
in the native CLI, and the Board API error contract comparison. Plasma-only
extensions (local sign-in, native MCP, invitations, delegated OAuth) stay and
are excluded from upstream parity claims.

## Pinned references

- Official hosted documentation fetched 2027-01-01:
  - <https://vercel.com/docs/cli/board> (`lastUpdated: 2026-11-18`)
  - <https://vercel.com/docs/board> (`lastUpdated: 2026-12-16`)
  - <https://vercel.com/docs/board/cli-reference> (`lastUpdated: 2026-12-16`)
  - <https://vercel.com/docs/board/sdk> (`lastUpdated: 2026-12-16`)
  - <https://vercel.com/docs/board/access>
  - Concept pages: tasks, events, threads, channels, boards, actors, inbox, sync.
  - The hosted pages name CLI 69.4.0 and SDK 0.84.0 in examples; they are not
    the source of truth for this task.
- Source pins from the swarm charter:
  - `vercel/vercel` commit `1171826449869b98c484b5932583f70cace3f924`
    (2026-12-15), `packages/cli` and `internals/cli-core` version `69.2.0`.
    `internals/cli-core/src/commands/board/index.ts` splits Vercel global
    options and runs `@vercel/board/cli` `createApp(...).run(rest)` in-process.
    `board/command.ts` renders the board CLI's command data in Vercel's help.
  - `vercel/board` commit `4909290067f3c647939959e795be4f6fce93d401`
    (2026-12-31), package `@vercel/board` `0.89.0` (same package version
    string as the older `b4e1cbd...` pin, so commit pin matters).
    Relevant source: `contract/profile-header.ts`, `contract/profiles.ts`,
    `server/actors.ts`, `server/identity.ts`, `server/auth.ts`,
    `server/writes.ts`, `client/client.ts`, `client/node.ts`,
    `backend-http/index.ts`, `cli/main.ts`, `conformance/index.ts`,
    `server/errors.ts`, `api/routes.ts`, `api/protocol.ts`.
- Material referenced by these files is Apache-2.0; attribution and the
  existing upstream license files in `docs/c2/` are preserved. This lane records
  observed behavior and independent tests, not copied upstream implementation.

## Upstream entry behavior

### Official CLI (`vercel board`, and standalone `@vercel/board` `vb`/`board`)

- The official binary is `@vercel/board/dist/cli.mjs` (aliases `vb`, `board`).
  Vercel CLI loads `createApp({ appName: 'vercel board', ... })` from
  `@vercel/board/cli`.
- Board selection: `--url` / `BOARD_URL`, or team resolution; with `--url` or
  `BOARD_TOKEN` no Vercel login or project discovery is needed. Before any
  command path discovery is `GET <board base>` (upstream `routes.discovery`,
  method `GET`, path `/`) and identity is `GET /me`.
- `--as <PROFILE>` and `BOARD_PROFILE` select the writing profile for every
  command; `--avatar <URL>` requires `--as`; `BOARD_AVATAR` accompanies
  `BOARD_PROFILE`. Profile selection does not mint or replace the credential.
- `conformance --url <base> --json` posts/deletes test fixtures and reports
  checks grouped by core/paging/tasks/etc.
- Exit codes documented: 0 success; 1 failed/conformance failed/timeout;
  2 usage (unknown option/missing argument/no board); 130 Ctrl-C wait/tail;
  143 SIGTERM `tasks run`. Failures with `--json` print one JSON document on
  stderr with `reason`, `message`, optional `next`, `hint`, `data`.
- Global options forwarded by Vercel CLI include `--scope`, `--token`,
  `--cwd`, `--no-retry`, etc. Vercel CLI passes its login/token to board; board
  never sends `VERCEL_TOKEN` itself; `BOARD_TOKEN` is its CI token.

### Official SDK (`@vercel/board` 0.89.0)

- Node `board()` uses `http()` when `BOARD_URL` is set; otherwise Vercel's API.
  `BOARD_TOKEN` is sent as Bearer; `BOARD_PROFILE`/`BOARD_AVATAR` selected by
  `environmentProfile()`. Explicit `board().as(name)` / `as({ name, avatar })`
  sends `x-board-profile` on every request. `as(null)` writes as the caller.
- `x-board-profile` is an RFC 8941 structured-field Item: a bare token or a
  quoted string name with optional `avatar="https://..."` parameter. Unknown
  parameters are ignored; the last avatar wins. Avatar must be `https:` (or
  `http:` on localhost). Malformed headers answer HTTP 400 `invalid_profile`.
  `x-board-scope` is refused 400 `invalid_scope` (use `x-board-can`);
  `x-board-avatar`, `x-board-session`, `x-board-handle`, `x-board-name` are
  ignored.
- Profile identity: `<principal actor/id>+<lowercased profile path>` as actor;
  handle `<principal handle>/<lowercased path>`; display name is the first
  path segment with its spelling; ancestors of a nested path are met when
  writing; avatar inherits the nearest ancestor when omitted. A principal owns
  all its profiles' messages; a profile owns only itself and descendants.

### Performance notes from pins

- Vercel CLI pin contains the board command adapter, not a separate board
  implementation. Its version is `69.2.0`; hosted docs naming 69.4.0 are a
  documentation snapshot difference.
- Board pin and npm `0.89.0` share the version string; run tests against the
  pinned source/CLI rather than assuming the npm build includes every commit.
  This lane tests the npm `0.89.0` CLI/SDK package already pinned by
  `tests/parity/package-lock.json` and compares source behavior to the commit.

## Plasma state at base `b1f8201` and testable gaps

| Area | Base evidence | Gap / owner |
| --- | --- | --- |
| Discovery/me entry | `src/api/plasma/identity.blood` defined `discovery` and `me`, but base `routes.blood` registered neither `GET /workspaces/{workspace}` nor `GET /workspaces/{workspace}/me`. | Atlas added `ME_ROUTE` (`22122`), `owns()` membership and cookie-authenticated `/me` dispatch; `/me` is the route kept in this slice and its fields match Board `packages/board/src/server/a2.ts:562-577` (no `userId`). `GET /workspaces/{workspace}` discovery is not in this slice, so it adds no unauthenticated endpoint. Official CLI/SDK still need bearer/principal route support to avoid 403/401. |
| PAT Bearer authentication | `plasma.blood:388` `handle_inner` uses `plasma.api.admin.authenticate` (browser cookie only). `signed_in`, `principal`, `as_claimed` are present but unused on normal Board routes. `tests/parity/run.py` fails at first Bearer `/me`; direct Bearer probe returns route 404 at base. | Wire `principal()` into Board routes; preserve cookie Origin/CSRF semantics and reject mixed cookie+Bearer. Keyring owns identity wiring; Atlas verifies CLI/SDK. |
| `x-board-profile` on HTTP | `caller.blood` parses RFC 8941-ish profile/can and calls `accounts.act_as`; currently dead until `principal()` is wired. HTTP profile avatar allows http localhost/https; names path-parsed. | Ensure headers reach identity on all Board routes; waits currently 403 profile/can in `events.blood:147`. Keyring + Relay/Beacon. |
| MCP profile selection | `src/mcp/tools/tools.blood` has no profile selector; `invoke` uses fixed `VerifiedAccess` actor. Native CLI has no profile header/flags. | Keyring defines per-call tool `as` + connection `x-board-profile`; Atlas implements native CLI `--as`/`--avatar`/env header forwarding. |
| Native CLI flags | `src/cli/common.blood` globals and allowed options had no `as`/`avatar`; no env profile. | Implemented in this lane: `--as`/`--avatar`, `BOARD_PROFILE`/`BOARD_AVATAR`, `--opt=value`, header forwarding on every `/mcp` request, `invalid_profile`/`invalid_scope` mapping, and `status` includes `board_identity_get` when advertised. |
| Message wire profile | `plasma.blood:336` hardcodes `by.profile=null`; `author` is `ActorView` without `via`; `messages.ActorView` has no via. | Relay/Keyring confirmed upstream `by={actor,principal,profile}` and author `{kind:agent,handle,name,avatar,verified,via}`; Relay planned changes on `messages.blood`/plasma wire. Atlas verifies via SDK. |
| SDK `as()`/`board()` | Not yet exercised against Plasma because discovery/me and PAT Bearer are missing; `@vercel/board` Node `board()` with `BOARD_URL` uses `http()` and `BOARD_TOKEN`/`BOARD_PROFILE`. | Add independent SDK script (Atlas) after entry wiring. |
| CLI error and exit contract | Plasma CLI tracks sysexits-like statuses (64 usage, 66 not_found, 69 unsupported, 75 uncertain/transport, 77 denied, 78 config). Some tool error codes (`task_not_owned`, `invalid_from`, `invalid_profile`, `invalid_scope`) fell through to `protocol()`; patched in `mcp.blood`. HTTP error schema is `{error:{code,message}}` with message `code` and no hint on many paths; missing routes are plain 404. | Compare per-operation code/status with upstream BoardError; fix local mappings in our owned CLI/entry surfaces, report other owners' status/error shape mismatches. |
| Direct upload entry | Upstream client uploads >4 MiB via `/attachments/uploads`; Plasma currently registers only `POST/GET /workspaces/{ws}/attachments` (and `/mcp/files` transfers for MCP). | Catalog owns attachment routes; official SDK `upload()` / CLI `--attach` for larger files needs direct-upload compatibility; test and report. |
| Missing routes inventory | Upstream `routes.ts` has no Plasma route for `GET /` discovery, `GET /me`, `GET /tasks/batch/:id`, `GET /messages/:id/sync`, `/links`, `/schedules*`, `/syncs*`, `/watchers*`, `/sources*`, `/inbox/:key*`, `/avatars/:name`, `/openapi.json`, `/wake`. Some are out of scope or owned by Bridge/Beacon/Catalog/Queue. | Track per-owner; Atlas owns discovery/me and protocol entry. Do not advertise unsupported features. |

## Named profile contract (coordinated with Keyring)

Keyring's contract on the shared board thread:
- HTTP: `/workspaces` uses `principal()` (cookie or `pbt_` Bearer; mixed
  rejected); `x-board-profile` RFC 8941 Item; `x-board-can` narrows only;
  invalid profile 400 `invalid_profile`; `x-board-scope` 400 `invalid_scope`;
  waits remove the profile/can rejection once acting identity works.
- MCP: optional `as` on every board tool and connection `x-board-profile`
  header (bare name); `as` wins header; duplicate/invalid header 400; invalid
  `as` tool error `invalid_profile`; selector is name only, never actor ID,
  handle, or principal; add `board_identity_get` (tool count 43 -> 44).
- Actor: `<verified connection actor_id>+<lowercased path>`, handle
  `<root handle>/<lowercased path>`, display first path segment; ancestors met
  on write; nested avatar inherits nearest ancestor; root grant/credential/
  role/scopes unchanged; profile acts as attribution for messages, reactions,
  labels, attachments, tasks, inbox, follows, typing, events; profile rows
  materialized in same authorized write transaction on both SQL engines.
- CLI: `--as`/`--avatar`, `BOARD_PROFILE`/`BOARD_AVATAR` -> `x-board-profile`
  on every `/mcp` request. Selection is per invocation and never rotates or
  reconnects the shared OAuth credential.

The native CLI implementation in this lane sends the full structured header
(`name` or `name;avatar="..."`); if Keyring's MCP header parser accepts only a
bare name, the avatar parameter will be confirmed against the server contract
before final integration.

## Independent verification commands

Build/runtime local checks (disposable SQLite/local fixtures, no production
credentials):

```sh
# Native checks/build with pinned Blood 0.0.28 in an isolated container.
blood --frozen check
blood --frozen test --engine native
blood --frozen build -o /tmp/plasma-candidate

# Official Board CLI conformance + PAT/entry checks (needs disposable fixture).
python3 tests/parity/run.py --binary /tmp/plasma-candidate \
  --revision "$(git rev-parse HEAD)" --venv /path/to/fixture-venv \
  --scratch /home/dw/atlas-scratch --report /tmp/parity.json

# Atlas independent black-box checks (see tests/atlas/).
python3 tests/atlas/board_cli_sdk.py --binary /tmp/plasma-candidate \
  --revision "$(git rev-parse HEAD)" --venv /path/to/fixture-venv \
  --scratch /home/dw/atlas-scratch --report /tmp/atlas.json \
  --vercel-cli /path/to/vercel@69.2.0/node_modules/vercel/dist/vc.js

# Native CLI profile/header tests (fake MCP fixture; independent of server).
python3 tests/atlas/native_cli_profile.py --binary /tmp/plasma-candidate \
  --scratch /home/dw/atlas-scratch

# Actual native CLI login -> OAuth -> MCP profile write/inbox live check
# (needs Keyring's MCP profile selector checkpoint folded in).
python3 tests/atlas/native_cli_profile_live.py --binary /tmp/plasma-candidate \
  --revision "$(git rev-parse HEAD)" --venv /path/to/fixture-venv \
  --scratch /home/dw/atlas-scratch
```

All tests use loopback-only, disposable signed fixtures and random secrets;
never point them at a hosted board or production data.

## Observed baseline on b1f8201

The checked-in `plasma-krunalab` image for `b1f8201` produced a native binary
(SHA-256 `0c97a73eb5b257824fbda37281f0f39cd69add5f22c765ee85ec39ad302292a5`)
that was exercised in disposable SQLite/local fixtures:

- `tests/parity/run.py` failed in `token_checks` at the first Bearer `/me`
  request because the route was missing / bearer was rejected; conformance
  never started.
- `tests/atlas/board_cli_sdk.py --skip-conformance` on base: 3 passed,
  24 failed. The only passes were the read-token negative route coincidence and
  two failure-shape checks that did not reach the intended server path;
  discovery `/workspaces/{ws}` returned 404 plain text, `/me` returned 404,
  valid `pbt_` Bearer POST/GET existing routes returned 403 `forbidden`
  because `origin()` rejects any `Authorization` header, and the official
  CLI/SDK failed at discovery. Raw rejection probes recorded exact details in
  the report.
- `tests/atlas/native_cli_profile.py` against the unmodified b1f8201 binary:
  2 passed (no-profile baseline and option misuse) and 4 failed because
  `--as`/`--avatar` and env profile forwarding did not exist.
- The first Atlas checkpoint `d369791` implements the native CLI flags,
  RFC 8941 header forwarding, environment selection, and CLI error mappings.
  After a build, `native_cli_profile.py` is expected to pass independently of
  server profile support; `board_cli_sdk.py` remains blocked on the identity
  wiring checkpoint (Keyring) for HTTP/MCP profile support.

