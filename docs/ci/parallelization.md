# CI parallelization (historical run 52536018262)

Measured from GitHub Actions raw UTC log timestamps on run `52536018262`, not a synthetic timing model. `native-root` failed during libpq setup after 26 s and `native-providers` failed the old A3 oracle after 70 s; downstream root measurements are unavailable. Do not treat the estimate as observed end-to-end speedup until a successful full run reports elapsed time.

| Observed job | Wall time | Relevant step |
|---|---:|---|
| native-contracts | 224 s | C4 combined SQL/native ~154 s; SQL oracle ~0.07 s, native fetch/check ~22 s, release compile ~132 s |
| native-repository | 169 s | D1 actual process probes ~63 s; Q2 actual independent harness compile + eight tests ~96 s |
| domain-native (browser) | 148 s | unchanged |
| domain-native (messages) | 130 s | unchanged |
| lean-verification | 123 s | unchanged |
| native-trust | 120 s | unchanged |

## Safe independent jobs

* `native-contracts-general` runs all existing C1/C2/C8/C3/C6/M1/C7/C5 commands and keeps the C6 schema artifact in the same job as M1 (a real dependency).
* `native-contracts-database` runs both the independent C4 SQL contract probe and the original frozen native SQLite adapter check/build/invocation. Neither command, compiler profile nor assertion set is changed.
* `native-repository-d1` runs the full actual D1 scope/transaction/race suite. `native-repository-q2` independently builds the actual D1 source into the existing Q2 binary, and retains `Q2_REQUIRE_NATIVE=1` plus all eight original independent runner tests. They have no artifact or database-state dependency: each runner uses its own private `RUNNER_TEMP`.
* Original `native-contracts` and `native-repository` status-check names remain as explicit aggregate jobs. They run even when a prerequisite fails/skips and reject every result other than `success`. No test is skipped on another lane failure; no `continue-on-error` or reduced compiler/check profile. Check requirements that use the existing names keep their original complete semantics.

Estimated wall time for the historically measured lanes: the 154 s C4 work plus about 5 s setup and a small aggregate runner startup yields about 159–164 s, general contracts ~70 s; D1/Q2 ~73/106 s including repeated setup. The prior 224 s observed critical successful lane therefore should fall ~27–29% to ~159–164 s under sufficient GitHub runner capacity, before unknown native-root full completion time. Additional runner minutes and queue limits can offset gains; inspect future exact-main log timestamps and compare completed green workflows before claiming savings.

Caching and root service fan-out are intentionally separate lanes: caches may contain verified pinned downloads/dependency stores only (full lock/source/toolchain/platform key and integrity revalidation), never unverified executable/test artifacts, bypassed test results or credentials. Root service build reuse must prove exact source/runner/profile identity and preserve every actual four-provider/browser/C2 gate.
