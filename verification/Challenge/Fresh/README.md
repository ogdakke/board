# Independent fresh challenge handoff (F16)

## Explicit C2 v3 binding — model evidence only

Historical v2's pinned C2 source was recovered from
`c921c1a8c52856c1038bac9c14d47c55cd5478ea:src/contracts/domain/v1.md`
and hashed to
`fd27cd38d604e4a3d22774c2a5e38cda45868d58b404db93765f206245fe3232`.
The prior v3 C2 source at
`5a3ca453d8e126e7bd06143208a2a35225cbe77f` hashed to
`3e388898132c93a4783dbb8a988f11ab0390567c54b8ff38cb17cfc0810a006a`;
its diff from v2 was one C3 authority note (**actor.list is governed by C3**).
The current C2 at the batch-4 review candidate hashes to
`aa60471099508861d4b553c8a3b2e679ee09675824a754c1fc36e923f7466c20`.
Its two reviewed changes are message idempotency and channel creation:
(a) post/reply/task-root retry is recognized by the same author and place
(channel plus root/replyTo), not by request digest, so changed payload at that
place replays the landed message while another author or another place gets
409 duplicate_id; task batch keeps its digest; and (b) a first post and
POST /channels share the read+post channel.create rule while renaming stays
manage-only.
No timing, work, proof, expiry, event, commit, authorization-of-work
or observation rule changed. Actor enumeration and channel authorization are
not covered by the lease model; C3/F3 and live authorization evidence are
separate. The message model and its replay controls model the changed C2 (a)
rule explicitly (`Spec/Messages.lean`, `Spec/BrowserMessages.lean`,
`Spec/BrowserUncertain.lean`, `Replay/message_roundtrip.py` and the F14
synthetic controls); historical recorded traces under `verification/evidence/f14`
retain their old C2 hashes and are not rewritten. The root implementation
coordinator reviewed binding the unchanged lease relation to current C2 as an
explicit **v3** model version, with all exact hashes preserved.

`Spec/CurrentLeaseReplay.lean` introduces separate accepts predicates,
metadata proofs and v2-separation theorems for both known commit and
generalized eligible-expiry dispositions. These reuse only the prior
legal transition relation, do not recognize new operations, and do not
infer authority. `CurrentLeaseReplayMain.lean` and
`CurrentDispositionReplayMain.lean` are distinct strict decoders;
no changes to v1/v2 binaries or old fixtures. The generalized disposition
model remains limited to eligible expiry, not arbitrary failure,
concurrent ordering or uncertain decision intervals.

Run on the pinned Lean toolchain from verification/:
```sh
lake --wfail build current-lease-replay current-disposition-replay sealed-lease-replay disposition-replay
PYTHONDONTWRITEBYTECODE=1 python3 tests/f16-fresh/check.py
lake env lean -DwarningAsError=true tests/f16-fresh/Audit.lean
```
Actual initial result: 132/132 positive/negative/cross-version/retag/
reject-everything/parse-error controls passed. Six kernel reports: only
propext (known witness legality), and propext, Quot.sound (other five).
The historical v2 checker binaries remained byte-identical to prior
strict-decoder pins. No fresh native capture reclassification.

## Independent negative witnesses

The three model challenges are authored from the contractual rules,
not derived from oracle answers. Each has a legal positive neighbor
which must be accepted and an exact semantic-negative witness which
must be rejected (not unsupported schema, timeout, parse error,
reject-everything, or another cause).

- Expired proof at equality: current proof accepted at deadline-1 is
  the legal neighbor; falsely accept completion at exact deadline,
  with consistent after-state clock. No wrong actor/token.
- Stale generation: same actor AND same token reclaim at expiry;
  substitute only old epoch while falsely accepting live completion.
- Atomic event missing: omit only successful completion's event.

```sh
python3 Challenge/Fresh/invalid_witness.py --case invalid-expired-witness --emit /tmp/control.json
python3 Challenge/Fresh/invalid_witness.py --case invalid-expired-witness --input /tmp/control.json --artifact .lake/build/bin/current-lease-replay
```

The handler checks canonical exact control bytes, current landed C2
hash, successful positive neighbor and actual semantic rejection.
The independently authored input is generated afresh in the same-run
challenge job, not claimed to be a native fixture. For F0 registration,
bind these three exact case IDs to this handler and the build artifact
`current-lease-replay`; require that precise oracle in the joined gate,
not any manifest-selected lean-oracle. Add both v3 oracles to required
build products and audit six exact new names. Keep the two previous
binary pins and checks. No registration through this isolated handoff;
F0 owns policy/build/inventory shared files.
