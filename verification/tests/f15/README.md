# F15 initial finite model exploration

**Synthetic model evidence only.** F0 starter while F15 queue awaits an
independent owner. Exact rule nonShortening, C2 amendment in contracts.json
(pending matching producer publication when the model was written).
Initial state two callers, one task ready, workspace 1; symbolic token
classes 11/12/22 and epoch proof values 1/2. All words through length 4 in
the hard-coded 13 timed-operation alphabet emitted in the report were
examined by the actual Lean executable. No random sampling or seed.

Computed 13 + 13² + 13³ + 13⁴ = 30,940 model transitions across 28,561
length-four leaves, 10,252 accepted and 20,688 denied outcomes. No local
property failure in this finite domain. The checks are deliberately
limited: valid claim-state correspondence; non-decreasing epoch/clock;
denial no durable state/event effect in the abstract model; fresh claim
generation and expiry-event ordering; recovery without generation change;
renew exact actor/proof/time and non-shortening rule; work fence/live
time; expire equality and event; cleared claims on delete/cancel.
They do not prove all possible schedules, domain authorization
noninterference, dependencies, transaction ambiguity, delivery, real
engine clocks or multi-workspace behavior.

Reproduce from verification root after merged Spec.Leases:

    lake build lease-explore
    .lake/build/bin/lease-explore > /private/new-exploration.json

The stored report is a synthetic finite run, not a measured native
repository test. F16 independent challenge/mutants and F11 causal search
are separate, as is the F12 actual adapter test.
