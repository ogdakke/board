# C8 handoff — event contract v1

Contract: [src/contracts/events/v1.md](../../src/contracts/events/v1.md).

## Reproduce

From repository root:

    PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests/c8 -p 'test_*.py' -v

Python 3.12.16, SQLite 3.55.0 in the Linux development environment. The
10 tests ran to completion five consecutive times (50 test executions).
The fixtures create temporary on-disk databases, require WAL, use separate
connections and a real competing writer thread. No external credentials,
network or dependencies. The negative control intentionally demonstrates
that allocation outside serialized commit scope can lose a late commit.
It is not a proposed implementation.

Verified: competing writer cannot obtain the write transaction until first
writer resolves; uncommitted domain and event rows/head invisible; atomic
rollback and sequence recovery; replay/previous-cursor duplicates with stable
IDs; bounded empty/byte/event pages; consistent reader/pruner snapshots;
retention floor equality; position holes fail closed; opaque cursor binding,
principal revocation and changed permission epoch; expiration and forged
token rejection.

Not verified: PostgreSQL runtime unavailable in this probe environment
(no psql, postgres or docker on PATH); C4/D2/Q2 repeat the lock/snapshot tests
on two real PostgreSQL connections. No native Blood backend, real domain
producer, auth integration, protocol transport, catalog registration, live
worker, or deployment is implemented by this contract. The model's cursor
store and simplified message payload are test doubles kept under tests;
do not ship them. Q5 tests pinned C6 extension and client compatibility.

## Integration prerequisites and affected contracts

- C4: one locked workspace transaction (SQLite BEGIN IMMEDIATE; PostgreSQL
  durable head SELECT FOR UPDATE before policy/domain reads), atomic state
  + append + head, transactionally retained-through floor; consistent snapshot
  for replay. Use monotonic authorization epoch for relevant grant changes.
- C2: opaque workspace-scoped IDs; version/revision, root/parent and actual
  task state transitions determine producer event schemas. No lease secrets.
  Confirm catalog names/payloads before exposing them; unimplemented candidates
  remain unregistered.
- C3: authenticated effective principal, delegation scope and stable
  policyRef for retained events; current object/channel ACL and revocation;
  grant epoch changes invalidate cursors. No historical ACL as current grant.
- C6: exact pinned extension wire schemas, permission and cursor mapping;
  internal scan progress must not leak position/count. Local event keys do not
  pretend to be extension protocol fields.
- E1, E2, M6: use this v1 contract; publish actual registration details to
  coordinator. No independent sequence allocation, no dropped queues with
  advanced cursors, and no fabricated event support.
- O2: restore stream heads, retention floor and log atomically with state;
  invalidate namespace on point-in-time rewind.

No shared files edited; coordinator integrates branch after C1, C2, C4
contract alignment. No deployment or release.

