# CI critical path audit (2026-12-30)

Actual public GitHub Actions run and job timestamps from [`7a99cc7`, run 52803656017](https://github.com/ogdakke/plasma/actions/runs/52803656017) and [`a6c1695`, run 52811152771](https://github.com/ogdakke/plasma/actions/runs/52811152771). Both completed successfully (42 job records, including the conditional legacy/formal dispatch skips). The root's public aggregate is independent of the later formal partial producer joins. Numbers are elapsed seconds, not CPU seconds or a benchmark of this change.

| Job / workflow | 7a99 | a6 |
|---|---:|---:|
| Entire Board checks | 745 | 703 |
| native-root-build | 280 | 244 |
| All root lanes complete from run start | 355 | 319 |
| fresh-proof | 196 | 163 |
| fresh-oci-build | 53 | 53 |
| fresh-build | 241 | 204 |
| fresh-challenge | 69 | 35 |
| fresh-native-challenge-join | 36 | 39 |
| fresh-product | 135 | 161 |
| fresh-product-join | 22 | 27 |

The observed critical path is root optimized build → OCI producer → complete fresh build → product producer → product join. The first root run spends about 225 seconds on optimized codegen/link after its frozen package/check/native-test/lint sequence. Fresh build spends 136–141 seconds on the independently instrumented comparator build and ~19–20 seconds uploading the complete artifact. The last product step spends 92–107 seconds on the actual four single-mode provider cases and OCI clean-install fixture. Independent lanes complete sooner; a6 also had some initial jobs queued for 50–120 seconds but that was off this critical path. Do not equate root status latency with full workflow completion.

Archive sizes on 7a99, from the public run artifact metadata: 347.74 MiB Lean products, 286.96 MiB OCI products, 2.66 MiB browser products, 526.97 MiB combined fresh build, 5.83 MiB native root bundle. The complete fresh build is downloaded again by challenge, challenge join, product, product join. That repeated transfer is substantial: a6 product alone took 45 seconds downloading it. The exact combined manifest and byte verification are required; do not make a consumer trust an unverified subset or reuse build results from another commit.

## Small safe transfer change

The three separate Lean/browser/OCI downloads in `fresh-build` use the exact same immutable direct-needs IDs in one invocation of the existing pinned [`actions/download-artifact` v8.0.2 implementation](https://github.com/actions/download-artifact/blob/9000827ccba6bdab643e8b6fd33ac0654aef8333/src/download-artifact.ts). Its ID list is comma-separated, it requests each artifact by ID with the expected archive digest, and it downloads up to five concurrently. `merge-multiple: false` saves each in the original producer-named subdirectory. A missing artifact leaves the exact required producer directory/file absent and the producer's existing independent validator fails closed; no name-based selection or wildcard is used. All three original producer-specific direct ID/archive/manifest digest fields remain unchanged, as do the trusted run/attempt/candidate, per-file digest checks, final manifest, compiler commands, tests and job dependencies. No changes were made to native capture, comparator, replay, provider cases, historical witnesses or release attestations. No new cache or external runner is introduced.

The old serial Lean/OCI downloads alone took 35 + 10 seconds on 7a99; all three transfers took 7 + 1 + 5 seconds on a6. Under sufficient network capacity grouping could hide up to approximately 6–12 seconds; bandwidth contention and extraction cost may mean no gain. This is a safe small optimization, not a measured improvement. Compare exact successful next-main job timestamps before claiming a speedup. Local static verification compared every other job and all producer metadata byte-for-byte, checked the exact original ID set, producer naming/paths, unchanged command options and Bash syntax. The existing Lean/browser/OCI fragment and formal-trust synthetic tests passed 36/36. No additional hosted run was initiated for this patch.

Potential larger future work, not made here: measure compiler memory/parallelism before changing `BLOOD_JOBS`; investigate lossless cross-file archive compression of similar Lean oracle executables or a fully authenticated segmented artifact protocol so repeated consumers do not retransmit unrelated bytes. Preserve the same artifact/source/toolchain bindings, exact inner digests, independent comparator rerun and fail-closed provenance; benchmark on isolated green runs first. Do not merely remove checks, trade verified immutable binaries for cached executables, or parallelize fixture processes with unresolved resource/port contention.
