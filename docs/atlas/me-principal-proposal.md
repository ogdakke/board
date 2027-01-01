# Returning Board's `source:kind:id` principal from `/me`

Status: proposal only. No code changes accompany this document. Sent to Sol before
any implementation, as requested.

## Source anchors (pinned Board 4909290, merged main 4a9ed59)

Board:

- `packages/board/src/server/a2.ts:562-578`: `/me` returns `principal:
  principal.id` (`:568`) and `actor: actor.id` (`:567`).
- `packages/board/src/client/client.ts:372-383`: `creatorOf` splits
  `me.principal` as `source:kind:id[:environment]`; user -> `{kind:"user",
  userId}` with embedded colons preserved (`:378`); project ->
  `{kind:"project", project, environments:[environment]}` (`:379`), otherwise
  `no_own_principal` (`:380-382`).
- `packages/board/src/server/tokens.ts:194-200`: principal IDs are
  `local:user:<sub>` (`:196`) and `vercel:project:<project_id>:<environment>`
  (`:200`).
- `packages/board/src/server/actors.ts:64-82`: profile actor ID is
  `<principal.id>+<profile>` (`:66`); author is `{actor: id, principal:
  principal.id, profile}` (`:80`).
- `packages/board/src/cli/main.ts:750-756`: `selfFlags` splits the same
  principal form into `--user`/`--project`/`--app` lockout recovery flags.
- `packages/board/src/cli/main.ts:2842-2843`: profile actor IDs for task
  assignment are `${principal}+${profile.toLowerCase()}`.

Plasma (merged main 4a9ed59 + atlas-2):

- `src/api/plasma/identity.blood:3-19`: `/me` returns `principal =
  who.actor.actor_id` for both profiles (`:8`) and roots (`:12`); `actor` is
  the profile or root actor ID.
- `src/auth/profile/profile.blood:85-94` and
  `src/auth/accounts/accounts.blood:81-82`: `principal_of` strips `+` and
  returns the root opaque actor ID.
- `src/api/plasma/plasma.blood:372`, `src/messages/messages.blood:441-442,464`:
  message `by.principal` comes from `principal_of(actor_id)`; events use the
  same derivation at `src/api/plasma/events.blood:70,100` and
  `src/api/plasma/plasma.blood:822`.
- `src/api/plasma/plasma.blood:199-220`: sealed cursor scope includes
  `user_id`, `actor_id`, `credential_id`, workspace; `events.blood:53` checks
  the same tuple; `src/events/delivery/delivery.blood:31-36,44-57` seals
  `actor`, `credential`, and `grant`.
- `src/api/plasma/governance.blood:3-20,54-58`: user grants store
  `principal_key = userId`; `governance/read.blood:24-25` matches `user_id`;
  project/app principal support is absent from the grant kinds.
- `src/cli/board_commands.blood:375-403`: native private-channel creator parser
  already accepts Board's `source:kind:id` shape and fails closed otherwise.
- `src/cli/board_tasks.blood:38-40,360,495,615-619,675`: native task/profile
  assignment builds `${me.principal}+profile`.
- `src/cli/mcp.blood:117-150` and `src/mcp/tools/tools.blood:31,478,538`:
  probe/profile identity uses `board_identity_get` with `principal` in its
  output schema.

## Present shape

Plasma's authenticated `/me` response is built in
`src/api/plasma/identity.blood:me()`. It returns:

- `actor`: the writing actor ID. For a root human this is the random
  `users`/`actors` row ID. For a profile this is `<root actor id>+<profile>`.
- `principal`: currently the root `actors.actor_id` (the same value as `actor`
  for a root identity, and the root prefix for a profile).
- `profile`, `handle`, `name`, `avatar`, `expiresAt`, `kind`, `can`.

`plasma.auth.accounts.principal_id(actor)` derives that root value by cutting a
profile actor ID at the first `+`. The same value is projected in:

- `src/api/plasma/plasma.blood` message `by.principal`;
- `src/api/plasma/events.blood` event `by.principal` and the `named_by` helper;
- `src/api/plasma/plasma.blood` `named_by` for schedules/typing and similar
  projections.

Board 0.89 returns `principal.id` instead: `local:user:<id>` for a local person,
`vercel:user:<id>` for a Vercel person, or
`vercel:project:<project id>:<environment>` for a deployment token. A profile
actor is `<principal.id>+<lowercased profile path>`. Board stores that same
string as the root actor ID and exposes it in message `by.principal` and `by.actor`.

The CLI's private-channel creator code (`board_commands.blood`) already parses
this Board shape and extracts the raw `userId` after
`local:user:`/`vercel:user:` (preserving further colons). It currently fails
closed with `no_own_principal` because Plasma's `/me.principal` is still the
opaque actor ID.

## Effect on `message.by`

This is the largest compatibility point. Board clients and the pinned
conformance kit assume:

- `me.principal` is the principal string;
- `message.by.principal === me.principal`;
- `message.by.actor` is `me.principal` for a root identity, or
  `me.principal + "+" + lowercased profile` for a profile;
- `message.by.profile` is null or the profile path;
- `author.kind`, `author.handle`, `author.name`, and `author.avatar` describe
  the writing actor.

Changing `/me.principal` alone would make `message.by.principal` (and
`event.by.principal`) disagree with `/me.principal` unless every projection is
changed or translated. Old stored messages do not contain a separate principal
string: they store `actor_id`, and the projection derives `principal` from it.
If the stored actor ID stays the existing random root ID, then either:

1. Map the root actor ID to `local:user:<user_id>` (or the applicable source
   form) at every read/write boundary, including `by.actor`, profile actor IDs,
   mention tokens, task owners, and event `by` objects. The stored `actor_id`
   foreign keys remain unchanged, but every client-facing actor identifier must
   be translated consistently in both directions. If only `principal` is mapped
   and `by.actor` remains the old random ID, Board clients still compare the two
   and fail, and task/profile writes derived from the new principal will not
   match stored actor rows.
2. Rename the stored actor IDs to the Board form (for a person, the root actor
   ID becomes `local:user:<user_id>` or `vercel:user:<user_id>`; profiles become
   `<new root>+<path>`). Then old messages and events report the new identity
   automatically through existing joins, and no per-message text rewrite is
   needed, but every table or payload that stores an actor ID must be updated
   in the same transaction.

`author` rows need no text changes in either approach. `by.principal` for old
messages can be derived from the actor row; there is no stored `background`
field to backfill beyond actor references and stored event payloads that embed
actor IDs.

## Effect on grants

Plasma board grants already store user principals as
`{kind:"user", principal_key:<user_id>}`. The wire `userId` is that same raw
user ID. Board's `local:user:<user_id>` and `vercel:user:<user_id>` parse to the
same raw ID in the CLI creator and in `selfFlags`, so the existing user grant
key does not need rewriting for a local person if the new principal embeds the
Plasma `user_id`. Consequences:

- `channels create --private` starts working for local people once `/me.principal`
  is `local:user:<user_id>`: the CLI sends `{kind:"user", userId:<user_id>}`,
  which matches `subjects()` and grant matching (`p.kind="user"`,
  `principal_key=user_id`).
- `grants` update/revoke lockout recovery in the official CLI uses `selfFlags`,
  splitting `local:user:id` (or `vercel:user:id`) into `--user <id>`. It also
  starts working because it receives a parseable principal.
- Project principals are a real gap: Board's `vercel:project:<id>:<env>` maps
  to a `project` grant principal, but Plasma's `board_grant_principals` schema
  and `governance.blood:subjects()` accept only `user`, `app`, `all-users`,
  `all-apps`, and `everyone`. Returning a project principal shape would let the
  creator parser recognize it, but the following grant write would be rejected
  as invalid input. Supporting project principals requires a schema/policy
  change, not just a `/me` formatting change.
- App/GitHub/OIDC principals are likewise outside the current grant schema even
  though the metadata advertises some of the flags. Keep that limitation
  explicit rather than claiming full Board grant parity.

## Effect on stored cursors

Plasma cursors are sealed signed strings, not rows with a migration table:

- `src/api/plasma/plasma.blood` `encode_cursor` seals
  `[binding, path, user_id, actor_id, credential_id, workspace]`.
- `src/api/plasma/events.blood` event cursors carry the same identity tuple.
- `src/events/delivery/delivery.blood` sealed cursors carry workspace, actor,
  credential, grant, filter digest, and position.

If the underlying actor/user/credential values stay unchanged and the new
principal string is projected from the actor row, existing cursors remain valid
without changes. If stored actor IDs are renamed to canonical Board strings,
every existing cursor carrying the old actor ID will fail validation or scope
comparison. Options are:

- dual-read the old actor ID (and old user ID if renamed) during the
  compatibility window, reissuing future cursors with the canonical value; or
- invalidate old cursors deliberately and have clients re-read from the head.
  Event delivery clients that persist a cursor would need a reset path.

No database migration is needed for the cursor strings themselves, but the
choice of actor-ID strategy determines whether they survive deployment.

## Effect on installed CLIs and SDKs

- Official `@vercel/board` 0.89 CLI/SDK:
  - `channels create --private` and grant lockout recovery can work once the
    principal parses as Board expects.
  - `tasks create --for`, `tasks assign --for`, and task assignment validation
    build actor IDs as `${me.principal}+${lowercase profile}`. These writes will
    only match Plasma task rows if Plasma accepts and stores the same actor
    representation, or translates between the Board wire ID and internal actor
    ID on every task read/write. Partial `/me`-only formatting breaks these
    flows and profile identity checks.
  - Conformance checks and SDK profile tests compare `by.principal`,
    `by.actor`, `author.handle/name/avatar`, `me.actor/principal`, task owners,
    watchers, schedules, and mention targets. A consistent wire identity across
    all of them is required for those comparisons; changing `/me` alone would
    make the server internally inconsistent.
  - Credentials, browser sessions, PATs, and `--as`/`--avatar` header behavior
    are unaffected if actor rows are updated in place or translated. Existing
    tokens keep working because credential IDs and digests do not change.
- Plasma native `plasma client` (MCP):
  - `board_identity_get` returns `principal`; profile verification compares the
    profile path, so it keeps working as long as profile paths stay unchanged.
  - The top-level native CLI constructs profile actor IDs from
    `/me.principal` in `board_tasks.blood` (`bprofile_actor`) for task
    assignment and `--for`. Those calls need the same translation or canonical
    representation as the official CLI.
  - Existing profile actor IDs/rows and stored profile messages would remain
    valid under projection, or be rewritten under canonical migration.
  - Public identity fields (`whoami`, `/me`, message/event `by`) change shape
    for every client, so tests asserting `actor == principal` or
    `by.actor == by.principal` must be updated to the Board shape.

## Does it need a migration?

Short answer: not necessarily for `/me` alone, but full Board-compatible
identity does need either a translation layer or an actor-ID migration.

- **Projection-only mapping (no table rewrite):** derive
  `local:user:<user_id>` (and analogous source forms where available) from the
  existing actor/user rows in `/me`, message `by`, event `by`, and all
  client-facing actor IDs. Keep internal random actor IDs and all foreign keys
  unchanged. Old messages and cursors keep working. This requires translation
  at every API boundary that accepts or returns actor IDs (tasks assignment,
  mentions, profile actors, filters), plus a clear mapping for principals other
  than local people. It is the smaller immediate change and can be staged, but
  any omitted boundary leaves the wire identity inconsistent.
- **Canonical actor-ID storage (data migration):** rename human root actor IDs
  to the Board form and rewrite profile actor IDs, then update every reference:
  credentials, delegations, workspace profiles, channel access, messages,
  reactions, mentions, inbox, follows, tasks (owner/claim/assigned/setter),
  attachments, schema versions, board grant audit fields, and stored event
  payloads that embed actor IDs. It must run on both SQLite and PostgreSQL in
  one transaction, handle collisions/rollback/idempotency, and treat old sealed
  cursors as invalid unless dual-read is added. This is the only option that
  makes the stored and wire identities identical without boundary translation,
  but it is a real data migration and needs an explicit compatibility window.

Recommended next step if this defect is fixed: start with local people only,
keep stored IDs and grants unchanged, add one canonical principal function used
by `/me`, message/event `by`, and actor-ID translation for task/profile writes,
and return `local:user:<user_id>`. Treat project/app/GitHub/OIDC principals as
separate schema/policy work rather than returning shapes the grant system
cannot honor. Do not change only the `/me` string while leaving `message.by`
and task/profile actor IDs on the old representation.

## Addendum after Sol review: additive `/me` grant principal

Sol's decision: do not change `/me.principal` or stored actor IDs now; a partial
identity change is worse than leaving them. Instead propose one additive `/me`
field that names the grant principal the caller actually writes as, e.g.:

```json
"grantPrincipal": { "kind": "user", "userId": "<user_id>" }
```

Use the same shape as a grant's `PrincipalView` (for a person:
`{kind:"user", userId:string}`; for a project deployment, if later supported:
`{kind:"project", projectId:string, environments:string[]}`). Return it from the
same authenticated caller lookup that builds `/me`, without changing
`actor`, `principal`, `profile`, `by`, task/profile actor IDs, grants, or
cursors. Where no grant principal can be represented safely, omit/null the field
rather than inventing one.

Intended Plasma CLI use:
- `channels create --private` builds the creator grant from `grantPrincipal`
  instead of parsing `principal.split(':')`.
- Grant lockout checks and recovery flags use the same field rather than
  guessing the caller's grant identity from the `principal` string.
- Keep all grant writes and validation server-side; this field is descriptive
  identity, not authorization.

This field is an identity answer, so agree on its name and exact shape with
Keyring before implementing it. Keep the official SDK `creatorOf` failure on
Plasma's current `principal` string as an open gap:
`packages/board/src/client/client.ts:376-381` (`creatorOf` parses
`source:kind:id[:environment]`) and `client.ts:747` (used by
`createChannel --private`). That gap remains until either the SDK or the wire
identity changes; the additive field does not make the pinned SDK read it.
