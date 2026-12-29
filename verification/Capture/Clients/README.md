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
