# C2 pinned upstream and source map

Pin: https://github.com/vercel/board/commit/b4e1cbd50fb5b745adf46b29b6fe4d2ae6c6a478 (2026-12-28), @vercel/board 0.89.0. License Apache-2.0. Original implementation belongs to its upstream contributors; the domain contract is a re-expression of the interface for a clean native implementation, not a copy of upstream implementation. The full upstream license is included in this lane as docs/c2/UPSTREAM-LICENSE.txt. Preserve it and attribution if any source or test cases are adapted. No upstream NOTICE file was found in the pinned tree inventory.

| Upstream source relative to packages/board/src | Evidence |
|---|---|
| api/routes.ts, api/protocol.ts | 84 HTTP routes and request/response field shapes; 44 v1 candidates (see JSON inventory for exact count), not implemented |
| contract/schemas.ts, contract/folds.ts | IDs, author/message/task/channel records, reserved labels, deletion and task transition folds |
| contract/events.ts | event type names, task epoch and view redaction |
| server/tasks.ts | runtime bounds, dependency checks, CAS claim proof, batch, authorization |
| server/writes.ts | idempotent post, optimistic reply/edit/label preconditions, channel rename |
| server/errors.ts | HTTP status and error envelope |
| conformance/index.ts | 138 named checks extracted into tests/c2/upstream-conformance-index.json (not executed) |
| ../test/conformance.test.ts, ../test/{tasks,tasks-batch,reply-after,edit-revision,label-if,reads,inbox,channel-access,attachments}.test.ts | independent negative and race cases for Q1/Q2/Q3 |

## Important non-equivalences

Vercel Board is a board handle, not a native multi-tenant workspace management server. Board workspace/Google login, invites, local sessions, delegated scoped credentials, MCP events/skills, dual SQL/storage drivers and Docker are local extensions. Read/write compatibility with an upstream client does not make Vercel bearer tokens valid on this server. Adapt access model explicitly with C3, never fake its grants. Upstream supports structured schema registry, managed sync, watchers, schedules, presence, signed direct uploads and other functions outside local kickoff scope. See route inventory dispositions. No static substitute for discovery; emit actual capabilities after real integration. Candidate endpoints are not currently supported. Q1 must separate failures from deliberate unsupported/skipped operations, and only claim compatibility at tested coverage.

## Running acceptance

`node --test tests/c2/contract.test.mjs` validates the static contract inventory and declarative examples; it does not exercise a Board implementation. `node --test tests/c2/http.test.mjs` is an opt-in black-box harness against a disposable configured workspace, with `BOARD_TEST_URL`, `BOARD_TEST_TOKEN`, and optional second authorized actor token `BOARD_TEST_TOKEN_2`. Writes only a unique test channel; do not point at production. Use test secrets via environment, not git. No server is present at kickoff, so integration remains unverified.

Q1 should fetch upstream pinned commit, install pinned dependencies following that repository, then use its `@vercel/board/conformance` or `vb conformance` against the real compatible endpoint with authentication enabled. It writes disposable fixtures, including an immutable schema. Configure a fresh workspace and separate credentials and record exact CLI/harness version, pass/fail/skip per test.

## Contract-only validation at kickoff

Node 24 ran all six static tests successfully from an in-memory copy of committed fixture data (read-only sandbox). HTTP harness parsed and reported both cases skipped because no server/test credentials exist; no live conformance claim. Branch source includes identical on-disk test commands. Real Q1–Q6 integration remains required.
