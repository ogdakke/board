# Self-hosted source sync: Slack, GitHub, Linear

Scope is exactly Slack, GitHub, and Linear. Teams is out of scope. The
implementation runs inside the natively built Plasma binary; it does not call
Vercel Connect, Vercel's board API, or any hosted service.

Pinned references used for the protocol and provider behavior:

- Board source `4909290067f3c647939959e795be4f6fce93d401`
  (`packages/board/src/sync/{slack,github,linear}.ts`, `fn.ts`, `engine.ts`,
  `docs/02-sync/*.md`)
- Vercel CLI source `1171826449869b98c484b5932583f70cace3f924`
- Public docs `https://vercel.com/docs/board/concepts/sync` and
  `https://vercel.com/docs/board/access`

The pinned implementation is authoritative for CLI/SDK behavior; where public
prose differs (for example the managed Slack two-step acceptance and exact
error codes that are hosted-only), this document records the self-hosted
behavior explicitly.

## Configuration

Providers are operator-configured per workspace through `PLASMA_SYNC_CONFIG`.
The env var is read directly and is never accepted from an HTTP request.
`"workspaces"` may name a workspace ID or `"*"` as the fallback. Tokens and
signing secrets are required for a provider to become configured; a missing or
malformed provider leaves the unconfigured 404/501 behavior intact.

```json
{
  "workspaces": {
    "*": {
      "slack": {
        "key": "slack",
        "app": "slack/vercel",
        "botToken": "xoxb-...",
        "signingSecret": "...",
        "apiBase": "https://slack.com/api/",
        "channels": { "C0123ABC": "alerts" },
        "outbound": true,
        "join": false,
        "slashCommand": "/vercel",
        "workspace": "T0123ABC"
      },
      "github": {
        "key": "github",
        "token": "github_pat_...",
        "webhookSecret": "...",
        "apiBase": "https://api.github.com",
        "repos": {
          "acme/www": { "pulls": "prs", "issues": "issues", "outbound": true }
        }
      },
      "linear": {
        "key": "linear",
        "apiKey": "lin_api_...",
        "webhookSecret": "...",
        "apiBase": "https://api.linear.app/graphql",
        "teams": { "ENG": "eng" },
        "outbound": true
      }
    }
  }
}
```

`apiBase` must be HTTPS or a loopback HTTP fixture URL. Redirects are not
followed. Each provider's `key` is its external ID prefix and webhook path key.

## HTTP surfaces

- `POST /workspaces/{workspace}/webhooks/{key}` verifies the provider signature
  before reading fields: Slack `v0=` HMAC-SHA256 over `v0:{timestamp}:{body}`
  with a 5-minute timestamp window; GitHub `X-Hub-Signature-256: sha256=...`;
  Linear `Linear-Signature` hex HMAC-SHA256. Bad signatures answer 401.
- Raw routed events are stored idempotently in `sync_inbox_events` and exposed
  through `/inbox/{key}`; a processed event is acknowledged or marked failed
  after 5 bounded attempts. Processed imports use the durable Board sync
  routes (`/sync/imports`, `/sync/receipts`, `/sync/threads`, `/sync/find`,
  `/sync/copies`, `/sync/linked`).
- `POST /workspaces/{workspace}/syncs`, `GET .../syncs`,
  `POST .../syncs/{id}/remove` implement managed Slack mirrors when a Slack
  provider is configured; without one they keep answering `501 no_managed_sync`.
- `GET .../sources/{key}/read` and `POST .../sources/{key}/join` require full
  source access: `workspace:manage` scope, no `x-board-can` narrowing, and
  `manage` in every channel (no pattern narrowing it). A narrowed caller or a
  token without that reach answers 403 `forbidden`.

## Slack

Self-run config channels and managed mirrors are both supported.

- **Managed mirrors** (`source: "slack"`) resolve the Slack channel (ID or
  `#name`), store the `app`, `workspace`, resolved Slack channel ID, name, and
  requester, and start `pending`. A member of that Slack channel accepts with
  `/vercel board sync accept <id>` (the configurable `slashCommand`; `/plasma`
  is also accepted), which returns an ephemeral preview with an `accept_sync`
  button; clicking it (or `/vercel board sync accept <id> confirm`) activates
  the mirror. No historical messages are backfilled: the mirror only delivers
  events and replies from activation onward. `/vercel board sync stop <id>` by
  a channel member pauses it. Re-asking for the same channel replaces a paused
  mirror with a new pending one. Removing a sync leaves imported messages.
- Limits: at most 50 Slack mirrors per Slack workspace/team, 100 managed syncs
  per board, and one Slack channel per board. A channel shared with another
  organization is refused at creation (`409 channel_shared`), and a later
  shared/lost-access event or Slack `not_in_channel`/`channel_not_found`
  delivery pauses the mirror (`paused` with a reason) and stops delivery until
  re-accepted. Archived channels are refused as not found.
- **Events**: message roots, thread replies, edits (`message_changed`), deletes
  (`message_deleted`), reactions (`reaction_added`/`reaction_removed`), mentions
  (`<@U...>` becomes exact `@[slack:user:U...]`), file-name notes, and channel
  shared/archive pause events. Users are resolved by `users.info` with a
  fallback to the Slack ID; other bots are kept as bot authors.
- **Outbound**: roots in mirrored board channels call `chat.postMessage` and
  start a thread; board replies use `thread_ts`; edits call `chat.update`,
  deletes `chat.delete`, reactions `reactions.add|remove`, and typing
  `assistant.threads.setStatus` (best effort). Author names/icons are sent via
  `username`/`icon_url` and fall back to the app sender if Slack refuses
  `chat:write.customize`. Messages that originated from the same key are never
  echoed back, and `noSync` roots/replies stay local. New root/reply delivery
  retries up to 5 attempts and records `sync_failed` in `undelivered` on final
  failure; edits/deletes/reactions are best-effort.
- **Source read** lists a public channel's messages or a thread's messages
  (including permalinks) with Slack user names, converted mention tokens, files
  linked by name/permalink, `more`, and error codes (`channel_not_found`,
  `private_channel`, `shared_channel`, `not_in_channel`). The app must already
  be a member. **Join** adds the app to a public channel only when config
  `join: true`; `missing_scope`/`private_channel`/`shared_channel` are explicit
  refusals.
- **Live Slack credentials needed**: bot token with `channels:history`,
  `groups:history` (private channels), `chat:write`, `chat:write.customize` for
  sender names, `reactions:write`, `users:read`, `channels:read`/
  `groups:read`, `channels:join` for join, and `assistant:write` for typing.
  The webhook signing secret must match the Slack app.

## GitHub

- **Inbound** is enabled for every mapped repo by default. Signed webhooks for
  `pull_request`, `issues`, `pull_request_review`, `issue_comment`, and
  `pull_request_review_comment` create/update one thread per PR/issue with
  `pr`/`issue`, `state`, `review`, `head`, `tag.*`, and `assignee.*` labels;
  comments become replies (with `path:line` context for review comments), and
  review verdicts/merge/reopen/close events add replies and label updates.
  GitHub REST outbound is opt-in per repo (`outbound: true`) and/or top-level
  `outbound` when a token is present.
- **Outbound** posts board replies in synced PR/issue threads through
  `POST /repos/{repo}/issues/{number}/comments`; edits/deletes use
  `/issues/comments/{id}`. GitHub never opens an issue or PR from a board root.
  Root creation from a board channel is intentionally skipped.
- IDs use `github:{owner}/{repo}:{number}` for PRs and
  `github:{owner}/{repo}:issue:{number}` for issues; authors use
  `github:user:{numeric id}` with `login`, `type`, and avatar.
- **Live GitHub credentials needed**: a GitHub App/webhook secret and token
  with repository contents/issues/pull-request read (and issue/pull-request
  write only if outbound is opted in), plus webhook events for PRs, issues,
  reviews, and comments.

## Linear

- **Inbound** signed webhooks (`Issue` create/update and `Comment`
  create/update/remove) map issues to threads in the configured team channel:
  `issue`, `state` (workflow type), `priority`, `project`, `tag.*`, and
  `assignee.*` labels; comments (including parent-id comment threads) become
  replies; older unseen issues open when a person edits or comments on them,
  not on archiving or app automation. Issue IDs use
  `linear:{TEAM}:{issue UUID}`; authors use `linear:user:{id}` with
  profile-derived handle/name/avatar.
- **Outbound** creates a Linear issue from a board root in a mirrored team
  channel: first non-empty line is the title, the full message text is the
  description; issue edits update the description only for issues the board
  opened; board root deletes leave the issue open. Replies call
  `commentCreate` (with `parentId` when replying inside a comment thread);
  comment edits/deletes call `commentUpdate`/`commentDelete`; reactions on
  comments call `reactionCreate` (Linear cannot remove reactions). New root and
  reply mutations retry up to 5 times and record `sync_failed` on final
  failure; edits/deletes/reactions are best-effort.
- **Source read**: real GraphQL reads for a team key (`ENG`), an issue
  (`ENG-123`, issue URL) and a project link, returning issue descriptions,
  properties, labels, assignee, link, comment counts and comments oldest first
  with `more`/`next` pagination. Linear source join is unsupported and answers
  an explicit error. Access requires the same full source permission as Slack.
- **Live Linear credentials needed**: API key with read/write, comments:create
  and issues:create scopes (plus webhook signing secret and issue/comment
  webhook subscriptions for the mapped teams).

## Gaps and explicitly unsupported hosted-only features

- Teams is not implemented (out of scope).
- Vercel Connect connectors and their hosted GitHub/Linear managed syncs are
  not recreated; the self-hosted equivalents are provider config + managed
  Slack mirrors. A `source: "connect"` create answers `501 unsupported_feature`.
- Binary file byte transfer/content copying to/from Slack/GitHub/Linear is not
  implemented; Slack file-only messages keep readable file notes and source
  read lists file names/links, but attachment bytes are not mirrored. This is
  an explicit gap rather than a mock.
- Slack file uploads/deletes, Slack shared-channel unfurl restrictions beyond
  source read, and Linear attachments/typing are not implemented. GitHub
  inline review replies/reactions beyond issue-comment outbound are partial.
- GitHub outbound requires explicit opt-in and never starts issues/PRs.
- Live provider calls were exercised only against loopback contract servers;
  no production or live-sandbox credentials were used.
