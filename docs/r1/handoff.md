# R1 — runtime configuration implementation (C7 v1.0.1)

Owner: `src/runtime/config`, with native unit tests colocated and the isolated
native executable/black-box harness under `tests/r1`. Production module:
`plasma.runtime.config`. Consumes C1 Blood v0.0.26 commit
`5e39bf1df33b6f948a10ad29dc8060682bf0233d` and C7 v1.0.1 commit
`5af89a382555cf639478e65be491e3962cf7d81b`.

## Registration (coordinator)

The root manifest must add this capability-free dependency, then run
`blood pkg lock` and commit the regenerated lock:

```blood
Dep { name: "toml", source: .Blood }
```

The exact tested lock entry is TOML v0.1.0, path `pkg/toml`, ref
`refs/tags/v0.0.26`, upstream commit `5e39bf1df33b6f948a10ad29dc8060682bf0233d`,
`blake3:8a6e9b4319d2960b54e8b4e28c98e7ed8ea0cc2a61a0a713363bc9de0174becc`.
No extra grants. No shared or root manifest/entry point edited by R1.

Entry point (R2/coordinator calls through `provide { std.sys.Host }`):

```blood
match plasma.runtime.config.load_host() {
    .Valid(config) => {
        // CheckConfig: print redacted_summary(config), exit 0.
        // Migrate: invoke D3 explicitly, no auth/blob/listener.
        // Serve: invoke R2 dependency/migration/readiness lifecycle.
        // Neither the config check nor the config object is readiness.
    },
    .Invalid(errors) => {
        // Print ConfigError.render(errors[i]) to stderr, exit
        // ConfigError.exit_code(errors[0]) (64 CLI_USAGE or 78 config).
    },
}
```

`load(argv, entries, cwd)` takes the raw environment entries and an absolute
effective working directory; needs `std.sys.Fs`. `load_host()` enumerates
real environment/argv raw bytes to distinguish missing vs invalid UTF-8;
needs `std.sys.Fs` and `std.sys.Env`. `LoadResult.Valid(ValidatedConfig)`
holds the command, typed mode/migration settings, canonical data directory
and SQLite/Postgres enum. Serve/check also populate optional ServerConfig,
StorageConfig, OidcConfig and UploadConfig. Migration-only config skips all
server/auth/blob construction and reads only required DB secrets. Provider
constructors must consume the typed enum, not reread environment or defaults.

Server bind is native strict IPv4 host order (`bind.bits()` for R2).
Public URL canonicalized to origin without trailing slash/default port;
raw credentials/query/fragment/path, invalid host/port, insecure non-loopback
origins and changed local port mismatches are rejected. HTTPS config does not
prove TLS ingress; R2/O1 must verify the private boundary. Storage S3 contains
exact endpoint, region (Blood escaped identifier `r#region`), bucket,
addressing enum, optional prefix, explicit redacted key/token handles.
UploadConfig exposes independent request/object/staging concurrency/chunk
limits (outer cap on ServerConfig). R2/S3 must enforce them at runtime.

## Safety decisions / limits

- Strict TOML 1.0 parser, no flattening/coercion, native TOML types and whole
  document duplicate validation. Configuration file must be regular and
  bounded to 1 MiB. No implicit search. Environment overrides file, defaults
  applied only when absent. Explicit file/path or syntax/missing value failures
  never fall back. All unknown Board keys/tables fail. Known-key diagnostics
  use canonical names; arbitrary unknown key text is intentionally not echoed.
- The result error list records the first deterministic validation failure
  (no guessed partial config); environment entries are sorted by raw key bytes.
  Understood fields' numeric syntax/type and bounds are validated per input
  layer; cross-field semantics use effective merged config.
- Secret files use nonblocking nofollow open, descriptor metadata and bounded
  read on that same descriptor. Reject world/group access bits, unknown POSIX
  mode, non-regular file, final symlink, invalid UTF-8, >64 KiB, empty/NUL,
  embedded line breaks, and simultaneous direct/file sources. Trim at most
  one final LF/CRLF, preserve spaces. Use private 0400/0600 regular bind
  mounts and protect parent directories; no symlinked mount fallback. File
  path/value are never included in an error.
- Secrets are wrapped in `std.Redacted<str>` solely as an accidental-log
  barrier (this wrapper does not implement crypto or guarantee memory wiping).
  Code never calls Blood crypto, token generators or Redacted cryptographic
  functions. Trusted maintained providers alone explicitly expose these
  handles for consumption. AUTH keys require exact independent canonical
  32-byte unpadded base64url values, no claimed entropy validation.
- PostgreSQL DSN validation checks the explicit accepted URI scheme, nonempty
  remainder and absence of raw whitespace/controls. The real libpq boundary
  must parse DSN semantics and attest TLS and connectivity before readiness.
  Similarly S3 validates configured endpoint syntax, branch and presence of
  driver-specific settings, but does not check remote availability or privacy.
- Paths are absolute, existing symbolic prefixes are resolved for data/provider
  paths, SQLite/blob overlap (including nested and symlink aliases) is rejected.
  R2/S1/D1/O1 own directory creation, permissions, mount protection, lock and
  file type readiness. Config never creates state, opens DB, contacts a remote
  service or exposes a provider.
- `redacted_summary` emits only fixed labels, mode/driver and validated port,
  omitting paths, URLs, credentials and client IDs. The test-only entry exposes
  validated non-secret fixture origin and bounds to assert C7 fixture values.
- No Windows runtime claim; native Linux proof. Native macOS config gate not
  independently run by R1. Root still needs manifest dependency registration
  and CLI routing; D3/R2 and providers remain integration prerequisites.

## Verification

Run after C7 fixtures are in the tree:

```sh
sh tests/r1/run.sh
```

Optional first argument points at the exact C7 v1.0.1 config fixture JSON.
The runner creates a separate temporary package from the actual R1 production
Blood source (not a fake implementation), tests it natively, lints it,
compiles the optimized executable with the pinned TOML lock and then invokes
it with synthetic env/file cases. It touches only temporary directories.
CI should register `sh tests/r1/run.sh` after merging C7 and the R1 source.

Observed Linux x86_64 Blood 0.0.26 / Clang 19.1.7:
- Isolated package: check PASS, 3/3 native Blood tests, 0 lint findings,
  optimized native build PASS.
- Black-box harness: 6/6 test groups PASS, including **all 39 C7**
  conformance fixture cases and extra CLI precedence/usage, raw invalid
  UTF-8, no home search, missing config, private secret file UTF-8/CRLF/
  multiline/oversize/FIFO/symlink/permissions, shared PG/S3 schema selection,
  required/unused/conflicting fields, DSN and auth key redaction, malicious
  URL/path cases and symlink alias overlap, migration-only validation and no
  state creation. Test uses only synthetic credentials; no network or live
  Google/S3/DB resources.
- Scratch root package with TOML added to manifest: check/test/build verified
  separately. Root lint reports unwired exports until coordinator integrates the
  real R1 entry; isolated real R1 lint is clean. Root manifest changes excluded.

R1 implements parsing and validation. No real Board runtime, service readiness,
Google OAuth, database or S3 connection is claimed by this lane.
