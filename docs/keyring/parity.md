# Keyring narrowing parity

Notes for `swarm/candidate-keyring-2` and `swarm/candidate-keyring-3`.

## Implemented in this slice

- `schema.read` now maps to the `Nothing` narrowing need (`src/auth/policy/narrow.blood`).
  Board `schemas.ts:50-60` lets any admitted caller list and get schemas; only
  `createSchema` requires `manage` at `*` (`schemas.ts:63`), which Plasma keeps
  as the conservative `.Everywhere` arm for `schema.create`.
  Tests cover HTTP with `x-board-can: general=read` (`tests/keyring/test_http_profiles.py`)
  and MCP profile reads over the channel-scoped grant (`tests/keyring/test_mcp_profiles.py`).
- `policy.blood` now has one `OP_RULES` table (68 operations). Both
  `operations()` and `rule()` derive from it, and the native test checks that
  every table operation has an explicit `needs()` arm. This also restores the
  three operations that the previous hand-written list omitted:
  `search`, `channel.access.update` and `task.dependency.edit`.

## Grant writes at the changed patterns (implemented in candidate-keyring-3)

### Current behavior and gap

`grant.create`, `grant.revoke` and `workspace.update` (used by the board-grant
routes) currently map to `.Everywhere`, so a narrowed caller is allowed only
when it has `manage` in every rule and at `*`. Board instead judges grant writes
against the patterns the write actually changes:

- `packages/board/src/api/routes.ts:1582`: listing grants needs `manage` at
  `*`; changing one needs `manage` at each pattern its `can` names.
- `packages/board/src/server/trust.ts:478-490` and `:510-512` (`createGrant`),
  `:323-368` (`updateGrant`), `:578-591` (`revokeGrant`): constructs the
  changed/revoked grant and calls `judge`/`mayGrant`.
- `packages/board/src/server/access.ts:501-528` (`checkGrantChange`): the
  caller needs `manage` at every touched pattern by both `caller` and `own`,
  and at every more specific spot under it by `own`. A removal/revoke is
  judged against the grant's prior `can` (reach alone). Adding a widened `can`
  also runs the `everyone` admission check; a write that removes the caller's
  own last `manage` is a lockout unless `lockMeOut` is set.
- `packages/board/src/server/trust.ts:315` and `:492`: naming an OIDC issuer
  needs `manage` everywhere, not only at the changed patterns.

### Implemented shape in Plasma

1. `Target.grant_write: Option<GrantWrite>` carries the `changed`, `revoked`,
   stored `spots` and proposed-state `everyone` rules, computed inside the same
   authoritative transaction from the stored grant and the validated proposal.
   Board-grant writes now use explicit `grant.board_create`, `grant.board_update`
   and `grant.board_revoke` operations; `workspace.update` stays `.Everywhere`.
   A missing grant target refuses even without narrowing. Agent
   `grant.create`/`grant.revoke` carry the same metadata, with empty pattern
   sets keeping the conservative manage-everywhere refusal.
2. `Needs.GrantWrite` requires `manage` at every changed/revoked pattern and at
   every more-specific stored or narrowing rule under one, for both the caller's
   `x-board-can` and the caller's stored `caller`/`own` access (owner keeps the
   existing Board owner bypass; restricted principals still need stored reach).
   When a grant is made or widened, every permission `everyone` gives at any
   tested spot must also be held by the narrowed caller (including owner
   callers); revoke/removal is reach-only. Empty pattern sets keep the strict
   `can_everywhere(c, "manage")` gate.
3. After a stored grant is found for update/revoke, its stored patterns are
   authorized as `revoked` before any principals or `can` are parsed. Missing
   and out-of-reach grants therefore answer identically for valid and invalid
   bodies, and create/batch refuse a narrowed caller with no `manage` before any
   principal lookup. Existing grant authority, membership, lockout,
   `grant.list` (`manage` at `*`), `credential.issue` and `workspace.update`
   stay strict, and grant principals still reject OIDC issuer kinds.
4. `workspace_manage_scope` in `policy.blood` restores the early
   `workspace:manage` credential/grant-scope and admin-role gate at the start of
   `board_grants_response` and `board_grants_batch`, before any grant listing or
   principal lookup. It revalidates the context and checks the active workspace
   role and credential/grant scope without requiring a narrowed caller to have
   `manage` everywhere; the later `Needs.GrantWrite` checks still decide each
   changed pattern. A credential missing `workspace:manage` now gets the same
   `403 forbidden` for existing and missing grant principals and grant IDs
   instead of reaching lookup or body validation first.

### Tests

- HTTP `/api/grants` (agent grants): narrowed `general=manage` can create a
  grant whose `can` is only `general`; creating one that names `hidden` or
  `*` is refused; revoking/updating a grant shaped `general` is allowed, and
  adding `hidden` is refused.
- Board grant routes (`/workspaces/{workspace}/grants` and `/batch`): the same
  pattern-scoped allow/deny cases for create, update, revoke and batch; list
  still requires `manage` at `*`; an OIDC-issuer grant still requires manage
  everywhere.
- Lockout and `everyone` admission parity: removal/revoke is judged by the old
  grant's patterns; widening the `everyone` rule where the caller lacks the
  permission is refused; `lockMeOut` works only where the caller may manage.
- Subtree pattern cases (`general/`, `general/sub`, `*`) and both SQLite and
  PostgreSQL, including a narrowed principal profile as well as the base
  principal.
- Narrowed owner and admin admission on create/add/can/batch, missing vs
  out-of-reach update parity with valid and invalid bodies, create/batch
  manage-nowhere refusal before principal lookup, and narrowed `grant_lockout`
  409 plus `lockMeOut` success on both databases.
- Missing `workspace:manage` credential scope (`tests/keyring/test_http_profiles.py`,
  run on SQLite and PostgreSQL): a read-only personal token is authenticated
  directly as the product token principal and refused with the identical
  `403 forbidden` on create, update, revoke and batch for an existing grant or
  app principal and a missing grant or app principal, without changing the
  stored grants. The same fixture path with a full token (`workspace:manage`)
  succeeds, and the fixture layer is test-only (`tests/a5/http/main.blood`).
- Differential table (`tests/a5/http/grants_change_oracle.py`) comparing pinned
  Board `checkGrantChange` and Plasma over patterns `*`, `general/`, `general`,
  `general/sub`, `everyone` present/absent, none/subtree/exact/override
  narrowing, owner/admin and create/add/remove/can/revoke. Any case Plasma
  allows while Board refuses is a test failure; Plasma-stricter cases are
  reported with their reason.
- Verified on the exact candidate: 320 actual native HTTP grant-write
  decisions matched pinned Board `checkGrantChange` (`200/200` 156 cases,
  `403/403` 164 cases), with zero Plasma-allows/Board-refuses cases and zero
  Plasma-stricter cases. The pinned source commit is
  `4909290067f3c647939959e795be4f6fce93d401`.
- Source provenance for the earlier `b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478`
  label: that hash is the older contract pin recorded in `docs/c2/upstream.md`
  and other contract notes, not a commit in the grant-oracle checkout. The
  oracle helper had copied that stale constant while its `HASHES` were computed
  from `access.ts` and `grants.ts` at `4909290067f3c647939959e795be4f6fce93d401`,
  and it verified only file hashes and the zod version, so the mismatched label
  passed. `grants_explain_oracle.py` now exports `PIN =
  4909290067f3c647939959e795be4f6fce93d401` and `verify_pinned()` requires the
  upstream path to be a git checkout whose `HEAD` is exactly that commit (in
  addition to the file hashes and locked `zod` version); the explain, change
  and batch oracles all call it and refuse a different commit or non-git copy
  before running any cases. All three were rerun against the pinned clone
  `/home/dw/.cache/beacon-upstream/board` with its ignored `node_modules/zod`
  provisioned at the lockfile version `4.6.5` (git status remained clean):
  change differential 320/320 (`200/200` 156, `403/403` 164, 0 stricter), batch
  differential 14/14 decisions and resulting grant sets, and explain
  differential 36/36 explanations, all with zero differences.
- A5 HTTP passed 41/41 on SQLite and 41/41 on PostgreSQL; keyring grant
  authorization passed on both databases, and profile suites passed 8/8 HTTP
  (including the missing-scope test above) and 5/5 MCP on both. The admin
  allowed-case fixture updates the admin's own named grant through the real
  `/grants/{id}/update` route to `general/:all` before testing allowed create,
  add, can and batch, so those cases and the lockout cases still run against
  real stored grants.
