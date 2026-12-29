# F11 bounded single-task history checking

Run from verification/ with the pinned Lean 4.19.0 toolchain after F0/F1/F10 are installed:

```sh
lake build Spec.LeaseReplay Spec.Trace
mkdir -p .lake/build/lib/lean/History
lake env lean -DwarningAsError=true -o .lake/build/lib/lean/History/Check.olean History/Check.lean
lake env lean -DwarningAsError=true -o .lake/build/lib/lean/History/Search.olean History/Search.lean
lake env lean -DwarningAsError=true History/Audit.lean
python tests/f11/run.py evidence/f12/claim-race.jsonl
```

CLI: `lake env lean --run History/Main.lean`, one compact JSON input line:
`{"history": {...}, "choices": null}` searches; an array of index/disposition
choices checks that witness. Accepted output contains an exact F10 replay witness.
Support is at most six invocations, exact authoritative samples only; no
unsupported/incomplete input gets a negative result. Unknown commit is either a
performed deterministic step (outcome unobserved) or an absent entry, with no
fabricated response time. Unknowns with nonexact/absent decision samples are
inconclusive. Supplied barrier precedence applies even to absent entries; callers
must supply only known causal constraints. The model's logical clock is not
inferred from invocation/response ordering.

The kernel theorem `accepted_history_legal` derives a legal schedule from
accepted input: duplicate-free exact index coverage establishes exactly once, fresh entries and all
real-time/barrier predecessors precede each choice, each performed operation is
a legal F1 relation and matches the observed result class/exact observation, and
readback/event constraints hold. F10 independently replays the generated exact
steps. This theorem concerns normalized input, not a proof of raw capture
completeness or the Blood implementation.

Finite search enumerates every index and both dispositions at every depth,
pruning prefixes with illegal choices/order or contradicted observations. With
six entries the tree of *unpruned* prefixes is at most
sum_{k=0}^6 (6!/(6-k)!)*2^k = 75973 nodes (repeat attempts are rejected);
negative verdict is exhaustive within this model and its exact samples, not a
global product proof. The search completeness argument is algorithmic, not a
kernel-checked completeness theorem. A caller timeout/error is inconclusive,
never exhaustive rejection. A supplied invalid witness is not a negative history
verdict. Cyclic explicit precedence prevents a schedule; supplied edges are
assumed valid facts if used as evidence.

The F12 real D1 claim-race fixture derives outcomes from CAS WON/LOST, an exact
authoritative sample, actual overlapping process invocations, and privileged
final readback/event-kind delta. It is not a C3 authorization, HTTP/MCP, or
caller-visible event-stream proof. The fixture fixes synthetic symbolic eligible
callers for the narrow CAS projection; it does not invent exact denial codes.
Additional mutations in tests are explicitly synthetic variations of the
normalized capture, not actual product defects.
