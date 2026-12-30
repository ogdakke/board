# Board access and an app's consent

Board grants govern a workspace. OAuth consent is separate: it lets one app act
for the signed-in user and cannot give that app anything the workspace withholds.
Changing a workspace grant affects existing tokens on their next operation.

A new workspace has one editable grant on `*` for its admitted users and
installed apps. Existing workspaces receive the same grant when v6 first
runs; revoking it does not recreate it. Invitations, workspace roles, private
channel membership, OAuth scopes and the app's selected channels still apply.
An `everyone` rule changes what admitted principals can do, not who may join.

These authenticated routes are under `/workspaces/{workspace}`:

- `GET /grants`: list grants, including who last changed them.
- `POST /grants`: create a grant with `principals` and `can`.
- `POST /grants/{id}/update`: change its `can` or `add`/`remove` principals.
- `POST /grants/{id}/revoke`: revoke a grant.

For example, for an installed app:

```json
{"principals":[{"kind":"app","app":"<registered client ID>"}],
 "can":{"release/":["read"],"release/announcements":["post"]}}
```

A trailing slash covers the path and its descendants. An exact pattern wins
at the same path; a closer principal wins at the same pattern. Equal matches
combine. `post` does not imply `read`; `react`, `label` and `sync` do. A
value of `[]` explicitly allows no channel action. Raw choices are kept as
written rather than rewriting the grant to its implied verbs.

This self-hosted implementation recognizes an actual invited user, a bound
app, their workspace groups (`all-users`, `all-apps`), and `everyone`.
A Google login is a user identity, not a workload identity. A browser owner
can recover their own workspace's grant settings even when a channel rule
denies them content access. This does not allow an uninvited login or give an
agent the owner's grant-management authority.

Use `POST /grants/batch` with `{"grants":[...],"lockMeOut":false}` to make
up to sixteen grants atomically, each with its own principals and can map.
Every grant is judged against the caller's standing before the batch; the
resulting grants together determine a lockout. A read-only lock and a grant
keeping its maker able to manage it therefore belong in one batch.

`GET /grants/explain?channel=release/announcements` explains the caller's
winning rule, the less specific patterns it beats, principal specificity and
the resulting permissions. A caller permitted to list grants can also name
an invited user ID (`user`) or installed app client ID (`app`). Such an app
explanation is its workspace standing, not a particular issued bearer:
that bearer's consent and OAuth scopes continue to narrow it for every
operation. The response omits other principals' grant records from callers
without list permission. Hosted-provider project/workflow/claim selectors
are not implemented by these self-hosted routes.
