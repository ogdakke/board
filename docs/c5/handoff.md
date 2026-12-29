# C5 handoff — immutable private blob contract

Contract: [src/contracts/blob/v1.md](../../src/contracts/blob/v1.md), v1.0.0. First interface commit `a9ea1d434431b58ad109d74dc546df3719b801f7` on swarm/c5; final evidence committed as a follow-up. Ownership limited to C5. This is **contract and feasibility evidence**, not S1/S2/S3 production capabilities.

## Reproduce

Tested Linux x86_64 DotCloud, Python 3.12.16 and Blood v0.0.26 (upstream Blood commit `5e39bf1df33b6f948a10ad29dc8060682bf0233d`). All storage is disposable temp directories; no user or AWS resources.

**Local OS syscall proof (no dependencies):**

~~~sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests/c5 -p test_local_blob_contract.py -v
~~~

**Native Blood filesystem feasibility:** with pinned Blood/Clang19 local toolchain as coordinator/C1 instructions:

~~~sh
(cd tests/c5/native && blood --frozen check && blood --frozen lint && blood --frozen build -o /tmp/board-c5-native)
C5_NATIVE_PROBE=/tmp/board-c5-native PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests/c5 -p test_native_probe.py -v
~~~

**Real S3-compatible gateway proof:** SeaweedFS v4.59 release, upstream commit `60e76eee9075655a9020b59f1251431b2241f40a`; Linux amd64 executable from [official release](https://github.com/seaweedfs/seaweedfs/releases/tag/4.59). Artifact SHA-256 from GitHub release API:
`6d4d63ecde9772b34aea4a23d159179dab050ad5d0163d2718d619c88728d8ab`.
Verify archive before extraction. No Docker required, no cloud access:

~~~sh
work=$(mktemp -d)
curl -fL https://github.com/seaweedfs/seaweedfs/releases/download/4.59/linux_amd64.tar.gz -o "$work/weed.tar.gz"
printf '%s  %s\n' 6d4d63ecde9772b34aea4a23d159179dab050ad5d0163d2718d619c88728d8ab "$work/weed.tar.gz" | sha256sum -c
tar -xzf "$work/weed.tar.gz" -C "$work" weed
python3 -m venv "$work/venv"
"$work/venv/bin/python" -m pip install -r tests/c5/requirements-s3.txt
C5_WEED="$work/weed" PYTHONDONTWRITEBYTECODE=1 "$work/venv/bin/python" -m unittest discover -s tests/c5 -p test_s3_probe.py -v
~~~

Test starts real pinned gateway processes `weed master`, `volume`, `filer`, `s3` on random available loopback ports; no public listeners, live user storage, host AWS credential lookup, cloud API calls, or persistent credential values. Private temporary storage/config and random synthetic service/admin credentials. Admin creates fixture bucket, service scoped to fixture bucket read/write/list. Test restarts all components with the same private master/volume/filer disk data, config and identity but fresh loopback ports, then reads exact prior bytes. Stops its owned processes and deletes test directory on cleanup. Boto3 uses explicit local endpoint, path-style, eu-west-1, TLS deliberately not used ONLY in this loopback test, no retry and bounded 30s response timeout. SDK version 1.42.21, botocore 1.42.97, transitive versions pinned.

## Results

| Probe | Observed |
|---|---|
| POSIX local reference model, 9 tests | PASS all; binary 256k bounded reads/write, fsync data & parent, empty, restart/reopen and exact range, duplicate create race one winner, traversal and final/component symlink refusal, upper bound/digest/length mismatch and cancellation cleanup, corruption, interruption before publication. |
| Blood native compiler check, lint, build | PASS (0 lint findings). |
| Blood native subprocess tests, 2 | PASS: directory nofollow root and relative child, mkdir/dir sync, exclusive open mode0600, byte write + stable sync, hard-link publication, parent sync, staging unlink, repeated execution refuses intact file; symlink root rejected. |
| Real S3 gateway, 5 tests | PASS all in 49.402s: authenticated service private full-object 256KiB-class binary checksum metadata, HEAD exact size, range 206/length/Content-Range, GET exact bytes, unsigned GET and correct access key+wrong secret denied, idempotent DELETE and missing HEAD; conditional second put refused; concurrent create exactly one 200 + one conflict; empty object and intentionally invalid SHA-256 rejected; real disk restart/read. |

First standalone gateway run had 5s timeout during initial volume allocation for 256k write (and its teardown delete); increased bounded SDK read timeout to 30s and repeated complete suite, which passed. Initial MinIO archive download HTTP 410, registry anonymous manifest requests HTTP 401; no credentials used. SeaweedFS `weed mini` 4.59 failed startup in current sandbox because AF_UNIX socket creation not permitted (even local approved execution); separate TCP component path above worked entirely in normal sandbox. This does not imply a provider failure in other environments.

## Native library boundary and downstream ownership

Blood v0.0.26's real system APIs include:
- `std.os.DirFd.open_dir_nofollow(path)`; `open_dir_at_nofollow_bytes`, `mkdir_at_bytes`, `open_at_bytes`, `link_at_bytes`, `unlink_at_bytes`, `sync`, `close_quiet`;
- `std.os.write_all`, `std.os.sync`, `std.os.close_quiet`, `std.os.read`; `std.sys.Fs.read_some_max`, `read_at`, `stat_fd`, `sync_dir_os`; `std.sys.OpenHow.ReadNonBlockNoFollow` documented.
- These need `std.os.Libc` and package `ffi: Ffi {}`; tests use `provide { std.sys.Host, std.os.Libc }`, linear Fd/DirFd cleanup via `defer`. Root manifest changes belong to coordinator. Exact relative file no-follow flag availability depends platform; before implementing S1 use maintained PAL/FFI if necessary, not a path-string check.
- Native Blood SHA/TLS is unaudited by upstream; do not authorize credentials, crypto-random key generation or integrity through that stack. Native std.sigv4 production SDK is unverified. Recommend isolated maintained crypto/S3 library boundary coordinated with C3/C6/C7 (e.g. vetted AWS SDK + platform TLS/crypto). Python boto3 probe is a maintained SDK used only for evidence; it does not prescribe Python in production.
- S1 local driver must complete bounded stream reader/writer, hash/checksum validation, no-follow relative operations, atomic publish, cleanup and stable fsync on supported persistent storage; local Python is test-only. Native probe validates API calls and process exit behavior, not whole runtime or actual power-loss durability (temp test filesystem was tmpfs).
- S2 must validate configured provider at readiness and check actual checksum/size; this one SeaweedFS local endpoint's success does not prove AWS or other compatible endpoints, TLS, virtual-host addressing, multipart/Versioning/ETag, large-limit performance, permission policies at other providers, or behavior under power loss. Whole authenticated read/hash required if server checksum validation unavailable, never trust user metadata alone. Partial range cannot prove whole hash. Confirm provider supports conditional no-clobber, authenticated HEAD/GET, correct strict ranges, metadata, checksum and private access before exposing capability.
- S3 must coordinate C2 attachment limits and metadata, C3 workspace/channel authorization and same-principal checks, C4 durable pending intent and final CAS/state/GC queue. Do not publish uncertain uploads without trusted expected digest/bytes. O2 must hold GC barrier for snapshot and verify all object hashes prior to DB publication. C7 configuration aligned v1.0.1; max 25 MiB default / 64 MiB cap, staging and concurrency bounded, explicit provider selection.
- Q3 must execute actual implemented Board across all four DB/storage combinations, verify tenant denial, crash/restore and missing provider/no fallback. C5 does not claim integration.

## CI registration suggestion

Keep POSIX probe on Linux with no new dependency. Build/test actual pinned Blood probe in native job, supplying explicit executable as above. Separate real S3 fixture job pinned artifact hash and Python dependencies; don't make green if infrastructure unavailable (report explicitly blocked). No production secrets needed. Do not run these probes against real AWS or a user's bucket.
