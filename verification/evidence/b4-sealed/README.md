# Amended expiry: B4 native producer test evidence

This is an exact copied native test log and provenance from the B4
implementation owner, not a Lean witness. The owner reported native SQLite
readback verifying task status, generation, proof removal, floor, event count,
exact response mapping, initial/immediate-before-CAS clock crossing, rollback
on event insertion abort and actual deferred FK failure at COMMIT mapped to
COMMIT_UNKNOWN. Test-only clock injection supplies backward samples; wrong
actor/token and malformed requests have no effect. The historical rollback
counterexample remains valid for the previous contract.

The source hashes were supplied by B4 and checked against the exact local
product tree. Captured raw authoritative observations and exact durable event
and state rows are not supplied by this log. F12 must capture those independently
before claiming actual v2 model replay. Neither a synthetic Lean witness nor
a native test summary is a substitute. See the [manifest](manifest.json).

**Later independent F12 capture:** [B4SQLite](../../Capture/B4SQLite/README.md)
and [f12-sealed evidence](../f12-sealed/) now supply the separately recorded
actual raw traces and exact limited v2 witness replay. This original producer
log is preserved and remains distinct from those later captures.
