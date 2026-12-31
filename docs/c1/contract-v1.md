# C1 / Board toolchain contract v1.0

The coordinator owns Board's root package manifest, `package.lock`, global entry,
CI, and routing. C1 supplies a reproducible installation and tested package
layout. Do not copy fixture implementations into the product.

## Compiler and layout

Use [Blood v0.0.26](https://github.com/anomalyco/blood/releases/tag/v0.0.26),
release tag commit `5e39bf1df33b6f948a10ad29dc8060682bf0233d`. The tag was
verified through GitHub's git/ref API; platform SHA-256 values are in
`toolchain/blood.lock`. The Linux binary prints `blood 0.0.26 (#9278c48e, store
vintage #33f2e756)`; macOS prints `blood 0.0.26 (#26b18274, store vintage
#33f2e756)`. These internal build IDs are not substitutes for the source
release commit. Use prebuilt compiler and its accompanying std-store
as a pair. This is a pre-alpha compiler with no compatibility guarantee.

```sh
sh toolchain/install.sh /path/to/new/blood-0.0.26
export PATH="/path/to/new/blood-0.0.26:$PATH"
blood --version
sh tests/c1/run.sh
```

Clang 16+ and a native linker are needed; the tested version is Clang
19.1.7. Linux x86_64 release targets x86-64-v3 (AVX2/BMI2, glibc >=2.27);
Linux arm64 and macOS 15+ arm64 archives are published. Use `BLOOD_CPU=generic`
when explicitly building Board for older supported target CPUs; this does
not lower the already-built compiler's own CPU requirements. Docker runtime
images should include the native libc/loader required by the actual binary,
not assume static linking. Verify with `file`, `ldd` and actual run.

A single package gives all agents a stable namespace prefix, without
workspace dependency declaration conflicts. The tested root manifest shape:

```blood
Package {
    name: "plasma"
    src: "src"
    entry: "plasma.main"
    toolchain: "0.0.26"
}
```

- Production code is `src/<owned path>/<name>.blood` with namespace
  `plasma.<owned path, slash→dot>`. `src/main.blood` is `namespace plasma`.
  This mapping is valid for *all* source paths in the swarm plan (e.g.
  `src/contracts/domain/contract.blood` → `plasma.contracts.domain`,
  `src/db/sqlite/repository.blood` → `plasma.db.sqlite`, `src/api/plasma/routes.blood`
  → `plasma.api.plasma`, `src/mcp/http/transport.blood` → `plasma.mcp.http`).
  For a single-file owner use a folder as shown; no nested package manifests
  in the production `src` tree. Use fully qualified symbol paths; Blood has
  no import declarations. Public exported functions and fields use `pub`.
- `/web`, `/skills`, `/deploy`, `/design`, `/toolchain` are non-production
  namespace paths unless the coordinator creates an explicit package.
- `/tests/<id>/` can be a standalone probe (`Package` and optional lock) or
  black-box harness. They aren't implicitly discovered by a `src: "src"`
  manifest. In-module negative/unit tests can be `_tests.blood` siblings
  inside the module owner boundary; run black-box harnesses separately in CI.
- Contracts use versioned interfaces and fixtures; error variants must be
  recoverable failures, not runtime traps. A single trap in an HTTP handler
  can terminate the entire process (upstream HTTP README).
- Only the coordinator edits root `deps`, `grants`, or `package.lock`.
  `blood pkg add NAME` prints required authority declarations without changing
  files when approval is needed. First-party `.Blood` dependencies resolve at
  the pinned compiler tag. After adding exact capabilities, run `blood pkg
  lock`; retain the generated lock. `blood --frozen check/test/build` after
  `blood pkg fetch` rejects changed/unavailable locks instead of silently
  fetching newer packages. Don't grant authority speculatively.

## HTTP boundary

`tests/c1/http` proves the upstream HTTP route/handler and real sockets on
Linux. `http.App` provides `routes(mut b: http.RouterBuilder) fails { http.RouteConflict }`
and `handle(mut req: http.Request) -> http.Response`. Route IDs are set by
`b.add(.Get, "/health", 1)?`; `http.unmatched_response(req)` handles no-match;
`http.Response.text(status, text)` returns a response. `http.call(.Get, "/health")`
under `http.Call.Loopback` does **not** fail. `http.serve(port)` binds loopback;
use explicit `http.ServeOptions` and `http.listen_on` for container binding
and a signal-aware drain after R2 verifies that lifecycle. The test pauses a
partial body while 32 independent clients get correct responses, finishes the
partial request, abandons another connection and confirms recovery and 404.
It does not prove arbitrary handlers can run simultaneously in worker pools,
shutdown semantics, authentication, TLS, or streaming product features.

Use the exact `tests/c1/http/package.blood` HTTP capabilities and transitive
grants; lock resolves `http`, `html`, `schedule`, `tls`, `tls.io` at the
release commit. The lock bringing in TLS does NOT authorize using native
Blood crypto for production. See the [pinned warning](https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/http/README.md).
The crypto, BLAKE3, JWT and TLS libraries are unaudited; web socket handshakes
also use the early crypto package. Use vetted native/sidecar libraries and an
explicitly validated mature TLS/OIDC boundary (C3/A1/A5/C5); don't substitute
Blood JWT/TLS or implement cryptography from scratch. Any non-Blood adapter
must be explicit, reviewed, and tested; do not pretend unsupported operations
work. For internal cleartext networking keep it loopback/private with a
trust boundary and authenticate the side that invokes Board. Native SQLite,
PostgreSQL, S3, OAuth and MCP support require their own C lanes' evidence.

## Evidence, 2026-12-29

- Linux x86_64 Debian 13, AVX2/BMI2 available; compiler asset verified exact SHA.
- Clang 19.1.7 (Debian 3+b1) linked from temporary extracted packages, no system
  changes. Generated `blood new` smoke: native test 1/1, check, lint 0,
  native ELF executable said `hello from smoke`; source-layout probe: check,
  1/1 native, lint 0, build and exit 0.
- HTTP probe: exact pinned 5-package lock; native 1/1, check, lint 0,
  development and optimized native ELF builds. Exact `tests/c1/run.sh`
  passed: 32 independent HTTP roundtrips while another body was incomplete
  (0.019 s dev, 0.020 s release), resumed body, disconnect recovery and 404
  all pass. `ldd` on release reports libc and the Linux loader only.
- macOS 27.3.1 arm64, Apple Clang 21.0.0: exact same pinned archive installer
  and `sh tests/c1/run.sh` passed in an isolated temporary checkout and cache.
  Both native tests passed 1/1, check and lint 0 each, layout build/exit 0;
  dev and release HTTP builds passed all 32 independent roundtrips during a
  partial body (0.031 s dev, 0.020 s release), resume, disconnect and 404.
- Docker daemon is not available on the Dot Linux environment, Linux container
  build/run is not verified by C1; O1/Q6 must test that separately. Linux
  arm64 archive is pinned but not executed by C1.
- Without Clang, native test fails explicitly `could not start clang`; install
  native Clang and rerun rather than switching to VM tests as build evidence.

Reproduce with `sh tests/c1/run.sh`. The two independent packages share no
production source; the Python harness opens only loopback sockets. No cloud
resources, credentials, or deployment were created.
