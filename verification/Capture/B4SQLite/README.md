# F12 follow-up: sealed expiry in the actual native B4 SQLite service

Source: local tested composite product commit `ac639dc41926e93a6ca7295c808ec12e7a449365` (tree `1d30d2dddde418c3b902a5aec3b29d9a86c27c4c`), combining B4, H1 and sealed-expiry patch. The narrow public patch is `c921c1a8c52856c1038bac9c14d47c55cd5478ea` (`swarm2/b4-expiry-seal-patch`); the composite source is not falsely identified as a remote release. The product C2 hash is `fd27cd38d604e4a3d22774c2a5e38cda45868d58b404db93765f206245fe3232`. Build from the exact clean source. The build fixture copies production modules, invokes the product's exact test-only dual clock sampler injection, and uses the existing B4 native fixture and A2 synthetic signed OIDC provider. Real native account verification, membership policy, lease CAS, DB lock/transaction and event append remain unchanged. No production source changed here.

Two captures:
- `sealed-expiry`: actual claim, wrong token and wrong actor denied without changing prior state, statement fault rolls back, deferred COMMIT fault returns `COMMIT_UNKNOWN` and independently observed rollback, then actual authorized exact-expiry work returns `CLAIM_LOST` only after a committed seal. Backward-sample retry stays denied with no second expiry; authorized read in a fresh process confirms ready.
- `cas-crossing`: actual claim, scope sample before deadline and immediate-CAS sample exactly at deadline, native renew denied after committing seal, retry at backward sample remains denied; authorized read confirms ready. The narrow model effective sample uses actual second controlled sample under D1 lock, independently checked against the committed workspace wall floor.

Both capture actual invocation and response as independent records; no invented total order across concurrent workers (these particular sequences are all sequential independent OS processes). Each readback is a query-only independent SQLite transaction, not a caller/event-stream observation. Claim proof token equality is verified with native digest semantics, then mapped to a run-local symbolic number; raw tokens, credential IDs, digests and raw provider messages are absent. Event catalogue names, actor IDs and task IDs are normalized to symbolic IDs and preserved in raw adapter response and privileged event record separately. Membership observations supply the two-model-principal authority abstraction; this does not prove complete C3 revalidation, delegation, hidden channel or session security.

The v2 known-commit F10 witnesses project only the independently observed claim, sealed expiry and backward retry. Other rejected/uncertain raw calls in the first trace remain in evidence, never manufactured into ordinary known successful/rejected model transitions; their state equality is independently asserted. In particular `COMMIT_UNKNOWN` is never assumed to imply rollback merely from the caller response. Model replay is deliberately narrower than F5 atomicity and F11 concurrent history certification. The legacy oracle receives the exact v2 witness unchanged and rejects; a counterfactual version/pin-only retag additionally tests legacy semantic mismatch without changing observations. Neither re-tagged history is claimed as valid historical data.

Reproduce with Blood 0.0.26, Python environment containing pinned joserfc/cryptography/requests as used by the product fixture, and pinned Lean 4.19.0 witness checkers. Run from a controlled disposable workspace, never on a real DB:
```sh
flock /path/to/shared-native-build.lock sh verification/Capture/B4SQLite/build.sh "$EXACT_PRODUCT_REPO" "$OUT"
"$PYTHON" verification/Capture/B4SQLite/capture.py \
  --repo "$EXACT_PRODUCT_REPO" --binary "$OUT/b4" \
  --helper "$OUT/build/fixture/helper_fixture.py" --python "$PYTHON" \
  --out verification/evidence/f12-sealed \
  --model-repo "$EXACT_VERIFICATION_REPO/verification" \
  --oracle "$EXACT_VERIFICATION_REPO/verification/.lake/build/bin/sealed-lease-replay" \
  --legacy "$EXACT_VERIFICATION_REPO/verification/.lake/build/bin/lease-replay"
```

All generated fixture credentials are disposable and must stay in the temporary DB. Manifest and raw records identify exact source, contract, binary and model hashes. Product/source build not identical to live deployed HTTP/MCP service, and PG/F13 is not covered here.
