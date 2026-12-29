# F13 actual PostgreSQL native B4/D2 capture

Exact composite product local commit `e556e7663284e07bf9598735b622b7b4d881d35d` (documentation-only child of tested `36967cc97ab2dc64ec3f0288aac178c24b21c3bb`, tree `e33746fea81daa6828bcac289becaede3417c04f` for the latter). Do not describe this local composite as a published root/deployed release. Product contains the actual native D2 libpq implementation and B4 explicit PostgreSQL port. Exact product, C2/C3/C4/C6/C8, Blood fixture, native binary, libpq and PostgreSQL server hashes are in the manifest.

The isolated test-only probe derives from the product's B4 native fixture and D2 actual TLS/SCRAM PostgreSQL 18.7 server fixture, preserving real signed synthetic OIDC login, browser principal verification, membership policy, transaction locks, task CAS, event append, rollback and error classification. Only fixture dispatch to native D2, clock input control with real-clock fallback, and a post-commit response-loss marker changed. These do not modify product source or its wire protocol. This direct native adapter intentionally exposes typed `COMMIT_UNKNOWN` and `BUSY`; the product H1 HTTP adapter currently maps those to generic 503 `unavailable`. No fake service/SQLite/SQL-only substitute, and no live user credentials or database.

Three actual PG histories:
- `sealed-expiry`: actual claim, wrong token/actor denied without changing prior state, statement fault rolls back, deferred foreign-key failure during actual COMMIT returns `COMMIT_UNKNOWN` and independent readback shows unchanged domain/projection/receipt/head/events. Actual authorized exact-expiry work returns `CLAIM_LOST` only after committed seal. Backward-sample retry stays denied with one expiry; authorized read in new process confirms ready.
- `cas-crossing`: controlled scope sample before expiry, immediate-CAS sample exactly at deadline. Native renew seals expiry and returns claim lost; committed wall floor checked against exact effective sample; backward retry stays denied.
- `real-race-and-loss`: real DB sample (fixture singleton absent) for four concurrent native OS processes, two authenticated principals. Exactly one claim winner and event. A deliberate PostgreSQL trigger raises actual SQLSTATE 40001 during live release, returning typed BUSY, no durable change; removing fault and explicit caller retry succeeds once. This is a serialization-failure **injection**, not proof of spontaneous SERIALIZABLE isolation conflicts (native writer uses READ COMMITTED). A second genuine claim commits, then test-only post-COMMIT/pre-output marker is observed and native process SIGKILL'd before client response; caller outcome remains unknown. Another PostgreSQL connection independently observes new epoch and exactly one new claim event. A new authenticated native process recovers the same caller-known symbolic token/epoch without a new event.

All snapshots use a separate TLS-verified PostgreSQL connection, independently check disposable data_directory and use repeatable-read read-only snapshots. Invocations and responses remain separate with explicit real-time precedence; concurrent response collection order is not asserted as server execution order. Fixture caller and lease secrets/digests are symbolic; event/task projections and receipt identity are captured without credentials. Raw failure and unknown outcomes remain visible, not recast into successful model histories.

Two accepted exact known-v2 F10 witnesses (3 steps each), with legacy unsupported-version and independent historical pin/version-only counterfactual semantic rejection. Additionally the strict F0 disposition checker accepts an explanatory 5-step candidate with actual statement fault and deferred-FK unknown followed by independently observed unchanged durable state plus known seal; unknown public response alone does NOT prove which disposition occurred. No sequential F10 claim for the concurrent or lost-response history, and no F11 exhaustive concurrent-history claim. Both strict-boundary oracle binary hashes and exact source hashes are in the evidence. Lean 4.19.0 validates all three raw F0 trace envelopes (80 records).

Reproduce with Blood 0.0.26, pinned libpq 17.12 distro headers/library, PostgreSQL 18.7 TLS binary distribution, Python fixture env (joserfc, cryptography, requests, psycopg 3.2.13), and exact F0 Lean 4.19.0 strict checkers:
```sh
flock /path/to/shared-native-build.lock sh verification/Capture/Postgres/build.sh "$EXACT_PRODUCT_REPO" "$OUT" "$LIBPQ_INCLUDE" "$LIBPQ_SO"
export LD_LIBRARY_PATH="$OUT/build/vendor/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
"$PYTHON" verification/Capture/Postgres/capture.py \
  --repo "$EXACT_PRODUCT_REPO" --binary "$OUT/pg-b4" \
  --helper "$OUT/build/fixture/helper_fixture.py" --python "$PYTHON" \
  --out verification/evidence/f13 --pg-native "$PG_NATIVE" \
  --model-repo "$EXACT_VERIFICATION_REPO/verification" \
  --oracle "$EXACT_VERIFICATION_REPO/verification/.lake/build/bin/sealed-lease-replay" \
  --legacy "$EXACT_VERIFICATION_REPO/verification/.lake/build/bin/lease-replay"
"$PYTHON" verification/Capture/Postgres/disposition.py verification/evidence/f13 \
 "$EXACT_VERIFICATION_REPO/verification/.lake/build/bin/disposition-replay"
```

Limit: fixture initializes actual D2 initial schema under migration lock; D3 version/catalog migration and root listener startup remain separate gates. This is browser-authorized direct B4, not delegated A4/A5 MCP/H1 full wire transport proof. Fixture post-COMMIT/output loss establishes client-facing uncertainty, not a deliberately dropped libpq COMMIT packet. Do not equate this local tested artifact with the deployed service.
