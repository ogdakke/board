import Spec.Leases.SealedExpiry

/-! Reachable F1 examples, separate from F16's held-out corpus. All proofs
are kernel-reduced rather than unchecked native computation. -/
namespace Plasma.Leases.SealedExpiry.Examples

def a : Caller := ⟨1,11,1⟩
def b : Caller := ⟨2,22,1⟩
def wrongPrincipal : Caller := ⟨99,11,1⟩
def initialState := Leases.initial 7 77 [a,b] [a] [a]
def initialClaim := knownStep .nonShortening 100000 initialState (.claim a 501 30000)
def proofA : Proof := ⟨1,501⟩
def requestA : Request := ⟨.work a proofA .complete,true⟩

/-- Preserve the actual counterexample to the historical abstract model:
a rolled-back expiry denial left the floor behind the observed deadline. A
backward sample accepted the old completion. This is model evidence, not
evidence that a release binary manifested the history. -/
theorem legacy_denial_then_backward_revival :
    let r := Leases.step .nonShortening 130000 initialClaim.after requestA.operation
    r.observation = .denied .claimLost ∧ r.after = initialClaim.after ∧ r.events = [] ∧
    (Leases.step .nonShortening 129999 r.after requestA.operation).observation = .accepted .completed := by decide

def knownSeal := knownStep .nonShortening 130000 initialClaim.after requestA.operation

theorem amended_exact_deadline_seals :
    knownSeal.observation = .denied .claimLost ∧ knownSeal.after.status = .ready ∧
      knownSeal.after.claim = none ∧ knownSeal.after.epoch = 1 ∧
      knownSeal.after.lastWall = 130000 ∧ knownSeal.events = [.taskExpired] := by decide

theorem amended_backward_sample_does_not_revive :
    knownStep .nonShortening 129999 knownSeal.after requestA.operation =
      ⟨knownSeal.after,.denied .claimLost,[]⟩ := by decide

theorem amended_duplicate_due_expiry_denied :
    knownStep .nonShortening 130001 knownSeal.after (.expire 1) =
      ⟨knownSeal.after,.denied .claimLost,[]⟩ := by decide

theorem amended_reclaim_after_seal_same_actor_token :
    let r := knownStep .nonShortening 129999 knownSeal.after (.claim a 501 30000)
    r.observation = .accepted (.acquired ⟨11,2,501,160000⟩) ∧ r.events = [.taskClaimed] ∧
      knownStep .nonShortening 129999 r.after requestA.operation =
        ⟨r.after,.denied .claimLost,[]⟩ := by decide

theorem amended_reclaim_first_no_duplicate_expiry :
    let r := knownStep .nonShortening 130000 initialClaim.after (.claim b 502 30000)
    r.observation = .accepted (.acquired ⟨22,2,502,160000⟩) ∧
      r.events = [.taskExpired,.taskClaimed] ∧
      knownStep .nonShortening 129999 r.after requestA.operation =
        ⟨r.after,.denied .claimLost,[]⟩ ∧
      (knownStep .nonShortening 170000 r.after (.expire 1)).events = [] := by decide

theorem predeadline_work_still_enabled :
    let r := knownStep .nonShortening 129999 initialClaim.after requestA.operation
    r.observation = .accepted .completed ∧ r.events = [.taskCompleted] := by decide

theorem wrong_actor_cannot_seal_current_claim :
    knownStep .nonShortening 130000 initialClaim.after (.work b proofA .complete) =
      ⟨initialClaim.after,.denied .claimLost,[]⟩ := by decide

theorem wrong_token_cannot_seal_current_claim :
    knownStep .nonShortening 130000 initialClaim.after (.work a ⟨1,502⟩ .complete) =
      ⟨initialClaim.after,.denied .claimLost,[]⟩ := by decide

theorem stale_epoch_cannot_seal_current_claim :
    knownStep .nonShortening 130000 initialClaim.after (.work a ⟨0,501⟩ .complete) =
      ⟨initialClaim.after,.denied .claimLost,[]⟩ := by decide

theorem wrong_principal_cannot_seal_same_actor :
    knownStep .nonShortening 130000 initialClaim.after (.work wrongPrincipal proofA .complete) =
      ⟨initialClaim.after,.denied .forbidden,[]⟩ := by decide

theorem revoked_caller_cannot_seal :
    let r := knownStep .nonShortening 120000 initialClaim.after (.revoke a)
    knownStep .nonShortening 130000 r.after requestA.operation =
      ⟨r.after,.denied .forbidden,[]⟩ := by decide

theorem malformed_payload_cannot_seal :
    step .nonShortening 130000 initialClaim.after ⟨requestA.operation,false⟩ .committed =
      ⟨initialClaim.after,.invalidRequest,[]⟩ := by decide

theorem invalid_renewal_duration_cannot_seal :
    knownStep .nonShortening 130000 initialClaim.after (.work a proofA (.renew 29999)) =
      ⟨initialClaim.after,.denied .invalidLease,[]⟩ := by decide

theorem exact_deadline_renewal_seals_not_renews :
    let r := knownStep .nonShortening 130000 initialClaim.after (.work a proofA (.renew 30000))
    r.observation = .denied .claimLost ∧ r.events = [.taskExpired] ∧ r.after.claim = none := by decide

theorem rollback_unavailable_not_definitive :
    step .nonShortening 130000 initialClaim.after requestA .rolledBack =
      ⟨initialClaim.after,.unavailable,[]⟩ := by decide

def unknownCommitted := step .nonShortening 130000 initialClaim.after requestA .unknownCommitted
def unknownRolledBack := step .nonShortening 130000 initialClaim.after requestA .unknownRolledBack

theorem unknown_observations_equal_hidden_durable_effects_differ :
    unknownCommitted.observation = .commitUnknown ∧ unknownRolledBack.observation = .commitUnknown ∧
    unknownCommitted.after.claim = none ∧ unknownCommitted.events = [.taskExpired] ∧
    unknownRolledBack.after = initialClaim.after ∧ unknownRolledBack.events = [] := by decide

theorem unknown_committed_backward_sample_fenced :
    knownStep .nonShortening 129999 unknownCommitted.after requestA.operation =
      ⟨unknownCommitted.after,.denied .claimLost,[]⟩ := by decide

/-- A rollback does not establish a definitive expiry fact. This example
explains why it is incorrect to claim no revival from an unknown response. -/
theorem unknown_rolled_back_backward_sample_can_work :
    let r := knownStep .nonShortening 129999 unknownRolledBack.after requestA.operation
    r.observation = .accepted .completed ∧ r.events = [.taskCompleted] := by decide

end Plasma.Leases.SealedExpiry.Examples
