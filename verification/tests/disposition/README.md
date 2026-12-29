# F10 v2 exact generalized expiry-disposition witness

The existing version-1 historical witness and version-2 known-commit-only
witness executable are unchanged. This separate schema uses:
`version=2`, `kind="sealed-expiry-disposition"`, exact amended C2 pin
and nonShortening, a valid initial domain snapshot, a sequence of typed
requests at authoritative exact samples, hypothesized hidden transaction
choices, full actual public observation, optional privileged durable
readback/event suffix, and mandatory final durable readback.

Only syntactically valid, eligible expiry requests allow non-committed
dispositions in this model. Malformed/ordinary operations take the definite
branch; failure/unknown transport outcome for ordinary operations remains
F5 or unsupported for this witness. Wrong actor/epoch/token cannot seal
another lease, or be explained by a speculative expiry transaction choice.
A missing final readback yields explicit inconclusive. An omitted
intermediate effect means unobserved, not empty. A supplied actual empty
event list is different from absence of observation.

A successful check means the **provided candidate hidden choice** can explain
every observed response, supplied durable effect, and final readback in one
legal exact sequential model trace. It is not a claim that the actual physical
transaction took that branch merely because the caller saw an unknown response,
or that no other explanation exists. No inference of unobserved samples or
readbacks. Concurrent order, interval ambiguity and exhaustive unknown-outcome
search require a separately updated history checker.

Kernel statements in Spec/DispositionReplay.lean establish independent
Allowed and Relation semantics, exact observation/readback matching,
sequential replay soundness/coverage, legal initial/final trace, pinned
metadata. `tests/disposition/Fixtures.lean` provides 17 hand-authored
synthetic cases, not projected product captures; see separate F12 evidence.

Run:
```sh
lake build disposition-replay
lake env lean --run tests/disposition/Fixtures.lean > /tmp/expiry-witnesses.jsonl
python3 tests/disposition/check.py .lake/build/bin/disposition-replay /tmp/expiry-witnesses.jsonl
```

## Input-boundary correction

An independent F16 follow-up found that the standard Lean JSON object parser's
last-value-wins duplicate-key behavior could accept a malformed ambiguous
witness, because re-encoding after parsing cannot recover overwritten fields.
All three sequential witness CLIs now share `Spec/StrictJson.lean`, which
rejects duplicate **decoded** keys inside any object before constructing the
JSON value. Separate objects may repeat valid field names; whitespace, object
order and escaped keys are accepted where they decode to the same legal
schema. This parser accepts nonnegative integer literals of at most 128
digits, nesting depth at most 128, and no exponent or fractional numeric
forms (the witness schemas are Nat-only). Existing 4 MiB line, 4096-record
and model-step bounds remain. Malformed or out-of-grammar input returns
`invalid_json`. The unbounded abstract Nat theorems do not claim that every
syntactically valid arbitrary JSON or enormous encoded Nat is executable.
The parser is reviewed runtime boundary code, not itself kernel-verified.
Historical exact model/binary evidence is retained and valid stored witnesses
rerun against the strengthened boundary. The 27 cross-version controls in
`strict-json.py` include duplicate, conflicting duplicate, escaped duplicate,
nested duplicate, exponent/fraction and depth cases.
