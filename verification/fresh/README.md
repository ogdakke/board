# Fresh evidence gate (F0 / release candidate S)

This is the **separate** fail-closed join for the shared revision gate in
swarm.md and verification.md. Historical model proofs and prior stored
captures still run in verification/check.sh; they cannot close this gate.
No test or command here publishes or deploys a release.

## CI integration handoff

The implementation coordinator owns root workflow registration. On a main
push, resolve candidate S exactly once and use that full SHA for every
clean checkout. The build job builds each immutable native release binary,
browser static archive, OCI image archive and Lean witness checker once.
Q1–Q6 exercise those products and F12/F13/F14 capture fresh raw records
against those exact artifacts. A separate replay job consumes those captures;
the independent challenge job supplies fresh negative controls and actual
mutant evidence. All producer outputs are independent artifacts of the SAME
workflow run and attempt, not caller-provided self-attestation. Build and
capture workspaces, credentials, data, image exports and reports must stay
outside production checkout; no writes to the user database or bucket.

The reviewed policy.json specifies eight lease scenarios on each SQLite/PG
release service, actual client paths on both engines, Q1–Q6 and all mandatory
provider/install/security/client matrices, and negative controls. The selected SQLite and PostgreSQL HTTP message-roundtrip, distinct restart-readback, and non-deadline task-lifecycle v2 handlers, plus distinct Chromium UI browser message-roundtrip, restart-readback, task-lifecycle and uncertain-refresh v2, and selected MCP HTTP/stdio SDK message-roundtrip v2 handlers, are registered;
all other live capture normalizers remain unsupported. Three exact
current-C2 v3 independent invalid-witness controls are registered; native
implementation-mutant capture remains unsupported. The gate must be RED until those
reviewed adapters exist and mandatory evidence is supplied; old fixture or
stored evidence **never** upgrades to live release proof.

Producer job names match policy.jobs: fresh-build, fresh-proof, fresh-product,
fresh-f12, fresh-f13, fresh-f14, fresh-replay, fresh-challenge.
A job may aggregate verified subtests but must not synthesize their results.
Produce each artifact directory with manifest.json and referenced actual
files (no symlinks). Upload immutable artifact names
plasma-fresh-<slot>-<GITHUB_RUN_ID>-<GITHUB_RUN_ATTEMPT>. Export three
independently bound outputs from each job: artifact-id, artifact-digest
(normalized lowercase SHA-256 without sha256: prefix), manifest digest.
The join job constructs trusted-input.json **directly from workflow needs
outputs**, never from any downloaded manifest or capture. Use the same-run
download action for those exact artifact IDs into an external artifact root
(slot-named subdirectories). Do not combine rerun attempts or use latest
branch checkout; a failed/empty producer is recorded blocked.

Trusted input:
    {"candidate":"<full main SHA S>","repository":"ogdakke/plasma",
     "runId":1234,"runAttempt":1,
     "artifacts":{"build":{"jobName":"fresh-build","artifactId":123,
        "name":"plasma-fresh-build-1234-1","archiveSha256":"<64 lowercase hex>",
        "manifestSha256":"<64 lowercase hex>"}, "...":"..."}}

All producer artifact slots use that exact shape. The gate uses GITHUB_TOKEN
with Actions read permission and queries GitHub's authenticated artifact
metadata and exact run-attempt job listing. It verifies successful expected
producer job name, artifact ID, name, archive digest, unexpired state,
same workflow run ID and head SHA. The downloaded manifest SHA is checked
against the independently supplied needs output; contents cannot attest to
their own origin. All actual files are individually content-hashed. The
workflow trust root (correct needs outputs, action-provided immutable
artifact ID and authentic provider metadata) is essential. This is not a
defense against a malicious change to the trusted workflow itself.

Run in the join job only, on a pristine candidate checkout. Artifact root,
trusted-input and verdict JSON live outside that checkout:
    GITHUB_TOKEN=... python3 verification/fresh/gate.py \
      --checkout "$GITHUB_WORKSPACE" \
      --artifacts "$RUNNER_TEMP/plasma-fresh-artifacts" \
      --trusted-input "$RUNNER_TEMP/trusted-input.json" \
      --out "$RUNNER_TEMP/fresh-verdict.json"

Token stays in environment and is never echoed; the GET metadata endpoint
does not permit redirects. Gate checks clean HEAD, exact CI S and finally
origin/main via git ls-remote; if main changes the gate stays open. Upload
fresh-verdict.json (including blocked outcome), job logs and matching
implementation-coordinator verdict under S. F0 sign-off alone is not final
release acceptance. Missing credentials, proof inventory or provider, failed
native/QA test, skipped/unsupported scenario, or inconclusive replay is red.

## Common manifest fields

Every manifest contains:
    schemaVersion: 1
    kind: <slot name>
    productSha, verificationSha, checkoutSha: S (full 40-character SHA)
    runId, runAttempt: exact CI integers
    repository: ogdakke/plasma
    jobName: policy.jobs[slot]
    contracts: exact SHA-256 map CONTRACT_PATHS in gate.py (all keys)
    pins: exact SHA-256 map PIN_PATHS in gate.py
    toolchain: exact map returned by pins_for(checkout)
    status: pass

Producer wrappers can call pins_for() on clean checkout for exact contract,
package and Lean/Blood pin maps. That does not prove a compiler was used:
the trusted build job must run pinned installer and actual build. The checked
pins include compiler lock, toolchain/provenance, product/web/Lake manifests
and proof inventory. Any moved contract/pin requires recapture/rebuild.

### Build
    products: {
      "native-release": {"kind":"native-release","path":"plasma","sha256":"..."},
      "browser-static": {"kind":"browser-static","path":"web.tar","sha256":"..."},
      "container-oci": {"kind":"container-oci","path":"plasma.oci.tar","sha256":"...","imageDigest":"..."},
      "sealed-lease-replay": {"kind":"lean-oracle","path":"...", "sha256":"..."}
      ...
    }
All requiredBuildProducts in policy must be present. OCI imageDigest is the
actual OCI manifest SHA256 without prefix; gate verifies index descriptor
and corresponding manifest blob without extraction. Archive SHA binds actual
image export bytes. A separately built mutant is kind native-mutant with
baselineProduct, mutationId, sourcePatch and sourcePatchSha256. Mutant bytes
must differ from release bytes; no instrumented binary is eligible as a
release-artifact capture.

### Proof
    audit, auditSha256: exact pure named Lean kernel axiom output file
    proofInventorySha256: candidate proof-inventory.tsv digest
    auditCommand: actual reproducible command
    historicalRegression: pass
    modelChallengeCount: positive integer after actual checks
Use actual lake/env Lean kernel output; the gate checks every named inventory
entry against its reviewed axiom allowlist. Historical model/regression
success is recorded as such, never considered a fresh implementation trace.

### Product QA
    cases: [{id,status:"pass",passed,failed:0,skipped:0,
             artifactRefs:[{artifact,sha256}],command,log,logSha256}, ...]
All requiredQa keys in policy must pass with positive counts and actual
appropriate release artifact kinds (native, browser, OCI). Log SHA is checked;
producer job executes the actual named product tests, not fabricated counts.

### Fresh capture (F12/F13/F14)
    cases: [{id,scenario,adapter,adapterVersion,backend,storage,client,layer,
        artifact,artifactSha256,relatedArtifacts:[{artifact,sha256}],
        traceRunId, traceToolchain, trace,traceSha256,recordCount,
        evidenceClass:"release-artifact",status:"captured",command}, ...]
Exact case IDs, adapter names/versions and target are in policy.json. Browser
capture includes related browser-static archive digest. The selected browser message-roundtrip/restart-readback/task-lifecycle/uncertain-refresh v2 independently hashes actual extracted static tree bytes against the verified archive at join and requires Chromium 161.0.8219.4 / Playwright 1.66.1 for release. Diagnostic browser artifacts are rejected by join. Artifact main digest
must refer to verified build native-release, not test instrumentation. Use
unique per-scenario traceRunId, raw F0 v1 TraceRecord JSONL. Every record
header pins S as productSha and verificationSha, exact case runId/layer/backend,
release artifact digest and all C2/C3/C4/C6/C8 hashes. Header toolchain text
matches the case. Matching invocation/response, no inconclusive response,
sequence, authoritative intervals when recorded, known predecessors,
nonempty independent durable readback and exact trace digest mandatory.
An uncertain response is recorded as unknownCommit, not guessed rollback or
invented success. Captures contain no real credentials or raw lease secrets;
actual capture adapter owns privacy/redaction and source of time information.

### Replay
    cases: [{id,captureJob,captureManifestSha256,traceRunId,traceSha256,
      artifactSha256,adapter,adapterVersion,relatedArtifacts,
      handler,handlerSha256,modelFiles:{relativePath:sha256},
      oracleArtifact,oracleSha256,witness,witnessSha256,
      assumptions,assumptionsSha256,bounds:{...},verdict:"accepted",
      reason,command}, ...]
Before a live mapping can pass, F0 registers a reviewed handler for each
case in policy.json: {path,modelFiles:[relative paths],oracleArtifact}.
No generic "accepted" string or stored witness suffices. Gate cross-links
independent capture manifest digest, trace bytes and model/witness/checker
digests, then reruns only the reviewed handler from S:
    python3 <handler> --trace <actual trace file> --witness <witness file> \
        --oracle <verified built oracle> --case <case id>
Handler must independently reconstruct/check exact raw observations and
causal/decision evidence, not merely replay an unconnected synthetic witness.
It returns JSON {id,traceSha256,witnessSha256,verdict,reason}, and join
requires identical result. Missing handler is unsupported/blocked. Handler
runs with a reduced environment (no CI token), fixed timeout, no shell or
manifest-provided command. The eighteen selected serial SQLite and PostgreSQL HTTP message/restart/task-lifecycle v2, Chromium UI message-roundtrip/restart-readback/task-lifecycle/uncertain-refresh v2, official SDK delegated MCP HTTP message-roundtrip v2, and separate official SDK local-credential MCP stdio message-roundtrip v2 handlers are registered; other
unsupported mappings remain blocked.

### Independent challenge
    cases: [{id,kind,expectedReason,observedReason,verdict:"rejected",
      artifact,artifactSha256,input,inputSha256,handler,handlerSha256,command}, ...]
Required roles and exact intended rejection reasons in requiredChallenges.
Negative witness uses the exact verified Lean oracle named by policy; native implementation mutant
uses separately verified mutant artifact and baseline. Register reviewed
independent handler path, then rerun:
    python3 <handler> --input <fresh control> --artifact <checked artifact> --case <id>
It returns JSON {id,verdict:"rejected",reason,inputSha256}; intended reason
must match policy. A mutant or malformed specimen that fails for an unrelated
reason is not counted. Three exact semantic witness challenges pin the `current-lease-replay`
build artifact. The native mutant remains blocked.

## Tests and limitations

Run local synthetic gate tests:
    PYTHONDONTWRITEBYTECODE=1 python3 verification/tests/fresh/test_gate.py
The test seam mocks CI provider metadata and handlers; it cannot output a
release-grade verdict and never runs cli() or deploys anything. Tests are
not live capture evidence. The API trust boundary, release artifact build,
fresh adapters and workflow registration remain separate gates. No blanket
formal verification claim. Additional nonmandatory capture cases are listed
separately as ineligible for release rather than silently counted.

### Independent F16 structural checks

Fresh trace invocation and response records require the exact symbolic caller object (principal, actor, authEpoch) and matching operation/caller across each pair. Explicit predecessor IDs must refer to an earlier completed invocation or unique earlier independent marker; future references and cycles cannot establish real-time order. An in-flight operation-scoped barrier may use the operation ID as an annotation, but does not establish its completion. Independent readback/frames/barriers use distinct IDs, and responses plus readback must contain nonempty actual observation objects. Registered adapter handlers still verify scenario-specific semantics, decision-time adequacy, and completeness: structural acceptance is not a replay verdict. Historical captures are not reclassified as current release evidence.

For the selected OCI image manifest, validate index/descriptor type, size and digest, verify the referenced actual manifest/config bytes and every referenced layer's content digest and size, check config/rootfs shape and reject duplicate archive members. This checks content-address completeness, not runtime compatibility, uncompressed filesystem semantics or clean installation; required Docker QA remains separate. Registration of one narrow case does not close any other unsupported mapping.

### Genuine proof and Lean product producers

On the pinned main candidate checkout, bootstrap the exact Lean toolchain using
`verification/bootstrap-lean.sh` and place its `bin` first on PATH. The trusted
`fresh-proof` job invokes:

```sh
python3 verification/fresh/proof.py --checkout "$GITHUB_WORKSPACE" \
  --candidate "$GITHUB_SHA" --out "$RUNNER_TEMP/proof"
```

This runs the full model/historical gate, exports its exact checked kernel
axiom audit, rechecks the exact inventory using the join's proof checker, and
records the actual number of independent current-C2 model challenge outcomes.
It retains the regression log in the producer's artifact directory. A failed,
empty, skipped, wrong-candidate or wrong-kernel run cannot create a passing
manifest. No native service trace is inferred from this result.

The `fresh-build` job builds the Lean reference artifacts once with:

```sh
python3 verification/fresh/pack_oracles.py --checkout "$GITHUB_WORKSPACE" \
  --candidate "$GITHUB_SHA" --out "$RUNNER_TEMP/build"
```

The wrapper requires every policy `lean-oracle` target to exist in the exact
Lake package. It builds them with the pinned kernel, copies each executable
under `oracles/`, verifies its digest and emits `lean-products.json` with the
exact S/run/attempt/contract/toolchain pins and `products` map. It is a
**fragment**, not a substitute for the full native/browser/OCI build manifest.
The coordinator verifies pin equality and merges its product entries with the
other actual built products; no missing products may be invented. Artifact
extraction can reset executable permissions; restore executable mode on the
verified oracle files before running them, without altering the digests.

Both scripts require a clean exact checkout and main CI environment for
release-format output. Explicit `--diagnostic` runs local actual model work but
writes only diagnostic results or diagnostic product fragments, not release
manifests. The join must still independently authenticate provider artifacts.

### Independent browser-static build fragment

`python3 verification/fresh/browser_static.py --checkout "$PWD" --candidate "$GITHUB_SHA" --out "$RUNNER_TEMP/browser-products"` requires an exact clean main CI checkout and Node 24. It installs the checked-in npm lock once with scripts disabled, typechecks/builds Vite once, installs and launches the exact pinned Playwright Chromium runtime, and packs only the resulting regular static files into deterministic USTAR `web.tar`. `browser-products.json` is `kind: browser-build-fragment`, with common exact S/run/attempt/contracts/pins/toolchain metadata, a single browser-static product row, and actual browserRuntime receipt (runtime versions, source hashes, tree digest, count/bytes). `verify_fragment` checks the downloaded archive digest, deterministic metadata and independent static tree against that receipt. The coordinator must authenticate the fragment's producer and artifact with same-run direct needs and provider metadata; this fragment is not a full build manifest. `--diagnostic --diagnostic-chromium <path>` emits a separately named local-only fragment and accepts a different actual Chromium executable, never release evidence. No user data, browser session or raw traces are included.

### Selected native U4 CLI F14 captures

Capture/Clients/cli_message_capture.py --scenario message-roundtrip|restart-readback and Capture/Clients/cli_task_capture.py use the actual native board client process over TCP with signed local owner-agent PKCE, protected credential files and independent privileged readback. CLI task creation is not exposed: the task-lifecycle case explicitly starts from an actual separately authenticated signed owner HTTP preseed barrier, then captures actual delegated CLI claim/renew/release/reclaim/wrong/stale proofs/completion/restart. No fictional CLI create or editing feature is claimed. Native CLI root retry is exact; keyed direct reply uses actual --after ROOT guard plus independently checked normalized SQL digest. Other authorization/race/expiry/unknown and keyed reply retry remain excluded.

Release invocations require --build-dir plus direct --build-trust in approved private v2 context, and an external bundle freshly installed with exact source cli/install.sh, source package.json/lock, actual SDK 2.6.0, official Node v24.24.0 independently verified --node-sha256. Capture checks all safe regular bundle bytes/tree digest before/after, exact helper/package/lock, native release and verified maintained native libpq from same-run build. Marker is mandatory for CLI release join. Manual local diagnostic bundle may lack copied package/lock and is never admitted as release.
