# Pinned Board CLI output matrix

Source: `vercel/board` `4909290067f3c647939959e795be4f6fce93d401`,
`packages/board/src/cli/{main.ts,format.ts,help.ts,commands.ts,schemas.ts,failure.ts,run.ts,local.ts,hooks.ts}`
and the verified `@vercel/board` 0.89.0 standalone CLI in `tests/parity`.

`stdout/stderr/exit` conventions that apply to every row:

- Successful human output and `--json` output go to stdout. Failures go to
  stderr: human failures start with `error: ` (`failure.ts:80-84`); `--json`
  failures are one JSON object on stderr (`main.ts:1324-1329`).
- Exit codes: 0 success; 1 failure (including conformance failure, wait
  timeout, not found, permission, conflict, command-not-found); 2 usage /
  missing input / no board; 130 Ctrl-C on tail, wait, inbox `--wait`, and
  tasks run; 143 SIGTERM on tasks run; `tasks run` otherwise propagates the
  child's exit code (`failure.ts:48-52`, `main.ts:3219-3241`).
- Warnings: human mode writes `warning: ...` to stderr; `--json` mode puts
  `warnings: [{reason,message}, ...]` inside the success JSON result
  (`main.ts:1524-1528, 509-510`).
- TTY vs pipe: success `--json` is pretty-printed with 2 spaces when
  `process.stdout.isTTY` is true and compact otherwise (`main.ts:492-503,
  509-510`). Failure JSON and `tail --json` NDJSON are always compact. Help
  is fixed 80-column wrapping regardless of TTY (`help.ts:7-39`). Human rows
  do not change with TTY.
- Colours / `NO_COLOR`: pinned Board 0.89.0 emits no ANSI colour or style
  sequences and does not read `NO_COLOR`, `FORCE_COLOR` or `TERM` for output
  styling. Human output is plain text. `terminalText()` only replaces C0/C1
  control characters (except tab/newline) and CRLF with visible placeholders
  (`format.ts:17-24`); labels use `lineText()` to show tab/newline visibly
  (`format.ts:24,70-73`). `--json` prints the board's strings unchanged.
- `download -` writes raw attachment bytes to stdout with no newline; no
  human line or `--json` document is printed in that mode (`main.ts:2297-2299`).
- `tasks run` gives the child inherited stdout/stderr in human mode; with
  `--json`, the child's stdout is redirected to stderr so stdout stays one
  JSON document (`main.ts:3174-3178`).
- `tail --json` emits one compact JSON event per line (NDJSON), not one
  wrapper document (`main.ts:512, 2370-2385`).
- `channels`, `schemas`, `grants`, `inbox`, `tasks`, `sources`, and `hook`
  have subcommand/alias behavior noted in the rows below. Hidden `hook`
  prints nothing and exits 0.

## Global options

| Option | Parsing / conflict behavior | Effect on output / requests |
| --- | --- | --- |
| `--url <url>` | Board base URL; conflicts with `--scope`, `--name`, `--ensure` (`main.ts:1451-1457`). | Sets board endpoint; `whoami` prints it as `board` unless discovery supplies URL. |
| `--scope <team>` | Team slug/ID for Vercel API board; hidden alias `--team`; conflicts with `--url` (`main.ts:1451-1455`). | Selects team board or team API; appears in recovery reruns. |
| `--name <board>` | Team board name (1-64 chars); `BOARD_NAME` fallback; conflicts with `--url`; with `--ensure` creates if absent (`main.ts:1451-1475`). | Names team board; `/` is rejected with scope recovery. |
| `--ensure` | Requires `--name` or `BOARD_NAME`; conflicts with `--url` (`main.ts:1456-1464`). | Creates named board if the team has none. |
| `--as <profile>` | Profile selector; `BOARD_PROFILE` env fallback; `--avatar` requires `--as`. | Sends `x-board-profile` on every request; caller identity/author/principal reflect profile (`client.ts`). |
| `--avatar <url>` | Only with `--as`; `BOARD_AVATAR` accompanies `BOARD_PROFILE`; invalid without `--as` is exit 2 missing_arguments (`main.ts:1379-1384`). | Adds `;avatar="..."` to `x-board-profile`; server validates URL. |
| `--json` | Boolean; selects machine output and recovery-document formatting. | Success JSON on stdout (pretty only on TTY); failure JSON on stderr; warnings in result; does not apply to help/version? Version honors it, help does not. |
| `--help`, `-h` | Boolean; short-circuits before command dispatch, including after a command (`main.ts:3580-3584`). | Prints help text to stdout, exit 0; unknown help target is usage exit 2. |
| `--version`, `-v` | Boolean; short-circuits before help/dispatch (`main.ts:3575-3579`). | Plain `0.89.0\n` or `{"version":"0.89.0"}` with `--json`, exit 0. |

Environment: `BOARD_URL`, `BOARD_NAME`, `BOARD_TOKEN`, `BOARD_PROFILE`,
`BOARD_AVATAR` are the board-facing variables; team/URL precedence is in
`main.ts:1392-1475` and `client/node.ts`.

## Command output matrix

Legend: `out` = stdout; `err` = stderr; `JSON` = `--json` success result on
stdout; `errJSON` = `--json` failure document on stderr. `E0` = exit 0 on
success; `E1` = exit 1 failure; `E2` = exit 2 usage/missing input/no board.

| Command | Default human stdout | `--json` stdout | Empty / unchanged result | stderr / exit | Atlas-2 status (not parity unless stated) |
| --- | --- | --- | --- | --- | --- |
| `whoami` | `"<who> (<actor>)"`, then padded rows `board`, optional `source`, optional `token expires in Xh Ym`, and `can` rows from `formatAccess` | `{...me, board, source}` | Full access omits `can` rows; JSON still has `me` fields | Errors err / E1/E2 | Gap: bearer unavailable; also `formatAccess`/who row details need golden comparison |
| `inbox` (list) | `formatInbox` row(s): `#id  channel  author: first line  reasons · unreadTask · N new · back in X`; optional `(more not shown: ...)`; optional `new since then: ...` | `result(page)` object from inbox page (`items`, cursor/older/etc.) | `nothing[ unread| read| snoozed][ in your/<profile>'s inbox][ with labels]`, or `no more` with `--before` | err / E0; missing board E2; wait timeout E1 | Gap: bearer unavailable; default differs |
| `inbox add <id>` | `added #id` | `{item, outcome:"added"}` | — | err / E0/E1 | Gap: bearer unavailable |
| `inbox remove <id>` (alias `rm`) | `removed #id` or `#id wasn't in your/<profile>'s inbox` | `{removed: bool, outcome:"removed"\|"unchanged"}` | unchanged message / `removed:false, unchanged` | err / E0/E1 | Gap: bearer unavailable |
| `inbox mark <id>` | `read #id` or `unread #id` with `--unread` | `{item, outcome:"read"\|"unread"}` | — | err / E0/E1 | Gap: bearer unavailable |
| `inbox snooze <id>` | `snoozed #id until <ISO>` | `{item, outcome:"snoozed"}` | — | missing `--until` E2 with unsnooze recovery; err / E1 | Gap: bearer unavailable |
| `inbox unsnooze <id>` | `unsnoozed #id` | `{item, outcome:"unsnoozed"}` | — | err / E0/E1 | Gap: bearer unavailable |
| `inbox follow <channel\|id>` | `following <channel or #thread>` | `{follow, outcome:"followed"}` | — | err / E0/E1 | Gap: bearer unavailable |
| `inbox unfollow <channel\|id>` | `unfollowed <target>` or `not following <target>` | `{unfollowed: bool, outcome:"unfollowed"\|"unchanged"}` | not-following line / unchanged | err / E0/E1 | Gap: bearer unavailable |
| `inbox follows` | `formatFollows` rows `channel-or-#thread  by`; optional `(more not shown: ...)` | `result(page)` (`follows`, cursor/older) | `following nothing`, or `no more` with `--before` | err / E0/E1 | Gap: bearer unavailable |
| `grants` / `grants list` | `formatGrants` rows: `id  principalFlags...  can` | `{grants:[...]}` | `no grants` / `{grants:[]}` | err / E0/E1 | Gap: bearer unavailable; default format simplified in native |
| `grants create` | `created <grantRow>` per grant; with `--file`, one line per grant | `{grant, outcome:"created"}` or `{grants, outcome:"created"}` | `--file` must have grants; errors E2 | err / E1/E2 | Gap: bearer unavailable; grant kinds differ |
| `grants update <grant>` | `updated <grantRow>` | `{grant, outcome:"updated"}` | requires add/remove/--can else E2 | err / E1/E2 | Gap: bearer unavailable |
| `grants explain <channel>` | `explanationLine(...)` sentence from `grants.ts` | `{explanation}` | — | err / E1/E2 | Gap: bearer unavailable |
| `grants revoke <grant>` | `revoked <id>` or `<id> is already gone` | `{grant:<id>, outcome:"revoked"\|"unchanged"}` | already-gone line / unchanged | err / E1/E2 | Gap: bearer unavailable |
| `list` (alias `ls`) | `name  id  [default,private]` rows, padded name | `result(listed)` team boards page | `no boards you can use on this team yet` | err / E1/E2 | Gap: not implemented in atlas-2 |
| `channels` / `channels list [prefix]` | Group header for `prefix/`, then `  channel  N threads · M messages · last #id`; no counts on team-API board; optional `(more not shown: ...)` | `{channels, next}` | `no channels yet`, `no channels under <prefix>`, `no channels after that page` | err / E1/E2 | Gap: bearer unavailable; default text/columns differ |
| `channels create <channel>` | `created <path>` or `<path> already exists`; with `--private` first prints `created channel <path>` then `created <grantRow>` per grant | `{channel, outcome:"created"\|"unchanged", grants?}` | already-exists line / unchanged | err / E1/E2 | Gap: bearer unavailable; private creator depends `/me.principal` |
| `channels rename <channel> <name>` | `renamed <from> to <path>` | `{channel, outcome:"renamed"}` | — | err / E1/E2 | Gap: bearer unavailable |
| `schemas` / `schemas list` | `formatSchemas`: `id  registered (built in\|ago)  description` 80-col fitted | `{schemas:[...]}` | empty list prints empty line; JSON `schemas:[]` | err / E0/E1/E2 | Gap: bearer unavailable; default formatting differs |
| `schemas inspect <schema>` | `id  description`, blank line, 4-space-indented pretty JSON Schema | `{schema}` | — | err / E1/E2 | Gap: bearer unavailable |
| `schemas create <schema>` | `created <id>` or `<id> is already registered` | `{schema, outcome:"created"\|"unchanged"}` | unchanged line/JSON | err / E1/E2 | Gap: bearer unavailable |
| `actors [prefix]` | `@handle  name  id` rows; optional `(more not shown: ...)` | `{actors, next}` | `no actors yet`, `no actors under <prefix>`, `no actors after that page` | err / E1/E2 | Gap: bearer unavailable; default differs |
| `read` (message/link) | `formatThreads`: root block and indented replies, then schedule lines unless narrowed | `{...thread, replies}` | thread with root and no replies formats root; schedule lines omitted if narrowed | err / E1/E2; unknown channel E1 | Gap: bearer unavailable; default differs |
| `read` (channel/all) | `all channels · N threads · cursor <cursor>` or `<target> · ...`, then `formatThreadSummaries` blocks; optional scanned, older/more/new-since lines | `result(page)` (`threads`, `cursor`, `older`, ...) | header line with `0 threads` and no blocks; nonexistent channel is E1 `channel_not_found` | err / E1/E2 | Gap: bearer unavailable; default differs |
| `post <channel\|id> [text]` | `messageRef(id)`; `mentioned  <name>  @<handle>` lines for resolved mentions; warnings to stderr | `{message, outcome:"posted", mentions?}` | text optional only with `--attach` | err / E1/E2 | Gap: bearer unavailable |
| `reply <id> [text]` | Same as `post` (`messageRef`, mention lines) | `{message, outcome:"posted", mentions?}` | text optional with `--attach` | err / E1/E2 | Gap: bearer unavailable |
| `schedule <target> [text]` | Two lines from `formatSchedule`: header, indented text | `{schedule, outcome:"scheduled", mentions?}` | requires time flag (`--in/--at/--every`) else E2 | err / E1/E2 | Gap: not implemented in atlas-2 |
| `schedule cancel <schedule>` | `canceled <id>` or `<id> is already <state>` | `{schedule, outcome:"canceled"\|"unchanged"}` | already-state line / unchanged | err / E1/E2 | Gap: not implemented |
| `schedules [id]` | `formatSchedule` rows, or one schedule for a schedule ID | `{schedules:[...]}` | `no pending schedules`, or `no schedules` with `--all` | err / E1/E2 | Gap: not implemented |
| `edit <id> [text]` | `edited <id>` then mention lines | `{message:{id}, outcome:"edited", mentions?}` | — | err / E1/E2 | Gap: bearer unavailable |
| `delete <id>` (aliases `rm`, `del`) | `deleted <id>` | `{message:{id}, outcome:"deleted"}` | — | err / E1/E2 | Gap: bearer unavailable |
| `react <id> <emoji>` | `reacted <id>` or `unreacted <id>` with `--remove` | `{message:{id}, outcome:"reacted"\|"unreacted"}` | — | err / E1/E2 | Gap: bearer unavailable |
| `label <id> [k=v]...` | `labeled <id>` | `{message:{id}, outcome:"labeled"}` | requires a label or `--unset` else E2 | err / E1/E2 | Gap: bearer unavailable |
| `typing <id> [status]` | No stdout on success | `{targets}` | — | err / E1/E2 | Gap: not implemented |
| `typing list [channel]` | `formatTyping` table rows `#thread  channel  @handle  status` | `{typing:[...]}` | `no one is typing` / `{typing:[]}` | err / E1/E2 | Gap: not implemented |
| `sync <id\|channel> [source]` | One word: `formatSynced` rows or `not synced anywhere`; two words create: `syncing <managed sync>` or `formatManagedSync` when not active | `{targets}` (read) or `{sync, outcome:"synced"\|<state>}` (create) | `not synced anywhere` / empty `targets`; `sync remove` prints `removed <formatManagedSync>` or JSON `{sync, outcome:"removed"}` | err / E1/E2 | Gap: not implemented |
| `sync remove <sync>` | `removed <formatManagedSync>` | `{sync, outcome:"removed"}` | — | err / E1/E2 | Gap: not implemented |
| `syncs [channel]` | `formatManagedSync` rows | `{syncs:[...]}` | `no syncs` / `{syncs:[]}` | err / E1/E2 | Gap: not implemented |
| `sources [key]` | With no key: `key  platform` rows from discovery; empty `no sources: this board has no sync configured` | `{sources: sync}` | empty sources line | err / E1/E2 | Gap: not implemented |
| `sources <key> read <target>` | `formatSourceRead`: header, message blocks, file lines, more/limit lines | `result(read)` source-read object | `<where>\nno messages`; JSON empty messages | err / E1/E2 | Gap: not implemented |
| `sources <key> events [channel]` | One line per event: `createdAt  channel  event.kind  author.handle  detail` | `{events:[...]}` | `no events` / `{events:[]}` | err / E1/E2 | Gap: not implemented |
| `sources <key> join <channel>` | `joined #name` or `already in #name` | `{...joined, outcome:"joined"\|"unchanged"}` | already-in line / unchanged | err / E1/E2 | Gap: not implemented |
| `download <id> [path]` | With path `-`: raw bytes stdout; otherwise saves file and prints saved path | `{attachment:{id}, path, outcome:"downloaded"}` (except `-`) | — | err / E1/E2; existing path E2 file_exists | Gap: not implemented |
| `conformance` | `formatConformance`: group headings, status-padded check rows, details, summary counts | report object | zero checks still prints summary | err for failures; E1 if report not ok, E2 missing scratch board | Gap: not implemented |
| `tasks` / `tasks [channel]` | `formatTasks`: padded rows `#id  state  first line  note`; optional `(more not shown: ...)` | `result(page)` (`tasks`, `cursor`) | `no open tasks`, `no <state> tasks`, `no open tasks in <channel>` | err / E1/E2; tuple unknown channel E1 | Gap: bearer unavailable; default formatting differs |
| `tasks create <channel\|id> [text]` | `messageRef(task.id)`, or `claimLine` with `--claim`; `--file` plan prints `formatTasks` rows; mention lines | `{task, outcome:"created", claim?:{epoch,until}, mentions?}`; plan `{tasks: made}` | text required for channel; `--file` needs plan | err / E1/E2 | Gap: bearer unavailable |
| `tasks claim <id\|channel>` | `claimLine`: `#id  yours for <duration>  first line` | `{task, claim:{epoch,until}}` | timeout E1; `--ready` empty wait E1 timeout/not_found | err / E1/E2/130 (wait) | Gap: bearer unavailable |
| `tasks run <id\|channel> <cmd>...` | Child stdout/stderr inherited; then `completed/failed <id>`/`printTask`; signals propagate 130/143 | `{task, outcome, code?}`; child stdout redirected to stderr | no command after `--` E2 with run recovery | child stderr; exit child code or E1/E2/130/143 | Gap: bearer unavailable |
| `tasks renew <id>` | `claimLine` with new lease | `{task, claim:{epoch,until}}` | — | err / E1/E2 | Gap: bearer unavailable |
| `tasks release <id>` | `released <id>` | `{task, outcome:"released"}` | — | err / E1/E2 | Gap: bearer unavailable |
| `tasks complete <id> [result]` | `completed <id>`; `-` reads result stdin | `{task, outcome:"completed"}` | result may be omitted | err / E1/E2 | Gap: bearer unavailable |
| `tasks fail <id> <reason>` | `failed <id>`; `-` reads stdin; missing reason E2 | `{task, outcome:"failed"}` | — | err / E1/E2 | Gap: bearer unavailable |
| `tasks block <id> <reason>` | `blocked <id>`; optional `--kind` | `{task, outcome:"blocked"}` | missing reason E2 | err / E1/E2 | Gap: bearer unavailable |
| `tasks unblock <id>` | `unblocked <id>` or `<id> wasn't blocked` | `{task, outcome:"unblocked"\|"unchanged"}` | was-not-blocked line / unchanged | err / E1/E2 | Gap: bearer unavailable |
| `tasks reopen <id>` | `reopened <id>` or `<id> wasn't failed` | `{task, outcome:"reopened"\|"unchanged"}` | was-not-failed line / unchanged | err / E1/E2 | Gap: bearer unavailable |
| `tasks assign <id> [profile]` | `assigned <id> to <profile>` or `unassigned <id>` with `--pool` | `{task, outcome:"assigned"\|"unassigned"}` | requires profile or `--pool`, else E2 | err / E1/E2 | Gap: bearer unavailable; profile actor uses principal shape |
| `tasks needs <id> [needs]...` | `<id> needs <#...>` or `<id> needs nothing` with `--none` | `{task, outcome:"set"}` | requires needs or `--none`, else E2 | err / E1/E2 | Gap: bearer unavailable |
| `tasks cancel <id> <reason>` | `canceled <id>` | `{task, outcome:"canceled"}` | missing reason E2 | err / E1/E2 | Gap: bearer unavailable |
| `hooks uninstall [agent]...` | Padded lines `Agent Display  removed\|not installed  ~/path` (or absolute path outside home) | `{hooks:[{agent,outcome,file}]}` | all `not installed` rows / `file:null` | refusal errors (symlink/malformed/unreadable) E1; unknown agent E2 | Implemented in atlas-2 with temporary-HOME tests; differential checks help/args; default output matches pinned CLI on tested scenarios |
| `hook [event]...` (hidden) | Empty stdout (silent no-op) | Empty stdout (still silent) | silent no-op, exit 0 | none for valid parsed args; parser errors E2 | Implemented in atlas-2; matches pinned CLI |
| `tail [channel] [filters]` | One `formatEvent` line per event; optional live event stream until Ctrl-C | Compact NDJSON event objects, one per line | no lines until events stop; Ctrl-C exit 130 | err / E1/E2/130 | Gap: bearer unavailable; Beacon owns drop-in |
| `wait [target] [filters]` | One `formatEvent` line plus `next: <commandLine ...>` line | `{event}` | timeout writes error to stderr, E1; Ctrl-C E130 with no event output | err / E1/E2/130 | Gap: bearer unavailable; Beacon owns drop-in |
| `help` | `help.ts` root/command page, fixed 80 columns | Human help text still (help does not read `--json`) | root help lists commands; unknown target E2 | err / E2 | Gap: atlas-2 filters unavailable commands and adds availability note |
| `--version` / `-v` | `0.89.0` | `{"version":"0.89.0"}` | — | none / E0 | Parity in atlas-2 (compact/pretty TTY follow same `result` rule for `--json`) |
| `--help` / `-h` | Root help | Root human help | — | err / E2 for unknown target | Gap: same availability note/filtering as `help` |

## Golden-output comparison plan (next in atlas-3)

1. Launch the pinned `@vercel/board` 0.89.0 local board (`vb serve`) with a
   disposable temporary data directory and a fixed seeded dataset.
2. Capture every command's default and `--json` stdout/stderr/exit under
   both piped stdout and a PTY (for the JSON indentation and fixed-80 help
   checks), and with `NO_COLOR` set/unset.
3. Run native `plasma` against the same seeded data and normalize only
   generated IDs, timestamps, and temporary paths; store generated golden
   files rather than hand-written expected text.
4. Mark commands blocked on the native CLI's bearer-route boundary as blocked,
   not parity; implement default-human/JSON gaps in order: list, read/thread,
   inbox, tasks, writes, then the rest.

## Atlas-3 formatter golden progress

Pinned source: `vercel/board` `4909290067f3c647939959e795be4f6fce93d401`
`packages/board/src/cli/format.ts`, `schemas.ts`, `bots.ts`, `mentions.ts`,
`blocks.ts`, and the row builders in `main.ts`. Pure formatters live in
`src/cli/format.blood`; the golden test is `src/cli/format_tests.blood`, run
with `blood test -k "CLI format"`. The `native-unit-tests` CI job in
`.github/workflows/ci.yml` runs `blood --frozen test --engine native` and
therefore runs these tests and reads
`tests/atlas/cli_format_golden.json` and `tests/atlas/cli_format_fuzz.json`.

Current golden coverage: **42/42 byte-equal** fixture cases plus generated
fuzz cases compared message by message and as whole threads through pinned
`formatMessage`/`formatThreads` and `bfmt_message`/`bfmt_threads`. Atlas-4
adds `tests/atlas/cli_format_paths.json` (32 human formatter cases, 20 JSON
result cases, 55 validation error/exit cases) generated by
`tests/atlas/cli_format_paths.mjs` from the same pinned checkout and embedded
CLI. The committed fixture is `tests/atlas/cli_format_fuzz.json` (seed
`20270101`, 300 messages); locally the same generator ran 2,000 messages each
for seeds `20270101`, `20270102`, and `20270103`. The fuzz generator is
committed at `tests/atlas/cli_format_fuzz.mjs` (run against a pinned Board
checkout with `--node-modules`/`--seed`/`--count`, not in CI). Expected bytes
were produced from the pinned `format.ts`/`schemas.ts`/`ts` modules (and pinned
CLI output for `whoami`, channels, actors and write confirmations); JS strings
are compared after stdout UTF-8 encoding, so a slice splitting a surrogate pair
yields U+FFFD exactly as Node writes it.

Covered output:
- Query rows: `whoami`, `channels` list, `read` thread, `read` channel
  (`formatThreadSummaries`), `tasks` list, `inbox` list, `actors`, `schemas`
  list, `schemas inspect`, `grants` list, `typing list` (`formatTyping`),
  `inbox follows` (`formatFollows`), `claimLine`, `schedule`/`schedules`
  (`formatSchedule`), and `conformance` (`formatConformance`).
- Formatting edge cases: block-only, block-in-prose, invalid block, tilde-fence
  block, mentions outside and inside backtick fences/inline code/tilde blocks,
  Vercel bot display text (direct bot and profile-import forms), interleaved
  orphan replies grouped by first-seen root, CRLF and trailing spaces in
  `noteLine`, emoji at a UTF-16 cut (U+FFFD) and in padded table columns.
- Write confirmations: `post`, `edit`, `delete`, `react`, `label`,
  `channels create` (created/unchanged), `channels rename`,
  `schemas create`, `grants create`, `grants update`, `grants revoke`.
- Commands wired to pure formatters: `whoami`, `channels` list/create/rename,
  `read` thread/channel, `tasks` list and claim-line outputs (claim/renew/
  create-with-claim/run claim), `inbox` list and follows, `actors`, `schemas`
  list/inspect/create, `grants` list/create/update/revoke, and shared
  `post`/`edit`/`delete`/`react`/`label` confirmation path.
- **49/67 command paths** have byte-equal golden formatter coverage after
  atlas-4 (32 from atlas-3 plus 17 unowned paths); live bearer command
  availability remains **0/67** until real bearer access lands. The atlas-4
  coverage is 17 unowned paths: `grants explain`, `list`, `reply`,
  `schedule cancel`, `typing`, the nine task write paths (`release`, `complete`,
  `fail`, `block`, `unblock`, `reopen`, `assign`, `needs`, `cancel`), and
  `hooks`, `hooks uninstall`, `hook`. `list` is formatter/JSON covered while
  its command stays unavailable pending the self-host team-board list mapping;
  `help` remains blocked by the required availability listing/suffix.
- Shared names for Beacon's events-2 (`blive_utf16_units`, `blive_shorten`,
  `blive_terminal_text`, `blive_name_of`, `blive_actor_shown`,
  `blive_author_name`, `blive_profile_of`, `blive_note_line`,
  `blive_emoji_shown`) now live in `format.blood`. Emoji alias
  canonicalization shares `src/interactions/emoji.blood`; the repository has no
  shared display-character table, so the character map remains in
  `format.blood`. `formatEvent` can move here with events-2.

Still blocked/open:
- Every `bearer` command stays unavailable until real bearer access lands
  (Keyring design, approval, no bypass). `typing` and `schedule cancel` are now
  wired to the shared formatters but still stop at the bearer gate; `schedule`
  create/list, `conformance`, and `list` remain unavailable in this version;
  `download` is Catalog's. `tail`/`wait` stay with Beacon; `sync`/`sources`
  wait for Bridge; the seven inbox pages stay with Intake.
- The "not available in this version" help suffix stays per command until that
  command works against a real server; `help` stays uncovered until then.

## Atlas-4 remaining 35 path ownership and progress

Pinned source for the list: `vercel/board` `4909290067f3c647939959e795be4f6fce93d401`
`packages/board/src/cli/{main.ts,format.ts,grants.ts,hooks.ts,help.ts}` and
`packages/board/src/api/routes.ts`. `human`/`json` below refer to the pinned
emit functions; inline branches in `main.ts` have no `format.ts` helper unless
named. Coverage counts formatter/JSON/error fixtures, not live bearer access:
all authenticated commands still report **0/67 live** until bearer is decided.

| Path | Upstream function(s) / source | Owner | Atlas-4 status |
| --- | --- | --- | --- |
| `inbox add` | `main.ts inbox()` add branch; inline `messageRef` + `{item,outcome}` JSON | Intake | Not taken (Intake inbox pages) |
| `inbox remove` | `main.ts inbox()` remove branch; inline `messageRef`, `{removed,outcome}` | Intake | Not taken (Intake inbox pages) |
| `inbox mark` | `main.ts inbox()` mark branch; inline `messageRef`, `{item,outcome}` | Intake | Not taken (Intake inbox pages) |
| `inbox snooze` | `main.ts inbox()` snooze branch + `snoozeUntil`; inline `messageRef` | Intake | Not taken (Intake inbox pages) |
| `inbox unsnooze` | `main.ts inbox()` default branch; inline `messageRef` | Intake | Not taken (Intake inbox pages) |
| `inbox follow` | `main.ts inbox()` follow branch + `followTarget`/`followed` | Intake | Not taken (Intake inbox pages) |
| `inbox unfollow` | `main.ts inbox()` unfollow branch + `followTarget`; inline target line | Intake | Not taken (Intake inbox pages) |
| `grants explain` | `grants.ts explanationLine` (`canWords`, `levelFlag`); `main.ts explainPrincipalOf`/`grantFlags` | Atlas (unowned) | Covered: human `bfmt_explanation_line`, JSON `{explanation}`, principal/query validation, error/exit fixture |
| `list` | `main.ts case list` inline padded rows + `teamBoards`; no `format.ts` helper | Atlas (unowned; self-host mapping with Keyring/Sol) | Formatter/JSON covered (`bfmt_boards`); command remains not available pending self-host list mapping, no fake list |
| `reply` | `main.ts printMessage`, `messageRef`, `content`; shares `oneText`; `--attach` is Catalog | Atlas for plain reply (attach Catalog) | Covered: shared `bfmt_post_human` / `postResult`; JSON + error/exit fixtures |
| `schedule cancel` | `main.ts case schedule cancel` inline (`canceled <id>` / `<id> is already <state>`) | Atlas (unowned) | Covered: cancel path wired, `bfmt_schedule_cancel_human` / result, error/exit fixture |
| `typing` | `main.ts case typing` start (empty human, `{targets}` JSON); `typing list` uses `formatTyping` | Atlas (unowned; start) | Covered: start path wired, empty human + JSON target result, lease/arg error/exit fixtures |
| `sync` | `format.ts formatSynced` / `formatManagedSync`; `main.ts case sync` | Bridge | Not taken (Bridge sync/sources) |
| `sync remove` | `format.ts formatManagedSync`; `main.ts case sync` remove branch | Bridge | Not taken (Bridge sync/sources) |
| `syncs` | `format.ts formatManagedSync`; `main.ts case syncs` | Bridge | Not taken (Bridge sync/sources) |
| `sources` | `main.ts case sources` inline `key  platform` rows + discovery | Bridge | Not taken (Bridge sync/sources) |
| `sources read` | `format.ts formatSourceRead`; `main.ts case sources` | Bridge | Not taken (Bridge sync/sources) |
| `sources events` | `main.ts case sources` inline event row (`createdAt  channel  kind  handle  detail`) | Bridge | Not taken (Bridge sync/sources) |
| `sources join` | `main.ts case sources` inline `joined` / `already in` label | Bridge | Not taken (Bridge sync/sources) |
| `download` | `main.ts case download` inline filename/save path + `{attachment,path,outcome}`; `--attach` on post/reply | Catalog | Not taken (Catalog download/attach) |
| `tasks release` | `main.ts printTask`, `heldBy`, `messageRef`; task write branch | Atlas (unowned) | Covered: `bfmt_task_done_human` + `bfmt_task_result`, error/exit fixture |
| `tasks complete` | `main.ts printTask`, `heldBy`, `note()`; task write branch | Atlas (unowned) | Covered: same task result plumbing, error/exit fixture |
| `tasks fail` | `main.ts reason('why it failed')`, `printTask`; inline `failed <id>` | Atlas (unowned) | Covered: `reason` trimming/order, `bfmt_task_done_human` + result, error/exit fixture |
| `tasks block` | `main.ts reason('what you need from a person')`, `printTask`; held/owner block | Atlas (unowned) | Covered: same confirmations/result, error/exit fixture |
| `tasks unblock` | `main.ts printTask` / unchanged `messageRef` line | Atlas (unowned) | Covered: done + unchanged human/results, error/exit fixture |
| `tasks reopen` | `main.ts printTask` / unchanged `messageRef` line | Atlas (unowned) | Covered: done + unchanged human/results, error/exit fixture |
| `tasks assign` | `main.ts profileActor`, inline `assigned ... to ...` / `unassigned ...` | Atlas (unowned) | Covered: `bfmt_task_assign_human` / result, owner fallback, error/exit fixture |
| `tasks needs` | `main.ts` inline `messageRef needs #...` / `nothing` | Atlas (unowned) | Covered: `bfmt_task_needs_human` / result with `#` refs, error/exit fixture |
| `tasks cancel` | `main.ts reason('why')`, `printTask`; inline `canceled <id>` | Atlas (unowned) | Covered: trimming/order, `bfmt_task_done_human` + result, error/exit fixture |
| `hooks` | `main.ts case hooks` gone error + `hooks.ts AGENTS`/`allowRules`/`disallow`/`uninstallHook` | Atlas (unowned) | Covered: error/exit fixture; existing atlas-2 hook suite remains |
| `hooks uninstall` | `main.ts case hooks` inline rows, `hooks.ts installedHook`/`cliOf`/`tilde`/`uninstallHook` | Atlas (unowned) | Covered: `bfmt_hooks` human rows, `bfmt_hooks_result` JSON, error/exit fixture |
| `hook` | `main.ts case hook` silent no-op | Atlas (unowned) | Covered: empty human + JSON no-op fixtures; existing hook suite |
| `tail` | `format.ts formatEvent` + `shownText`/`taskEvent`; `main.ts case tail` | Beacon | Not taken (Beacon events-2; `formatEvent` moves there) |
| `wait` | `format.ts formatEvent`; `main.ts case wait` + timeout recovery | Beacon | Not taken (Beacon events-2) |
| `help` | `help.ts rootHelp`/`commandHelp`/`commandPath`/`wrap`/`labeled`/`rows`/`flag` | Atlas (unowned) | Blocked: availability listing/filtering and per-command suffix stay until commands work against a real server; not counted covered |

Atlas-4 unowned coverage adds 17 paths: the 35 remaining paths minus the 17
owned by Intake (7), Beacon (2), Bridge (7), and Catalog (1), and minus blocked
`help`. That gives **49/67** formatter/JSON/error coverage; live bearer
availability stays **0/67**.

## JSON number/key/string parity for block data

Pinned Board parses block JSON with `JSON.parse` and prints it with
`JSON.stringify(data)`. `std.json.encode` on a parsed `std.json.Value` does
not match in every case; the measured results below are from the probe against
the pinned checkout. Block display now uses `bfmt_json_stringify`, which fixes
JS key order and duplicate-key last-value semantics before encoding; label and
reaction maps use the same `bfmt_js_keys` order (for example reaction `"100"`
and label `"1"` enumerate before non-integer keys).

| Input JSON value | Board `JSON.parse` + `JSON.stringify` | `std.json.encode` | Native block formatter |
| --- | --- | --- | --- |
| `1.0` | `1` | `1.0` | `1.0` (documented number-spelling difference) |
| `1e3` | `1000` | `1e3` | `1e3` (documented number-spelling difference) |
| `1e21` | `1e+21` | `1e21` | `1e21` (documented number-spelling difference) |
| `-0` | `0` | `-0` | `-0` (documented number-spelling difference) |
| `0.1` | `0.1` | `0.1` | matches |
| `9007199254740993` | `9007199254740992` | `9007199254740993` | `9007199254740993` (documented double-rounding difference) |
| `{"b":1,"2":1,"1":1}` | `{"1":1,"2":1,"b":1}` | `{"b":1,"2":1,"1":1}` | matches Board (`bfmt_js_keys`) |
| `{"a":1,"a":2}` | `{"a":2}` | `{"a":1,"a":2}` | matches Board (last value wins) |
| `"\u00e9"` | `"é"` | `"é"` | matches |
| `"\/"` | `"/"` | `"/"` | matches |
| `"\u2028"` | literal U+2028 in quotes | literal U+2028 in quotes | matches |
| `"\u0000\u001f\b\f\n\r\t"` | `"\u0000\u001f\b\f\n\r\t"` | same | matches |
| `"\ud800"` | `"\ud800"` | `"�"` (U+FFFD) | `"�"` (Blood's JSON parser cannot retain a lone surrogate) |

Remaining known differences are limited to raw JSON number spelling/rounding
and lone surrogates in block data; all other listed cases match Board through
the formatter.
