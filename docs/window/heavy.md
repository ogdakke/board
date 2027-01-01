# Shared heavy-job wrapper

`/home/dw/plasma-build/heavy` (versioned as `toolchain/heavy`) admits heavy
native builds and tests onto three host slots shared with direct `flock(1)`
callers. It only gates jobs at start and never stops a running job.

## Usage

```sh
/home/dw/plasma-build/heavy --lane NAME [--mem 4g] [--priority 100] -- COMMAND [ARGS...]
/home/dw/plasma-build/heavy status [--json]
```

- `--lane NAME` is required and appears in the status and log.
- `--mem` defaults to `4g`; accepts `4096m`, `4g`, or a bare MiB number.
- `--priority N` (default 0; `--release-candidate` is 100) selects the queue
  order. Higher priority waits ahead of lower priority; equal priority is FIFO.
- `--` separates the wrapper options from the unchanged command line.
- `status` shows the three slots, running jobs with current/peak memory and
  runtime, probe readings, and the queue in admission order.

## Shared slots and admission

The three slots are the `flock` files
`/home/dw/plasma-build/locks/swarm-heavy{,-2,-3}.lock`, so wrapper jobs and old
`flock -x` callers cannot exceed three together. Direct callers without a
wrapper record are shown as external holders and reserve 4 GiB each. The
wrapper tries any free slot. It is fair among its waiters through queue
tickets, and stale tickets or running records from killed wrappers are removed
on the next scan.

A job is admitted only when all of these hold:

- `MemAvailable - sum(running reservations) - this job's limit >= 8192 MiB`.
  Running reservations include each heavy job's `--mem` limit and 4 GiB per
  external lock holder.
- Memory PSI avg10 is below 20%, IO PSI avg10 below 25%, swap use below
  1024 MiB, and the hottest readable thermal/hwmon sensor below 90 C.
- When any of those readings is elevated (memory PSI >= 5%, IO PSI >= 10%,
  swap >= 256 MiB, or temperature >= 82 C), at most two jobs may be admitted.

If resources or a slot are unavailable the job waits in priority/FIFO order and
reports the reason on stderr when it changes.

`/home/dw/plasma-build/run.sh` now wraps its Docker command with `heavy` (same
three slots); lanes with private scripts must switch their slot loop to
`heavy` as well. Do not call `heavy` while already holding one of the lock
files.

## Duplicate and crash behavior

The identity is the Git source tree (or real cwd outside Git) plus the exact
command argv. A second invocation with the same identity is refused with exit
code 75 and prints the running job's id, pid, lane and phase. A killed wrapper
releases its slot and queue lock immediately; its direct child receives
SIGTERM through `PR_SET_PDEATHSIG` and a new job can take the slot. SIGTERM,
SIGINT and SIGHUP are forwarded to the child process group.

## Log

One JSON line per job is appended to `/home/dw/plasma-build/heavy.log`: `ts`,
`job`, `lane`, `commit`, `priority`, `command_hash` (SHA-256 of argv; the
command line itself is never logged), `source_tree`, `wait_s`, `run_s`,
`peak_mem_mib`, `mem_limit_mib`, `exit_code`, `concurrent_jobs_at_start`,
`concurrent_jobs_at_finish`, `slot`, and `peak_mem_scope`. Environment values
and credentials are never logged. `peak_mem_mib` samples the job's process
group RSS; Docker container memory is bounded by the container's own 4 GiB
limit and is not included in this process-tree figure.

## Tests

`python3 tests/window/test_heavy.py` runs cheap `sleep` jobs against an isolated
`HEAVY_ROOT` and verifies: five callers never exceed three; priority ordering
and FIFO; external `flock` sharing; low-memory refusal via `HEAVY_PROBE_FILE`;
duplicate refusal with pointer; killed holder slot release and child cleanup.
