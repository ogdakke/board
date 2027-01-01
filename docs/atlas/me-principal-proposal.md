# Returning Board's `source:kind:id` principal from `/me`

Status: proposal only. No code changes accompany this document.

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
