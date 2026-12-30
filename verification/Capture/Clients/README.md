# F14: actual browser capture adapter (preparation; no service claim yet)

The recorder starts the supplied immutable native listener using a brand-new temporary SQLite/local data directory and the product's existing maintained signed synthetic Google A2 transport. Playwright uses the supplied built static UI, not UI mocks or an HTTP-only browser substitute. External requests are aborted except the synthetic Google authorization redirect resolved locally. No real Google login, production credentials, user data or public endpoint is used. After an unrecorded actual UI channel bootstrap (which changes the authorization epoch), it records actual Chromium request invocations and separately observed responses, exact keyed retry and conflicting submission, root edit and stale revision, persisted reply/thread, and readback after orderly server shutdown and restart with the same signed browser context. C3 caller is mapped to symbolic principal/actor with an independently queried actual active owner membership and workspace authorization epoch both before and after the scenario. Readback is a query-only SQLite transaction with actual domain rows, event sequence/kind, symbolic receipt identity/digest and search projection. Do not equate that privileged event index with emitted authorized event frames. Node emits a transient synthetic-ID map only over its private recorder pipe; no raw credential, cookie, CSRF, setup token or lease proof is logged or persisted. Existing app/client error classifications are retained; missing response is unknown, not rollback.

## Run with independently built same-S artifacts (CI only)

From the exact clean candidate S checkout, after the independent native release build and static browser archive have been uploaded/downloaded by the trusted workflow, alongside their build-job manifest:

    python verification/Capture/Clients/capture.py --checkout "$GITHUB_WORKSPACE" \
      --revision "$S" --build-dir "$RUNNER_TEMP/plasma-fresh-build" \
      --fixture-venv "$RUNNER_TEMP/service-auth" --scratch "$RUNNER_TEMP/f14-data" \
      --out "$RUNNER_TEMP/f14-message" --scenario message-roundtrip

Use a separate fresh disposable run with `--scenario restart-readback` and a fresh output directory for the restart case. This adapter emits one case manifest at a time; the actual CI producer must aggregate only independently captured cases with identical same-S common manifest fields, preserve each trace file and hash, and upload the required `fresh-f14` artifact for the current run/attempt. An incomplete scenario set remains blocked by F0 policy. The build-dir manifest must contain `native-release` and `browser-static` exact digests; both are verified before use. `GITHUB_ACTIONS`, exact run id/attempt, candidate checkout, common contract/toolchain pins from the candidate's F0 fresh/gate.py, actual binary/static archive checksums and actual observed Playwright/Chromium versions bind the case format. The F0 join independently authenticates workflow artifact provenance via same-run needs outputs and GitHub job metadata; this producer does not attest its own origin. No server instrumentation or clock override.

For local developer diagnosis only, pass `--binary <producer binary> --binary-sha256 <producer-observed digest> --web-directory <built static UI>` instead of `--build-dir`. This produces diagnostic.json and a raw trace, never a release-artifact manifest. `F14_PLAYWRIGHT_ROOT` may point to a separate installed web dependency directory only if its package.json/package-lock.json match candidate exactly. `CHROMIUM_PATH` may select the actual test executable; its observed version is recorded. Do not state browser support beyond the observed Chromium version.

## Boundary / current status

    PYTHONDONTWRITEBYTECODE=1 python -m unittest -v test_boundary
    node --check browser.mjs

These are synthetic artifact path/digest/parser boundary checks only. Run raw consistency checking on a **real capture**:

    python verification/Capture/Clients/raw_check.py --trace <actual trace>

No F4 current message model normalizer is registered here. The checker verifies actual message acknowledgments, repeated key identity and conflict, stale revision, persisted projection/receipt/log and restart readback, but explicitly reports model verdict inconclusive until exact F4/F10 normalization reviewed and replayed. Never use rawConsistency='pass' as an accepted model witness. Tasks, attachment lifecycle, real external Google, PostgreSQL, CLI, MCP HTTP and MCP stdio, expiry and uncertain claim recovery require their own actual supported routes and captures; absent/unwired targets stay blocked, not replaced by fixture mocks. Current cloud reset destroyed prior local candidate binary/source; this is capture preparation only, no local/CI/deployed result claimed until rerun against actual artifact at S.

## Separate signed HTTP client

`--client http` explicitly uses the existing real listener's maintained signed A2 fixture login via TCP and executes the same message/idempotency/revision/restart scenarios; no Chromium and no browser static artifact are involved. It produces `http.jsonl` and the distinct `f14.sqlite.http.*` cases. In local diagnostic mode only `--binary` and `--binary-sha256` are needed (no web assets), and no release claim is emitted. This does not substitute for any Chromium test or task lifecycle scenario. Under the restored cloud environment, TCP sockets are permitted but Chromium AF_UNIX sockets are denied; leave the browser matrix blocked until its actual supported runner executes it.

The separate HTTP task scenario (`--client http --scenario task-lifecycle`) performs actual create, claim, nonshortening renew, wrong-proof denial, release, same-actor reclaim, stale-generation denial, complete and authenticated read after restart. Each task response is followed by independent read-only SQL state/event/receipt/projection readback. The transient raw proof is used only in the live request and symbolized in trace; expected proof digest is checked against the actual stored digest without exporting either value. This does not claim exact lease decision times or certify F10 model replay. Local diagnostic traces pin the adapter/verification checkout separately from the product checkout. Only CI same-S artifacts may claim release provenance.

### Selected native stdio message roundtrip (F14)

`stdio_message_capture.py` uses the real signed root owner grant and
`/api/credentials/issue-local`, no-store response, protected credential file,
and verifies the same local credential is rejected by MCP HTTP. It stops the
HTTP listener and runs actual pinned official @modelcontextprotocol/client
2.6.0 stdio transport, retaining the native server process across the first
five selected tool calls. Each actual correlated result is captured alongside
independent per-operation durable SQL readback including local credential
SHA-256 digest, exact scope/actor/grant/owner/audience, and absence of
OAuth-access linkage. SDK discovery result is real; the SDK uses an internal
discovery probe, so the active transport reports only observed tools/list
setup and one tools/call for each operation. Explicit SDK close and reaped
process, then different child PID against the same DB, support final thread
readback. No HTTP response/status substitution; no active-stream, edit, or
general C3 proof claim. The separate strict stdio handler reuses only shared
pure domain readback constraints and the exact message Lean executable.

Native disposable SQLite and PostgreSQL 18.7 TLS/SCRAM captures each produced
23 actual records and independent reconstructed witnesses accepted by the
oracle; actual cross-backend substitutions rejected. Private raw records are
not checked in. The independent authored test suite
`python3 verification/tests/f14-message/stdio_roundtrip.py --oracle <message-replay>`
is model evidence; only the separate same-run release capture/replay join
can satisfy fresh policy. Use the same CLI arguments as
`mcp_message_capture.py` with `stdio_message_capture.py` and the real native M3
artifact. This registers exactly the two stdio message-roundtrip cases;
task-lifecycle/restart-readback and active-stream obligations are separate.

### Private same-run F14 producer context (v2)

All reviewed F14 HTTP, Chromium, MCP HTTP and MCP stdio wrappers accept
`--build-dir` plus `--build-trust` (external direct needs JSON). Private v2
requires the latter with exactly jobName=fresh-build, artifactId, name,
archiveSha256, manifestSha256 from the trusted workflow needs outputs;
artifact download must reject digest mismatch. No ambient runner SHA
substitution: PLASMA_SOURCE_SHA is exact public candidate S, and
GITHUB_SHA is separate private runner P. Actual authenticated provider
metadata and private repository visibility/identity are checked before
capture; the build manifest and selected artifacts are hash-pinned. All
capture children inherit an allowlisted environment with CI/user/cloud
credentials removed. The native release's exact build libpq is copied to
disposable external scratch, version and actual loader path checked, and
LD_LIBRARY_PATH forced to that private copy. The v2 related runtime artifact
and toolchain suffix bind actual runtime digest/version in the fresh join;
browser cases additionally require their separately verified static archive.
Private producer rechecks repository visibility before manifest; the
workflow must repeat the actual private preflight immediately before its
upload. Never upload raw capture to public repo. Existing v1/diagnostic
paths remain distinct; no v2 release provenance for local diagnostics.

The independent producer unit suite uses mocked provider metadata only,
not a fake CI run or raw captures. Actual private same-run execution is
still an external workflow obligation.

### Literal-search readback (schema v8+, F14 adapter version 3)

Current F14 producers independently read the immutable v8 per-driver migration
marker, actual `search_documents.text_lower` and grouped `search_mentions`
counts inside the existing read-only transaction. Each projection row carries
`projectionFormat: unicode17-ecmascript-literal-v1`, `textLower`,
`mentionCount`, symbolic message/channel and the observed update time. The
selected synthetic corpus permits ASCII (including literal punctuation/spaces),
tabs/newlines and the middle dot only, with no mention text; the checker
independently folds ASCII and requires zero mention rows. This checks exact
selected projection contents, not arbitrary Unicode or mention parsing.
The native Unicode17 differential and dual-engine search tests are separate
product evidence. Historical pre-v8 token rows remain supported by the
historical replay grammar; they are rejected under the exact v8 marker, and
literal rows are rejected without it. The outer raw envelope remains v1.
Version 3 is a new current adapter contract, not evidence that a new capture
or whole release has passed.

The independent authored boundary controls run with:
`python3 verification/tests/f14-message/projection_variant.py`.
They use only synthetic SQL rows and pure snapshot validators; no service,
restart, capture or Lean oracle execution.

### Channel-create wire (selected actual browser/HTTP F14 adapter version 4)

The pinned upstream handler returns HTTP 201 and `created: true` for a new
channel, HTTP 200 and `created: false` for an existing channel. The selected
F14 browser/HTTP histories explicitly create a fresh channel before the task
or message, so version 4 records **actual** status 201 and observed boolean
`created: true`; capture fails if either does not appear on the response.
The header toolchain carries `; channel-create-wire=201-created-true-v4`
exactly once before the independently verified optional native libpq suffix.
The fresh join requires this marker and exactly one successful raw channel
bootstrap for the 14 selected HTTP/browser cases. Other current CLI/MCP
adapter-3 histories do not record a channel-create response. Historical
adapter 1/2/3 message/task captures retain status 200 without this marker or
field. The replay chooses one exact response format from the marker, never
from whichever status is convenient; both formats require the same durable
channel identity, epoch increment, absence of an extra message/task, and
subsequent readback, event and protected-lease invariants. Adapter 4 still
requires the exact V8 projection, same-run artifact provenance and browser
static archive checks. It is not evidence that a new real capture was run.

### Delegated MCP/CLI projection (selected adapter version 3)

Current delegated F14 schema-v8 readback uses the actual immutable V5
per-consent path rule and effective channel projection, and independently
checks the unchanged V6 default board governance for this isolated selected
fixture. The removed pre-v5 delegation columns are not consulted. The
current message selection has scopes `board:read message:write`; its exact
tool catalog includes 16 HTTP descriptors and 12 stdio descriptors (stdio
excludes the unavailable attachment and typing ports). These counts do not
imply all tools were exercised. The selected history still only posts,
replies and reads; actual empty reaction, attachment, label and structured
block projections are observed and checked, including the absence of a
reaction continuation. The v3 trace requires DCR bootstrap and the exact
current catalog and empty decorations. The historical v2 trace format and
six-tool selected catalog remain replayable only with the pre-v8 marker.
The discovered pure `tests/fresh/test_f14_delegated_shape.py` controls compare
authored historical and current witnesses and reject stale/altered
markers, catalogs, bootstrap and decorations; they do not execute a
native capture or Lean oracle.
