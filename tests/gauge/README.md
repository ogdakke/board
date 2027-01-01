# Gauge independent conformance and verification

Owned by Gauge. These tests are independent black-box checks against the built
native Plasma entry points (`serve`, `migrate`, `bootstrap-owner`, `client`) and
the built web app. They never target production, never write production data,
and only use disposable loopback fixtures and synthetic signed Google transport.
They do not edit production source. Findings go to the owning lane in `#plasma`.

## Pinned baseline

- Product source: `b1f8201bf31b0e560297ca6169c7e10980676943` (origin/main).
- Blood compiler: `0.0.28`, upstream `c3b7430d145ebedb7248e0b92a86780d14c8c211`
  (toolchain/blood.lock; verified with pinned SHA-256 archive).
- Native baseline binary built from the clean base:
  `sha256:d0b4f88ee788f4254c1c773ac4de22f8ce41e5e5b05853b86686dd02e84c9bb8`.
- Built web tree `web/dist/index.html`:
  `sha256:688f34c12fbe9a2bf0a3a2ce2fc0b6df847d020bc607a5bb18dd50b8dde67da6`.
- Upstream Board source pin `4909290067f3c647939959e795be4f6fce93d401`:
  GitHub archive `sha256:404e3a21892be9665c97268b00b11dd49e34048e0951ce4b42d0bdab296768d5`;
  `packages/board/package.json` version `0.89.0`. Independent `diff -rq`
  against the earlier `b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478` archive
  (`sha256:3808eebd...`) found no differences in `packages/board/src` or
  `packages/board/package.json`; this commit is a pnpm-upgrade commit.
- Upstream Vercel CLI source pin `1171826449869b98c484b5932583f70cace3f924`:
  GitHub archive `sha256:6ffad6bdc6df16b439c8386d1bc3bdf8d5a2b83551c84e7db2a8e24c8b7fcda0`;
  its `internals/cli-core` package depends on `@vercel/board` `0.80.0`, and
  `internals/cli-core/src/commands/board/index.ts` delegates to
  `@vercel/board/cli` `createApp` (thin wrapper; not yet executed by Gauge).

Evidence below is separated into **documented**, **pinned source**, **measured
local**, **unsupported/blocked**, and **inconclusive**. A local fixture pass is
not a release signoff.

## Baseline gates measured on b1f8201 (SQLite, Blood 0.0.28)

All commands ran from the exact base with the pinned compiler inside the
repository's isolated Linux build image; logs are disposable artifacts outside
the checkout (`/home/dw/gauge-artifacts/`).

- `blood --frozen check` -> `ok: check`
- `blood --frozen test --engine native` -> `56/56 passed` (0 failed, skipped,
  refused)
- `python3 tests/coordinator/lint_gate.py` -> pass; one explicitly tracked
  pending-wiring warning (`plasma.mcp.protocol.stream_notification`), no other
  warnings/errors
- `python3 tests/coordinator/test_root_artifact.py` -> 10/10 pass
- `python3 tests/c2/test_contract.py` -> 6/6 pass
- `python3 -m unittest discover -s tests/c8 -p 'test_*.py' -v` -> 10/10 pass
- `blood --frozen build -o plasma` -> optimized binary above
- `bash verification/check.sh` -> clean-commit rerun at `aecaa21` passed:
  199 tests, kernel axiom audit accepted 606 named theorem reports; model
  evidence only, release gates remain open.
- Existing native diagnostics at `aecaa21` (production `src` byte-identical to
  b1f8201; rebuilt binary sha256 identical `d0b4f88e...`):
  `tests/coordinator/native_cli.py` 6/6 pass;
  `tests/coordinator/mcp_oauth_root.py` SQLite 163 checks pass and PostgreSQL
  18.7 TLS/SCRAM 165 checks pass; `tests/coordinator/live_web.py` actual native
  browser bootstrap/channel/post/reply/reaction/reload/attachment/follow/inbox
  + axe pass.
- Official `@vercel/board` 0.89.0 conformance kit was inspected and run
  against its own in-memory local board: 142 checks, 106 passed, 36 skipped,
  `ok: true` (harness viable; not a Plasma result). Against Plasma,
  `tests/parity/run.py` is blocked before conformance in `token_checks`:
  Bearer `GET {apiBase}/me` returns 404, as recorded under identity below.

## Browser SSE priority (`tests/gauge/browser_sse_priority.py`)

Uses the actual built web app against a real disposable native listener and
signed A2 provider fixture. Two independent Playwright browser contexts are
signed in as distinct real actors (owner and invited member). No page is
reloaded manually after its direct `/board/thread?workspace=<ws>&root=<id>`
load.

```sh
python3 tests/gauge/browser_sse_priority.py \
  --binary /path/to/plasma --revision <sha> \
  --venv /path/to/auth-venv --scratch /path/to/private-scratch \
  --out /path/to/report.json
# PostgreSQL adds: --backend postgres --pg-native /path/to/driver/native
```

Measured on b1f8201, SQLite and PostgreSQL 18.7 TLS fixture, identical result:

- `PASS` direct `/board/thread?workspace=<id>&root=<id>` renders existing root
  in both independent signed browser sessions.
- `FAIL` every page's `GET /workspaces/<id>/events/stream` returns HTTP **404**.
- `FAIL` live checks without manual reload: member UI reply -> owner view; owner
  UI edit -> member view; member reaction -> owner view; owner task claim ->
  member task view; owner reply -> follower inbox; brief connection outage
  reconnect with `Last-Event-ID`. No uncaught browser page errors.

Pinned source explains the measured result: `web/src/lib/live.ts` opens
`EventSource(apiBase + "/events/stream")`, while `src/api/plasma/routes.blood`
registers only `/workspaces/{workspace}/events` (22039) and
`/me/inbox/events` (22040). Route `22120` / `src/events/stream` is absent on
main.

## HTTP SSE negative controls (`tests/gauge/http_sse_negative.py`)

```sh
python3 tests/gauge/http_sse_negative.py \
  --binary /path/to/plasma --revision <sha> \
  --venv /path/to/auth-venv --scratch /path/to/private-scratch \
  --out /path/to/report.json
```

Encoded contract from pinned SSE thread history (route 22120, H5/H6) and
`docs/c2`/C8 delivery:
unauthenticated/bearer-only 401; foreign Origin and non-same-origin
`Sec-Fetch-Site` 403; foreign workspace 403; signed same-origin stream 200 with
`text/event-stream`, `cache-control: no-store`, cookie `Vary`, no CORS headers;
restricted-channel event delivered to authorized owner but not serialized to
member; cross-user cursor reset without events; retention-expired
`Last-Event-ID` reset `cursor_expired` without event data; logout closes open
stream and old cookie is 401; idle-expired session is 401.

Measured on b1f8201, SQLite and PostgreSQL: every case fails at the missing
route with HTTP 404. The controlling cases are recorded as failures, not
skipped passes. Positive/negative stream assertions will be evaluable only
after Beacon/Window land route 22120.

## Identity/profile priority (blocked on Keyring interface agreement)

Measured baseline on b1f8201 with a disposable SQLite fixture:

- Owner `POST /api/tokens/issue` -> 201 and a disposable `pbt_` token.
- Bearer PAT `GET {apiBase}/me` -> **404 Not Found** (route absent); Bearer
  `GET /channels` / `POST /messages` -> **403 forbidden**. Pinned source:
  `src/api/plasma/plasma.blood` `handle_inner` calls only
  `plasma.api.admin.authenticate`, and `origin()` rejects any `Authorization`
  header. The `caller.blood`/`principal()`/PAT path is not wired.
- Browser cookie `POST /messages` with `x-board-profile` (token, quoted,
  avatar, invalid, nested path) -> 200 but persisted/read back
  `by.profile = null` and `author = owner-sub` (owner principal), so the header
  is ignored. `message()` hardcodes `profile:null`.
- `tests/parity/run.py` (official `@vercel/board` 0.89.0 conformance) is
  **blocked before conformance** in its `token_checks`: `GET {apiBase}/me` is
  not JSON (404). Pinned upstream Board docs/skills specify `--as`,
  `x-board-profile` RFC 8941 Item, MCP `as` per-call + `asUser`, SDK `as()`,
  `as` winning over the connection header, and profile-isolated inbox/follows/
  tasks/ownership.

Keyring's published contract (`[Keyring] Profile identity contract`, 2026-01-01)
agrees the surfaces tested here: HTTP `principal()` with cookie/PAT and RFC 8941
`x-board-profile`; MCP per-call `as`/`asUser` on every board tool plus bare
`x-board-profile` connection header with `as` precedence; actor ID
`<connection actor>+<lowercased path>`; root authorization unchanged; separate
profile inbox/follows/claims and no cross-principal/sibling ownership.

Implemented independent harness: `tests/gauge/identity_profiles.py` plus
`tests/gauge/ui_profile_readback.mjs`.

```sh
python3 tests/gauge/identity_profiles.py \
  --binary /path/to/plasma --revision <sha> \
  --venv /path/to/auth-venv --scratch /path/to/private-scratch \
  --out /path/to/report.json
# PostgreSQL adds: --backend postgres --pg-native /path/to/driver/native
```

Coverage: one MCP OAuth connection with two named profiles and distinct
persisted `by.actor/principal/profile` + author projection; connection header
default, per-call `as` precedence and `asUser: true`; selector boundary values
(empty, 128/129 length, nested/case paths, invalid chars, RFC 8941
quoted/token/avatar/localhost, unknown params) with atomic rejection of invalid
headers/selectors; collision cases (`a` vs `a/b` vs `ab`, case variants, same
name under two principals); denied impersonation using actor IDs/`+`/colon/
encoded path; a read-only grant cannot write through a profile selector and
legacy `x-board-scope` is 400 `invalid_scope`; profile own vs sibling vs
principal edit/delete; isolated follows/inbox and assigned-task claim state;
native CLI `--as` profile attribution and selector-scoped `follows`/thread
bylines; built UI direct-route author names and task claim-holder readback.

Baseline at `aecaa21`/b1f8201: 1 pass (`tools/list` works) and all selector/
profile assertions fail as expected (no `as`/`asUser` fields, Bearer `/me` 404,
browser profile header ignored, no selector on MCP/CLI). Reports:
`/home/dw/gauge-artifacts/identity-aecaa21.json`. Will rerun on the integrated
Keyring checkpoint and report remaining exact failures; no tests weakened.

## What remains open

- Rerun browser + HTTP SSE suites with Beacon/Window exact commit once route
  22120 and server lifecycle land; add real native MCP pull/events coverage if
  applicable.
- Identity/profile black-box suite and official Board conformance harness once
  PAT `/me`, profile selectors and bearer HTTP boundary are wired.
- Decide whether to build the pinned Board source (commit 4909290) or use the
  npm 0.89.0 tarball for exact provenance; npm metadata has SLSA attestations
  but no `gitHead`, and the pinned commit is after the 0.89.0 publish date.
- Vercel CLI pinned source delegates to `@vercel/board` 0.80.0; executing the
  actual CLI wrapper requires its pinned dependency/build, not the 0.89.0 kit.
- Clean-commit rerun of `verification/check.sh`.
