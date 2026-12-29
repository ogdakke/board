# Native root CI fan-out and safe caching

Measured baseline: exact main `b229f3605b3dbb9e962d4ec48db4979db137d232`, successful [Board checks run 52537381388](https://github.com/ogdakke/plasma/actions/runs/52537381388), native-root job 162546015590. Times from actual job log timestamps (not this patch):

| Existing serial root step | Measured seconds |
|---|---:|
| Checkout, pinned toolchain and provider prerequisite | 18.8 |
| Root fetch, check, native tests, lint, optimized build | 183.93 |
| R1 and root CLI/migrate | 13.07 |
| Signed native service smoke (50/50 requests) | 14.49 |
| Node setup + actual Chromium UI | 33.87 |
| Four-provider sequential matrix | 82.35 |
| Required live C2 HTTP | 2.84 |
| Design check | <1 |
| **Full successful native-root elapsed** | **349.8** |

Observed provider completion intervals: ~9.5 seconds SQLite-local (includes package setup), 19.9 SQLite-S3, 16.6 PG-local, 22.2 PG-S3, plus ~14.2 seconds cleanup before next step. Baseline root was the critical observed lane. Previous independent contract C4 native build ~132 seconds, D1 ~63s, Q2 ~96s; see [parallelization.md](parallelization.md).

## Change, preserving coverage

- One exact root build keeps all frozen native checks, tests, lint and optimized build. Immutable artifact ID is returned directly by the same-run upload job; inner TAR digest from the build job output is independently checked before any file extraction. Check exact checkout SHA, run ID and attempt, Blood lock, runtime platform, binary checksum, libpq checksum and actual maintained libpq runtime version. Only regular, bounded, named files are accepted and the loader must resolve libpq from the private verified artifact directory. No binary reused across candidate revisions, and no credentials, provider fixture, user data or DB in the bundle.
- Eight independent root checks (CLI, smoke, actual browser, actual C2, four explicit SQLite/PG × local/S3 fixtures). Each gets its own scratch and fixture identities, new data, same verified binary and library, and exactly the previous acceptance commands. Provider selectors use the existing native fixture's `--only` argument; PostgreSQL/S3 downloads run only in lanes that actually use them. The original `native-root` required check aggregates both build and all matrix successes; any failure, cancellation or skipped lane keeps it red. The contract/repository aggregate gates are likewise retained.
- Run `tests/coordinator/test_root_artifact.py` in the build job; it checks actual Git-clean provenance, digest and wrong revision/run/attempt/platform, incomplete/tampered archive, traversal, symlink, duplicate path and exclusive destination. A partial failed-job rerun cannot reuse a previous attempt's artifact: **re-run all jobs** for native-root if a new attempt is required. Main candidate runs never cancel one another; only superseded PR runs cancel.
- Use only official full-commit Node24 actions. Checkout v7.0.1 `3d3c42e5aac5ba805825da76410c181273ba90b1`, setup-node v7.2.0 `8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce`, cache v6.1.0 `55cc8345863c7cc4c66a329aec7e433d2d1c52a9`, upload-artifact v7.0.2 `cf430e030ddbb5b0abf93d22962f4752f3646cd9`, download-artifact v8.0.2 `9000827ccba6bdab643e8b6fd33ac0654aef8333`: each exact official tag and stable published release metadata verified, exact action YAML `runs.using=node24`. Download action digest mismatch fails explicitly. Read-only contents permission; no persisted Git credentials.
- Cache public raw Blood release archive only: exact lock/install/runner OS/arch key, no broad restore keys, one main-only writer. Installer rechecks trusted SHA256 on every cache hit before tar/executable; mismatch fails closed. Never cache extracted compiler, build outputs, DBs, Python virtualenvs or unverified wheels. npm cache uses exact committed lockfiles and every `npm ci --ignore-scripts` remains. Python requirements are version-pinned but not hash-locked, so fresh installation remains mandatory; no executable wheel cache introduced. Playwright and Lean downloads retain their existing installation/check paths rather than introduce unnecessary executable caches.
- Reuse the existing runner's maintained libpq only if verified prerequisite succeeds; otherwise repeat exact PGDG installation. Root baseline observed runtime 190000. Exact PostgreSQL 17.12 and signed PGDG 19.0 runtime/header layout independently tested; artifact manifest records actual version, never falsely labels a different maintained runtime 19.

## Expected timing, not a measured optimized CI result

On a warm runner with available concurrency, root build ~190–210s, artifact transfer/fan-out and aggregate ~5–15s, longest independent consumer ~35–55s (browser or provider). Estimated total **230–280s**, about **20–34%** faster than the 349.8s observed baseline. Runner queue/transfer overhead can reduce or reverse gains; report actual successful new CI job timestamps before claiming achieved speedup. Local verified archive miss 9.07s versus no-network hit 1.70s (7.37s saved, excluding GitHub cache-service overhead); actual GitHub baseline installation only ~3.1s, so do not claim that local cache speedup transfers directly. No compiler job-count increase without memory measurements; no quality gate removed. Regression suite and YAML checks are local structural validation, not a successful GitHub optimized workflow run.
