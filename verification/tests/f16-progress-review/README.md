# Independent F16 challenge of F7 and fresh evidence gate

Reviewed F0 exact d8b129c858d4fe53c1f23257aa6d9717f3825e44. Independent symbolic controls in Heldout.lean exercise nonzero retention cursor, two visible events separated by hidden/unknown-kind rows, checkpoint before emit, wrong/unprocessed acknowledgment, retention overtaking an already transported but not persisted prefix, explicit legal forever-stutter without Fair, and capacity>1 F6 scanning outside F7's intentionally stricter selected Productive scheduling class. A separate bounded-fair schedule with three idle ticks invokes the general eventual delivery and discrete bound theorems. Kernel audit: propext and Quot.sound only. This is model evidence, not runtime scheduler/transport fairness, not same-S capture.

```sh
cd verification
lake build Spec.Progress
lake env lean tests/f16-progress-review/Heldout.lean
```

The synthetic frozen adversarial runner targets exact original gate behavior; its output identifies the reviewed baseline commit even on repair. Run from repository root:

```sh
PYTHONDONTWRITEBYTECODE=1 python verification/tests/f16-progress-review/gate_heldout.py .
PYTHONDONTWRITEBYTECODE=1 python verification/tests/fresh/test_gate.py
```

Original gate accepted eight malformed inputs structurally (response operation/caller substitution, nonobject caller, two causal cycles, duplicate readback ID, empty readback, incomplete OCI image). The original shipped policy had no registered live capture or challenge handlers, so these did **not** establish a complete false-green release verdict. Repaired gate rejects all eight; all 11 frozen held-out expectations, and 54 existing/extended synthetic join tests pass. OCI regression additionally rejects digest-valid incomplete image manifests, missing blobs, wrong layer size/digest and duplicate archive members. An in-flight operation-scoped barrier is an annotation, not evidence that the operation completed. No product or Lean proof-author code was modified. Current release gate remains blocked pending actual same-S producers, normalizers and proof/QA evidence.
