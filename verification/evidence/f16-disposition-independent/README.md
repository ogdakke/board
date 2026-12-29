# Independent F16 challenge: exact expiry-disposition executable

This challenge was authored separately from F0's disposition fixtures, from
the normative v2 semantics and the JSON schema. The selected symbolic IDs,
clock and requests do not copy F0's fixtures.

The baseline executable was the exact pinned artifact
SHA-256 d05521c7cc7db74ae3886caa7ed39c57517892f7972ec2bdd4fe96225106c2d5.
The frozen result is baseline.json. Run:

    python3 tests/f16-disposition-independent/challenge.py /path/to/disposition-replay

The baseline is an intentional negative control: 48/55 cases meet the
independently authored expectations. All seven duplicate-key controls
incorrectly return accepted. The JSON parser loses duplicate keys during
decoding, so re-encoding the parsed object cannot detect them. This is a
wire-schema ambiguity, not a counterexample to the typed Lean relation.
The challenge requires non-acceptance for conflicting, identical, escaped,
and nested duplicate keys. Exact disposition semantics, malformed inputs,
missing final readback, and initial/metadata/operation bounds were otherwise
consistent with expectations. In particular:

* Unknown committed vs unknown rolled back can converge to identical
  public responses and final durable readback after an expiry retry when
  intermediate state/event observations are absent; both are legal
  hypotheses, not proof of actual disposition.
* Exact intermediate event suffix or state observation distinguishes these
  two otherwise observationally equivalent traces, and contradictory
  supplied empty vs absent events fail.
* Committed expiry fences backward-sampled work, whereas a rolled-back
  expiry may still permit it. This matches the explicitly scoped v2
  guarantee; do not reinterpret a failed transaction as committed.
* A choice representing speculative non-committed expiry is rejected
  for invalid syntax, ineligible operations, stale token/epoch, or wrong
  caller. Actual transport uncertainty for ordinary operations is not
  covered by this model.

No actual native DB execution, full concurrent replay, or physical commit
attribution is established by these synthetic exact-sequential fixtures.
