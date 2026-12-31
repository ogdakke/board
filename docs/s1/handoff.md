# S1 native local object driver — handoff

Implements the local, single-node half of C5 v1.0.0 against C7 v1.0.1 and Blood 0.0.26 (C1). This is a real object driver, not a reference mock. SQL attachment authorization, pending intent/GC barriers, HTTP streaming, backup orchestration, S3 and release wiring remain their assigned lanes. No credentials or live user data were used.

## Integration API

Namespace `plasma.storage.local` (see [store.blood](../../src/storage/local/store.blood)). Startup, before requesting ready:

1. R1 supplies canonical **absolute** `root_path` and validated C7 limits to `Config { root_path, max_bytes, staging_quota_bytes, max_concurrent, chunk_bytes, operation_timeout_seconds }`. Runtime creates secure parent directories if necessary; driver securely creates the final root with 0700 only, or verifies it is a directory owned by effective user, exact 0700. Every path component is opened relative to its verified parent, with no-follow. Parent owners must be root/effective user, not group/world writable except a root-owned sticky directory. Symlink aliases, dot components and cross-device managed subdirectories fail closed.
2. `open_store(move config) -> Store` obtains the sole stable nonblocking root lock `.board-blob.lock` (0600, regular, one link, no-follow) before staging cleanup. R2 coordinates lexical lock order with the SQLite lock. **Do not separately try to acquire the same blob lock.** The lock inode is never removed.
3. `borrow_store(owner) -> StoreAccess` is a lifetime-bound worker-shareable view; the linear owner retains lock and directory descriptors. Provide `plasma.storage.local.Native` and `std.sys.Clock` (or `std.sys.Host`) at the entry point; real scoped Blood forks can use `StoreAccess`. The stage budget's mutex is shared. Join all workers before `close_store(move owner)`.
4. `check_ready(access, deadline_ns, cancelled)` performs a unique CSPRNG-created 1-byte private put, known SHA-256 validation, stat, ranged and full verified read, delete, and NOT_FOUND check. It fails on actual errors. Call once at startup, not per HTTP health request. Subsequent `admission_ok(access)` is false if staging cleanup could not be verified and future writes are denied until lock-owning restart recovery. R2 owns overall readiness.

All operations fail with typed `Error`; `error_code(error)` returns the stable C5 code without path/key/OS error detail.

```text
allocate_key() -> str
put_new(access, PutRequest { key, size?:u64, expected_sha256?:str, limit:u64 },
        absolute_monotonic_deadline_ns, source: u64 -> Result<Chunk,Error>,
        cancelled: () -> bool) -> ObjectInfo
stat(access,key,deadline,cancelled) -> ObjectInfo
open(access,key,expected:ObjectInfo,range?:ByteRange,deadline,cancelled) -> Reader
reader_info(reader) -> ObjectInfo
reader_range(reader) -> ByteRange
read(mut reader,max_bytes,cancelled) -> Chunk
close_reader(move reader)
delete(access,key,deadline,cancelled)
```

- `source` owns its upstream input state/lifecycle; it returns `.Ok(.Data(Bytes))` of 1..requested bytes or `.Ok(.Eof)`, or explicit error. Source effects stay caller-owned. Never pass request filenames/credentials into this interface. `PutRequest.limit` is positive and at most configured max; enforce per-upload and shared staging reservation before streaming; quota reserves worst case payload bytes (plus a bounded 48-byte frame per active upload).
- `absolute_monotonic_deadline_ns = 0` means configured per-operation timeout, otherwise earlier of configured and caller deadline. Poll supplied cancellation and deadline at entry, around reads/chunks, before publication and after finishing. No cancellation check is allowed to bypass post-link fsync. Deadline is UNAVAILABLE before commitment; post-publication timeout or ambiguous syscall/sync is UNKNOWN_COMMIT. Synchronous kernel I/O and an upstream source callback can block within their operation (cooperative, not a hard preemption guarantee). H2/R2 must propagate cancellation/timeout into network source calls, terminate client response on error, and explicitly close a partially consumed linear reader in all paths. The adapter closes owned reader descriptors/crypto context automatically on final successful read/EOF, cancellation or error; the caller still consumes the linear object with `close_reader`. Do not ignore a read error and send a successful HTTP completion.
- `ObjectInfo` has canonical key string, logical byte size, 64 lowercase-hex SHA-256 of raw bytes. `ByteRange` is exact nonempty half-open interval. Reads require SQL-trusted expected metadata; range reads prove bounds/metadata only. Full reads verify the complete digest and actual size before returning their last chunk (including empty content). `stat` validates framing/physical size but does not hash full bytes. No compression, ETag inference, public URLs, listing, cross-tenant dedupe, or optional fallback.
- `delete` is idempotent on missing key; it validates regularity, privacy and framing, surfaces corruption/permission failures and syncs parent. Already-open file descriptors still read the old object after authorized unlink. S3/O2 must enforce unreachable/lease/snapshot conditions before delete; S1 does not decide authorization. The private root is single-node, trusted runtime-UID-only, and intended for local persistent disk, not NFS or other network/shared filesystems.

## Physical format and durability

Under managed root, `objects/v1/<2>/<32>` contains one regular 0600 file, preceded by fixed 48-byte frame: 8 ASCII bytes `BOARDv1\n`, 8-byte big-endian unsigned payload size, 32 raw SHA-256 bytes, followed by exact payload. The committed name is not visible until validated length+hash and file fsync. Stage names are independent CSPRNG identifiers `.staging/s-<32hex>` opened exclusive/no-follow under private dirfd; publish with atomic `linkat(...,0)` (never replace), fsync destination directory, unlink stage and fsync staging directory. Shards and managed parent names are fsynced before use. File opens verify owner, exact mode, regular inode, expected same physical inode across lstat/open (no-follow/nonblocking, so FIFO cannot hang). A temporary second hard link after commit is recognized; files/dirs of unexpected type or malformed records fail closed. No process's staged bytes become visible as a final key early.

Startup holds stable lock, removes only verified obsolete canonical stage names, never traverses arbitrary paths nor unlinks unknown/symlink entries; scan bounded to 1024 entries per startup. Crash after link but before stage unlink leaves valid committed file plus stage hard link; recovery drops stage only. Once a key link may have succeeded but result uncertain, caller reconciles exact key/hash; never blindly allocates a different upload. C5 S3 pending-intent and GC semantics remain domain-side.

## Build registration (coordinator-owned)

Add/merge **not overwrite** root manifest FFI declarations. S1 has no additional Blood package imports. Minimal exact options, as compiled by [test package](../../tests/s1/package.blood):

```blood
ffi: Ffi {
    symbols: [
        "board_s1_root", "board_s1_lock", "board_s1_dir", "board_s1_stage",
        "board_s1_open", "board_s1_size", "board_s1_read", "board_s1_write",
        "board_s1_sync", "board_s1_publish", "board_s1_remove", "board_s1_cleanup",
        "board_s1_close", "board_s1_random", "board_s1_sha_start", "board_s1_sha_update",
        "board_s1_sha_finish", "board_s1_sha_free"
    ]
    common: Link { c_sources: ["src/storage/local/posix.c"] }
    linux: Link { libs: ["crypto"] }
}
```

Linux build needs OpenSSL libcrypto headers and linker development files (Debian/Ubuntu `libssl-dev`), runtime compatible maintained `libcrypto.so.3`. OpenSSL EVP SHA-256 and RAND_bytes perform hashing and randomness; no handwritten SHA or native Blood crypto. On macOS C shim selects system CommonCrypto SHA-256 and libc arc4random_buf (macOS code path **not verified yet**). Linux x86_64 Blood native FFI, Clang19, OpenSSL 3.5.10 verified. C shim [posix.c](../../src/storage/local/posix.c) is narrow POSIX and platform crypto only; application state, key/metadata validation, bounded streaming, shared budget and commit protocol are Blood. No OS-specific silent fallback; unsupported filesystem primitives return UNSUPPORTED or readiness failure.

## Reproduce / evidence

From repository root, using C1 pinned compiler and Clang, Linux OpenSSL dev package:

```sh
sh tests/s1/run.sh
```

Standalone test script copies exact production source into a temporary test package, has no root manifest/lock edits, checks and lints actual code, builds dev and optimized native executables and runs independent Python blackbox against each. On Linux x86_64: check passed, zero lint findings, both builds passed, **14/14 test groups each**. Latest 14 groups include:

- actual private probe/readiness cleanup, CSPRNG canonical keys;
- known SHA-256 multichunk write/stat/full and exact ranges across independent native process reopen, duplicate refused, idempotent delete;
- empty, wrong expected metadata, zero/overflow/unsatisfiable ranges;
- declared size/hash mismatch, cap+1, invalid chunk, source error, cancellation/deadline and retry with same uncommitted key;
- actual 64MiB full bounded-chunk put/read (independent streaming hash), exact cap+1 refusal without final key;
- two real scoped native fork tasks meet a source barrier and race same key, exactly one winner, one ALREADY_EXISTS;
- staging quota and max-concurrent reservations refuse nested upload, release on completion;
- noncanonical/Unicode/encoded/traversal/NUL keys, symlink root/ancestor/shard/final/staging/lock, FIFO, unsafe parent/root and file permissions fail closed;
- tampered payload detected by full read, prefix/range bounded without claiming whole hash, malformed frame and extra byte denied; already-open reader remains readable after delete;
- real child process killed after staging partial payload, second instance blocked by lock, reopened instance removes stage, same stable lock inode, no final object until retry;
- recovery removes redundant stage link but preserves committed bytes; unknown or symlink staged names refused without touching targets.

Unverified: power loss on physical filesystem (native process crash/reopen proven, exact fsync calls exercised), actual ENOSPC/syscall-failure injection/UNKNOWN_COMMIT recovery under hardware fault, macOS/other architecture builds, multi-process shared filesystem use (unsupported), integrated H2 network disconnect/cancellation and S3 SQL authorization/GC/O2 backup tests. No production service deployed. The coordinator must integrate actual root manifest and CI before marking S1 available. Do not equate this local driver proof with end-to-end Board readiness.
