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

## Patched executable

The frozen 55-case challenge was rerun unchanged on patched disposition
binary SHA-256 a3453d51b703457647cd7afd5d211e267e2be99212b1a5bb4499ad4dbd291b29:
**55/55 passed**, all seven ambiguous inputs return invalid_json and valid
escaped key/value or independent repeated keys are still accepted.

Additional parser_edges.py cases: **12/12 passed**, including a valid
128-digit natural, rejected 129-digit natural, exponent/fraction/leading
zero/negative-zero, decoded duplicate escaped key, and 127/129 nesting
boundary. All synthetic numeric and nesting cases were isolated from the
baseline corpus.

The independent shared_parser.py entry-point check also accepted each
existing unchanged actual witness and rejected its conflicting raw duplicate
version, escaped duplicate version, and nested workspace mutation for all
three executables. Exact binary and witness digests are recorded in
shared-parser.json. Total **79/79** patched case outcomes (55 + 12 + 12).
This is parser boundary and model-witness evidence, not proof of the parser
source or of transaction execution.

    python3 tests/f16-disposition-independent/parser_edges.py /path/to/disposition-replay
    python3 tests/f16-disposition-independent/shared_parser.py /path/to/verification
