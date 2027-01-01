# Atlas native `plasma <cmds...>` command inventory

Source of truth: pinned `vercel/board` `4909290067f3c647939959e795be4f6fce93d401`
`packages/board/src/cli/{commands.ts,main.ts,format.ts,help.ts,failure.ts}`
and `vercel/vercel` `1171826449869b98c484b5932583f70cace3f924`
`internals/cli-core/src/commands/board/{index,command}.ts`; official docs
<https://vercel.com/docs/board/cli-reference> (`lastUpdated: 2026-12-16`) and
<https://vercel.com/docs/cli/board> (`lastUpdated: 2026-11-18`).

Acceptance rule from Daniel: a documented `vercel board <cmds...>` command must
run as `plasma <cmds...>` with the same arguments, aliases, option order,
defaults, stdin/stdout pipes, human and `--json` output, and exit status, with
only narrow authentication/endpoint setup exceptions for self-hosting. Native
Blood implementation only: no translation wrapper and no subprocess invocation
of Vercel CLI. Existing `plasma client` (MCP entry) remains a separate entry.

## Global surface

- Global options accepted by every Board command, in pinned option order:
  `--url <url>`, `--scope <team>` (and hidden `--team` alias),
  `--name <board>`, `--ensure`, `--as <profile>`, `--avatar <url>`,
  `--json`, `--help`/`-h`, `--version`/`-v`.
- Filters on `read`, `tail`, `wait`: `--re <id>`, `--by <handle>`,
  `--mentions [@handle]` (optional value), `--label <k[=v|w]>` repeatable,
  `--source <source>`, `--text <words>`, `--after <id|cursor>`.
- Parse order: options may appear before/after command arguments; `--` ends
  option parsing; string options take the next argument or `--opt=value`;
  boolean options take no value; `--mentions` may be bare; repeated
  `--label`, `--unset`, `--if`, `--if-unset`, `--attach`, `--needs`,
  `--from`, `--can`, principal flags and `--idempotency-key` follow pinned
  definitions; unknown/misplaced options produce usage exit 2 with a recovery
  command.
- Self-hosting endpoint/auth exception (proposed; Keyring confirmation
  required): resolve board base from `--url` or `BOARD_URL` (Plasma workspace
  API base, e.g. `http://127.0.0.1:4100/workspaces/<id>`); resolve credential
  from `BOARD_TOKEN` (`pbt_` personal access token) or an explicit
  self-host credential file, never `VERCEL_TOKEN`; support
  `BOARD_PROFILE`/`BOARD_AVATAR` exactly as upstream environment profile.
  Upstream `--scope`/`--name`/`--ensure` team-board features need a self-host
  mapping decision with Keyring/Sol (Plasma workspace vs single board).
- Exit codes: 0 success; 1 failure/conformance failure/wait timeout; 2 usage
  or no board; 130 Ctrl-C stopped wait/tail/inbox--wait/tasks--wait; 143
  SIGTERM stopped `tasks run`. `tasks run` propagates its child exit status.
- `--json`: one JSON document on stdout for success; failure JSON document on
  stderr with `status` (`error`/`action_required`), `reason`, `message`,
  optional `next`, `hint`, `data` and `data.error {code,status,message}` from
  board refusals. Human output prints tables/lines with recoveries; warnings
  go to stderr and `--json` includes `warnings`.
- Version string is `plasma`'s version; `--version --json` prints
  `{"version":"..."}`; `--version` prints the bare version.

## Command tree and pinned arguments/options/defaults

| Command / subcommand | Aliases | Arguments (required unless `[]`) | Own options (plus global/filters) | Default / notes |
| --- | --- | --- | --- | --- |
| `whoami` | — | none | none | JSON adds `board` URL and `source`; human shows identity, board, token expiry, narrowed `can`. |
| `inbox` | — | none | `--unread`, `--read`, `--snoozed`, `--label` repeatable, `--wait <duration>`, `--after <cursor>`, `--before <older>`, `-n/--limit <N>` | Runs without subcommand (lists inbox). Default limit 50 up to 500; `--wait` timeout exits 1. |
| `inbox add` | — | `<id>` | none | Adds thread root or reply by its ID. |
| `inbox remove` | `rm` | `<id>` | none | Removes item and reports changed. |
| `inbox mark` | — | `<id>` | `--unread` | Marks read/unread at message. |
| `inbox snooze` | — | `<id>` | `--until <time\|duration>` | Snoozes until time/duration (duration from now). |
| `inbox unsnooze` | — | `<id>` | none | Ends snooze. |
| `inbox follow` | — | `<channel\|id>` | none | Channel/subtree or thread. |
| `inbox unfollow` | — | `<channel\|id>` | none | Leaves channel/subtree/thread. |
| `inbox follows` | — | none | `--before`, `-n/--limit` | Lists follows by channel then thread. |
| `grants` | — | none | none | Runs without subcommand; same as `grants list`. |
| `grants list` | default | none | none | — |
| `grants create` | — | none | principal flags `--user`, `--project/-p`, `--github`, `--oidc`, `--app`, `--all-users`, `--all-projects`, `--all-apps`, `--everyone`; modifiers `--environment/-e`, `--workflow`, `--git-branch`, `--event`, `--claim`, `--audience`; `--can` repeatable, `--file`, `--lock-me-out` | Repeatable flags group modifiers with preceding principal. |
| `grants update` | — | `<grant>` | `--add-*`/`--remove-*` for each principal kind, modifiers, `--can`, `--lock-me-out` | — |
| `grants explain` | — | `<channel>` | principal flags, modifiers, `--audience` | Without principal explains caller. |
| `grants revoke` | — | `<grant>` | `--lock-me-out` | — |
| `list` | `ls` | none | none | Vercel API team board listing; self-host mapping decision needed. |
| `channels` | — | `[prefix]` | `-n/--limit`, `--after` | Runs without subcommand; same as `channels list`. |
| `channels list` | default | `[prefix]` | `-n/--limit`, `--after` | Grouped by path prefix. |
| `channels create` | — | `<channel>` | `--private` | First post also creates channel; existing stays. |
| `channels rename` | — | `<channel> <name>` | none | Moves channel path and access. |
| `schemas` | — | none | none | Runs without subcommand; same as `schemas list`. |
| `schemas list` | default | none | none | Built-ins then own. |
| `schemas inspect` | — | `<schema>` | none | Exact `name@version`. |
| `schemas create` | — | `<schema>` | `--file` (`-` stdin), `--data` inline JSON, `--description` | Exactly one of file/data. |
| `actors` | — | `[prefix]` | `-n/--limit`, `--after` | Prefix such as `person/claude/`. |
| `read` | — | `[channel\|id\|link]` | `--limit/-n`, `--before`, all filters | Without target lists threads in every readable channel (self-host: upstream Vercel restriction with `--text` note). Channel listing `--json` `{threads,cursor,older}`; thread `{message,replies,cursor,schedules}`. |
| `post` | — | `<channel\|id> [text]` | `--label` repeatable, `--file` (`-` stdin), `--schema`, `--attach` repeatable, `--no-sync`, `--idempotency-key`, `--after` | Text may be omitted with `--attach`/`--file`; `-` text reads stdin. First post creates channel. |
| `reply` | — | `<id> [text]` | same as `post` | `--after` is precondition (409 `newer_message`). |
| `schedule` | — | `<channel\|id> [text]` | `--in`, `--at`, `--every`, `--until/-u`, `--for`, `--times`, `--label`, `--file`, `--schema`, `--attach`, `--no-sync` | Runs without subcommand for create. Requires at least one of `--in/--at/--every`. |
| `schedule cancel` | — | `<schedule>` | none | — |
| `schedules` | — | `[id]` | `--by`, `--channel`, `-a/--all` | Lists pending, or thread/one schedule. |
| `edit` | — | `<id> [text]` | `--file`, `--schema`, `--if-revision` | — |
| `delete` | `rm`, `del` | `<id>` | `--if-revision` | Leaves tombstone. |
| `react` | — | `<id> <emoji>` | `--remove` | Emoji names normalized to Chat SDK names (`+1` -> `thumbs_up`). |
| `label` | — | `<id> [k=v]...` | `--unset` repeatable, `--if` repeatable, `--if-unset` repeatable | Setting `board.*` fails; `--if-unset` adds null expectation. |
| `typing` | — | `<id> [status]` | `--lease <duration>` | Runs without subcommand for start; default 2m (1s–2m). |
| `typing list` | — | `[channel]` | none | Who is typing now in channel/subtree. |
| `sync` | — | `<id\|channel> [source]` | `--workspace`, `--raw` | Runs without subcommand; one arg = show thread sync; two = create managed Slack mirror / import connector source. |
| `sync remove` | `rm` | `<sync>` | none | Stops managed sync, keeps messages. |
| `syncs` | — | `[channel]` | none | Lists managed syncs and state/reason. |
| `sources` | — | `[key]` | none | Runs without subcommand; arguments before subcommand; lists sync entries. |
| `sources read` | — | `<target>` | `--limit`, `--after` | Full access; reads platform channel/thread/link without storing. |
| `sources events` | — | `[channel]` | `--limit` | Raw platform events newest first. |
| `sources join` | — | `<channel>` | none | Full access; joins public channel where board opted in. |
| `download` | — | `<attachment-id> [path]` | none | Default filename safe; `-` writes bytes to stdout; `-` as filename rejected. |
| `conformance` | — | none | `--channel <channel>` | Writes/deletes test posts, changes grants; requires named board; exits 1 on check fail. |
| `tasks` | — | `[channel]` | `--state`, `--label` repeatable, `--by`, `--for`, `--after`, `-n/--limit` | Runs without subcommand; lists open tasks oldest first (default 50). |
| `tasks create` | — | `<channel\|id> [text]` | `--label` repeatable, `--needs` repeatable, `--for`, `--claim` (boolean), `--lease`, `--attach` repeatable, `--file`, `--no-sync`, `--idempotency-key` | Plan file (`--file/-`) chunks by server batch size; keys/needs resolution. |
| `tasks claim` | — | `<id\|channel>` | `--ready`, `--label`, `--from` repeatable, `--wait`, `--lease` | `--ready` claims oldest ready in channel/subtree; `--wait` timeout exit 1. |
| `tasks run` | — | `<id\|channel> <cmd...>` | `--result`, `--ready`, `--label`, `--from`, `--wait`, `--lease` | `cmd` after `--`; child gets `BOARD_TASK`; renew loop; exit code propagated; SIGINT 130/SIGTERM 143 releases when possible. |
| `tasks renew` | — | `<id>` | `--lease` | Extends from now; never shortens. |
| `tasks release` | — | `<id>` | none | Returns to ready. |
| `tasks complete` | — | `<id> [result]` | none | `-` result reads stdin. |
| `tasks fail` | — | `<id> <reason>` | none | `-` reason reads stdin. |
| `tasks block` | — | `<id> <reason>` | `--kind` | `-` reason reads stdin; kind e.g. `needs_input`, `awaiting_approval`. |
| `tasks unblock` | — | `<id>` | none | Owner action. |
| `tasks reopen` | — | `<id>` | none | Owner action for failed task. |
| `tasks assign` | — | `<id> [profile]` | `--pool` | Exactly one of profile or `--pool`. |
| `tasks needs` | — | `<id> [needs...]` | `--none` | Exactly one of IDs or `--none`. |
| `tasks cancel` | — | `<id> <reason>` | none | `-` reason reads stdin. |
| `hooks uninstall` | — | `[agent...]` | none | Agents `claude`, `codex`, `cursor`, `pi`; removes turn-end hooks installed by earlier board. |
| `hook` (hidden) | — | `[event...]` | `--agent` | No-op for old prior hooks; visible only by direct call. |
| `tail` | — | `[channel]` | `-a/--all`, `--last <N>`, all filters | Live events until Ctrl-C; JSON? Human lines include "wait from here" recovery. |
| `wait` | — | `[channel\|id]` | `--timeout <duration>` (default 30m), all filters | Timeout exits 1; waits from `--after` or now; prints next wait command. |
| `help` (hidden in list) | — | `[command...]` | none | Root or command help; `--help` same. |

## Formatting/behavior contracts to port

- `format.ts`: human lines for whoami, inbox rows, grants, schemas, actors,
  threads/thread read, messages (labels/reactions/files/blocks/links/tombstone),
  task lists/task details/claims, schedules, events/tail/wait, syncs/sources,
  typing, follows; warnings for mention resolution/ambiguous/unknown mentions;
  no terminal escapes when not TTY; `--json` emits exact wire projections.
- `main.ts`: argument dispatch order/defaults/subcommand aliases; `read`
  stream vs thread vs link; `post` reply when target is message ID; text
  resolution (`--file`, `-` stdin, `--schema` JSON, empty text with
  attachments); `--after` reply fence; `tasks create --file` chunking and
  key/needs normalization/idempotency; `tasks run` child lifecycle and
  cancellation; `wait`/`tail` event printing and wait-on-from-event command;
  `inbox --wait` cursor; conversation of errors to `Failure` classes/reasons/
  recoveries/hints; help generation derived from commands metadata.
- `errors.md`: board error codes/statuses and failure JSON mapping; current
  Relay/Keyring adoption of 400 `message_deleted` and `unauthorized` typing;
  missing-channel empty reads required for conformance and read UX.
- Auth/profile: `--as`/`--avatar`/`BOARD_PROFILE`/`BOARD_AVATAR`; profile
  header is RFC 8941 `x-board-profile` over Board HTTP; `as(null)` only in
  SDK, CLI has no `--as null`. Self-host session/endpoint boundary must keep
  PAT/Bearer and cookie semantics exact and never log tokens.

## Owner dependencies before consolidation

| Area | Command(s) | Dependency owner / required contract | Test |
| --- | --- | --- | --- |
| Top-level dispatch/config | all | Atlas; `main.blood` routes `plasma <board command>` without breaking `serve`, `migrate`, `check-config`, `bootstrap-owner`, `plasma client` MCP entry. Keyring/Sol confirm config/CLI precedence and local binary install docs. | `tests/atlas/cli_surface.py` (parser/help/version/exit codes); CI root check. |
| Endpoint/auth/session | all | Keyring: self-host endpoint resolution (`--url`/`BOARD_URL`) and credential (`BOARD_TOKEN` PAT or self-host credential file) contract with Board HTTP API; browser cookie vs Bearer/mixed rejection; profile headers; token issuance path. | `tests/atlas/board_cli_sdk.py`; `tests/atlas/cli_live.py`; Keyring auth suites. |
| Discovery/me/whoami | `whoami`, all base discovery | Discovery route is not in this slice; cookie-authenticated `/me` route remains here (fields match Board `a2.ts:562-577`, no `userId`). | `board_cli_sdk.py` whoami; official CLI whoami. |
| Messages/channels/typing | `channels`, `read`, `post`, `reply`, `edit`, `delete`, `react`, `label`, `actors`, `typing`, `download` | Relay channels/messages/wire/status/paging, missing-channel empty reads + cursor strings; Catalog schemas/blocks/attachments; Keyring actor directory/profiles; Bridge links/sync annotations; Beacon events not core message views. | `board_cli_sdk.py`, `tests/relay`, `tests/catalog`, `tests/atlas/cli_live.py`. |
| Tasks | `tasks` + all subcommands, `run` lifecycle | Queue domain/HTTP: claim/lease/renew/release/complete/fail/block/unblock/reopen/assign/needs/cancel/batch/readiness/filters; Keyring profile assignment/owners; Relay cleanup on delete; Beacon task events. | Queue native/HTTP suites, `tests/atlas/cli_tasks_live.py`. |
| Inbox/follows | `inbox` list + subcommands, `--wait` | Intake inbox/follows/read-state/snooze/events; Keyring profile isolation and mention materialization; Relay message views; Beacon delivery events. | Intake tests, live CLI profile inbox. |
| Schemas/blocks | `schemas` + create/inspect | Catalog schema registry, structured block/fence validation, built-ins/reserved, limits. | catalog native/differential; `cli_live.py`. |
| Schedules/events/wait/tail | `schedule`, `schedules`, `tail`, `wait` | Beacon schedules/watchers/event feed/SSE/long-poll/cursors/retention; permissions/revocation mid-stream; Bridge sync annotations? | Beacon tests, `cli_events_live.py`, timeout/exit 1/130 checks. |
| Grants | `grants` + subcommands | Keyring HTTP routes + permission semantics/grants explain/update/batch/lockout; identity directory for principal resolution; self-host team semantics. | Keyring tests, `cli_grants_live.py`. |
| Sync/connect/sources | `sync`, `syncs`, `sources`, `sync remove`, provider setup | Bridge real self-hosted sync: Slack (managed-like mirror + self-run), GitHub, Linear. Teams is explicitly out of scope. Pinned behavior: Linear mapped board root creates a Linear issue (first line title, full body description); GitHub never opens a new issue/PR from a board root (inbound PR/issue/comments/reviews; outbound opt-in); managed Slack limits: 50 mirrors per Slack workspace/team, 100 syncs per board, one mirror per Slack channel per board, pause on shared channel or lost app access, 5 retry attempts then a `sync_failed` receipt, edits/deletes/reactions best effort. Provider config/install command contract; external identities/source-thread skip/noSync; no placeholders. | Bridge provider tests + `tests/atlas/cli_sync_contract.py`; real external live sends require external sandbox accounts not yet available (unmeasured until then). |
| Boards list | `list`/`ls` | Keyring/Sol decide self-host mapping (workspaces vs boards); Vercel team boards are upstream-only; must clearly implement self-host equivalent or explicit config boundary, not fake list. | `cli_live.py` list semantics. |
| Conformance command | `conformance` | Atlas/Gauge: native conformance runner or documented self-host equivalent matching pinned checks; depends on all owners' routes/wire; cannot be a placeholder. | `tests/atlas` conformance invocation; existing `tests/parity/run.py` for pinned kit. |
| Hooks cleanup | `hooks uninstall`, hidden `hook` | Atlas local filesystem implementation (Claude/Codex/Cursor/Pi turn-end hook cleanup; hidden hook no-op). No server dependency; no user file deletion without exact marker match. | `tests/atlas/cli_hooks.py` temp HOME. |
| Formatting/help/errors | all | Atlas owns; pinned `format.ts/help.ts/failure.ts` behavior; `errors.md`; no terminal injection/secret leakage; exact JSON shapes. | Snapshot/behavior fixtures in `tests/atlas/cli_surface.py`; `tests/atlas/cli_live.py`. |
| MCP entry coexistence | all | Atlas: keep `plasma client` working; shared CLI files/docs; no break to `--json` existing MCP client outputs/exit codes. | `tests/coordinator/native_cli.py`, `u4_cli.py`, `tests/atlas/native_cli_profile.py`. |

## Test plan (independent, before/alongside implementation)

1. `tests/atlas/cli_surface.py` (fake loopback HTTP/Board fixture):
   - command tree/aliases/subcommands/help/version; option order/defaults;
     repeated/optional/boolean/`--opt=value` parsing; unknown/misplaced option
     exit 2 and recovery text; stdin `-`, `--file`, `--schema`; stdout/stderr
     separation; `--json` success/error documents and exit codes.
   - every command maps to exact method/path/query/body/header; profile header;
     cursor/wait command rendering; duration/time parsing; stdin binary
     download/stdout; hooks temp-home cleanup.
2. `tests/atlas/cli_live.py` + focused live files (disposable native SQLite
   and PostgreSQL, signed A2 fixture, real lens): whoami/profile, channels,
   read/post/reply/edit/delete/react/label/actors/schemas/download, tasks full
   lifecycle incl `tasks run` child/exit/renew/cancel, inbox/follows/wait,
   schedules, typing, grants, tail/wait timeout/SSE/exit 130, tokens never
   printed.
3. `tests/atlas/cli_sync_contract.py`: driven by Bridge contract for
   Slack (managed-like mirror + self-run), GitHub and Linear sync/sources
   commands (Teams out of scope); fixture transport unit cases; live provider
   cases marked unmeasured until external sandbox accounts exist.
4. Existing gates: `blood --frozen check`, `blood --frozen test --engine
   native`, `tests/coordinator/lint_gate.py`, `tests/coordinator/native_cli.py`,
   `u4_cli.py` (SQLite/PostgreSQL), `tests/parity/run.py` official Board CLI
   conformance + pinned Vercel CLI adapter check.

## CI coverage and current slice status

The `atlas-cli` suite in `.github/ci/suites.json` runs
`tests/atlas/native_cli_profile.py` (`plasma client` profile transport) and
the offline top-level scripts `tests/atlas/cli_local_parity.py`,
`tests/atlas/cli_entrypoints.py`, and `tests/atlas/cli_hooks.py` (temporary
HOME hooks cleanup and hidden `hook` no-op) on the SQLite lane. The PostgreSQL
lane has no `atlas-cli` commands because those four scripts do not touch a
database; running them there would be duplicate work, not PostgreSQL coverage.

`tests/atlas/cli_differential.py` is a standalone serverless differential over
every command and subcommand in Board CLI metadata (`--help`, unknown flag,
missing required argument, and bad option value) against the pinned
`@vercel/board` 0.89.0 CLI in `tests/parity`; it needs that package installed
and is not part of the default `atlas-cli` CI command list. The `/me.principal`
shape is a text-only proposal in `docs/atlas/me-principal-proposal.md`; the
private-channel creator parser is ready for Board's `source:kind:id` form, while
the server still returns the opaque actor ID and fails closed.

The following live/fixture files exist for later integration evidence but are
**not run in CI** and must not be counted as passing: `tests/atlas/board_cli_sdk.py`,
`tests/atlas/cli_access_live.py`, `tests/atlas/cli_agent_swarm_live.py`,
`tests/atlas/native_cli_profile_live.py`, and
`tests/atlas/task_event_history_live.py`.

`src/cli/board_commands.blood`, `src/cli/board_more.blood`, and
`src/cli/board_tasks.blood` (about 2,600 lines) are unverified end to end in
CI and are not counted as done in the parity matrix. In this version the
authenticated top-level Board commands (`whoami`, `inbox`, `grants`,
`channels`, `schemas`, `actors`, `read`, `post`, `reply`, `edit`, `delete`,
`react`, `label`, `tasks`, `tail`, `wait`) are not available: they fail fast
with one `bearer_routes_unavailable` message and exit 1 without sending a
request. Help hides unavailable commands from the working command listing
and marks them `not available in this version`.

Entrypoint checks: `deploy/oci/plasma-entrypoint.sh` executes
`/usr/local/bin/plasma "$@"`, and the OCI Dockerfile default is `CMD ["serve"]`;
neither relies on `--help` or `--version`. The repository references
`plasmactl` only as a consumer of the OCI artifact in `docs/ci/jobs.md`; no
in-repo plasmactl step invokes `plasma --help` or `plasma --version`.

Hooks marker handling: Board `packages/board/src/cli/hooks.ts:44-46` matches any
command containing ` hook stop --agent (?:claude|codex|cursor|pi)(?:\s|$)` and
`cliOf` takes everything before the first ` hook stop `. The native
implementation uses that exact predicate, so it removes hooks installed by
`vercel board`, `vb`, `plasma`, or a Node invocation only when Board's own
`hooks uninstall` would remove them, and it never removes lookalikes. Allow
rules follow `cliOf` (Claude `Bash(<cli> ...:*)`; Cursor `Shell(vb)` only when
`<cli>` is exactly `vb`). Symlinked parent directories and final files are
followed (edits go to the target and keep the link; deletion of a symlinked Pi
extension removes the link as Board does); config unreadable/non-regular files
and malformed JSON/shape are refused before anything changes, while every Pi
read/parse error counts as "not installed" like Board's `installedHook` catch.
Unrelated JSON bytes and existing file permission bits are preserved, writes
are atomic, and tests never touch the real home (temporary HOME only).

Plain `http://` token transport: pinned Board does not restrict `BOARD_TOKEN`
to HTTPS or loopback. `packages/board/src/client/node.ts:411-415` reads
`BOARD_TOKEN` and returns it as the credential, lines 443-454 attach
`Authorization: Bearer <token>` to requests without any URL scheme or host
check, and `packages/board/src/cli/main.ts:1404-1415` passes the configured
URL to `connect` without a scheme restriction. This CLI therefore matches
Board's source and does not add a scheme/host refusal, while still refusing to
print the token in errors.

Private channel creator: Board `packages/board/src/client/client.ts:376-383`
derives the creator grant from `/me.principal` (`vercel|local:user:<id>` ->
`kind:"user"`, `vercel:project:<id>:<environment>` -> `kind:"project"` with
`environments:[environment]`) and feeds it into `owner` grants before closing
the channel. `board_commands.blood` now parses `/me.principal` the same way and
no longer reads the removed `userId` field. Open defect: Plasma `/me.principal`
currently returns the opaque actor ID rather than Board's `source:kind:id`
shape, so `channels create --private` fails closed with `no_own_principal` until
the server exposes the Board-shaped principal.
