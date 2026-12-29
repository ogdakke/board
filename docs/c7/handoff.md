# C7 handoff

Contract: [runtime/v1.md](../../src/contracts/runtime/v1.md) v1.0.1 aligns C1, C3, C4, C5, C6 and C8. The implementation lanes R1/R2/D3/A1/A5/O1 own runtime code; this commit does not enable Board runtime.

## Proven on Linux x86_64

Blood release v0.0.26, upstream commit `5e39bf1df33b6f948a10ad29dc8060682bf0233d`; compiler 0.0.26, Clang 19.1.7 per C1.
The actual native probe package is under `tests/c7/native`, isolated from coordinator's root package.
Dependencies pinned in its package.lock. It binds only to localhost and uses no actual secrets or public service.

- `blood --frozen check`: succeeded.
- `blood --frozen test`: 3/3 tests passed (strict TOML 1.0, preserves quoted/native scalar types, rejects duplicate keys even if a later layer would override them, rejects TOML 1.1 multiline inline tables).
- `blood --frozen lint`: zero findings.
- Native debug and release builds: passed.
- Real process integration on debug probe and 3 consecutive runs on release probe:
  - health requests return expected status/body; small POST works; over-cap body 413, over-cap header 431.
  - an intentionally stalled partial-body client does not prevent independent requests.
  - both SIGTERM and SIGINT: real kernel watcher, graceful native listener drain (~0.50s with 500ms drain option), handle stopping && done && !ready, clean 0 exit, port rebind.
  - private stable regular lock: nonblocking same-path second process refused, release and reacquire succeeds, symlink lock refused.
  - bounded regular secret file reader: regular private file accepted, oversize (65537 bytes), symlink, FIFO and nonexistent path rejected promptly; no payload output.

Run with verified Blood compiler/Clang, using same toolchain as coordinator:

```sh
cd tests/c7/native
blood --frozen check
blood --frozen test
blood --frozen lint
blood --frozen build -o /tmp/board-c7-runtime-probe
python3 blackbox.py /tmp/board-c7-runtime-probe
```

The test package's `ffi: Ffi {}` allows only std.os.Libc invocation to test
`std.os.lock_file` (no custom extern symbols). R2 needs coordinator approval
of this declaration in root manifest if using it; use explicit maintained
OS FFI only as necessary. TOML dependency `Dep { name: "toml", source: .Blood }`
resolves same pinned revision and no capabilities; coordinator must register it
when R1 needs it.

## Acceptance fixture design

`tests/c7/config-cases.json` contains 39 positive/negative scenarios for R1;
explicit version and synthetic secret placeholders; substitute ephemeral
canonical keys at test time. `tests/c7/lifecycle-cases.json` defines 14 cases
for R2/D3/O1/integration. Both JSON fixtures parse; the real Board adapter and
CLI do not yet exist. Treat fixture design separately from execution.

## Native caveats / integration requirements

- Native pkg/config's flattening loses native TOML types and empty unknown
  tables; choose direct TOML tree with strict 1.0 mode. C7 R1 obtains
  `std.sys.Env.vars_bytes` (per pinned source; not yet probe-verified). Secret
  file reader rejects final symlink but parent ownership remains operator/adapter
  responsibility.
- Native listener addr is u32 IPv4. No IPv6 claim at v1 until verified.
- Watch signals before creating worker threads on Linux. Native
  `BoundServer.run_on_signals` controls listener lifetime, not application
  operations; `ServerHandle.is_ready` alone is not Board readiness. Native drain
  may end a partial HTTP request; the test does not claim it committed mutations.
  Track admitted operations, DB outcomes and worker deadline independently.
  Forced second-signal behavior / hung transaction exit code 75 not yet tested.
- Native secret file and advisory lock testing verifies same-path OS semantics,
  not all path alias/mount attacks. Use stable canonical lock paths and
  parent ownership, never unlink the lockfile during shutdown.
- Public HTTPS requires a maintained authenticated reverse-proxy/TLS boundary.
  Do not use pre-alpha unaudited Blood TLS/JWT/crypto or accept a Google
  token as a Board token. Real OIDC/MCP, DB migrations and secret-bearing
  providers remain producer lanes.
- Docker daemon/macOS native lifecycle not exercised in this environment.
  No version release or deployment. No real Board runtime, schema,
  backup, auth or multi-node integration claim.

## References

Pinned upstream sources, with explicit version:
- https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/toml/README.md
- https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/http/server/server.blood
- https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/http/h1/conn.blood
- https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/signals.blood
- https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/fs/tree.blood
- https://github.com/anomalyco/blood/blob/5e39bf1df33b6f948a10ad29dc8060682bf0233d/std/sys/fs.blood
