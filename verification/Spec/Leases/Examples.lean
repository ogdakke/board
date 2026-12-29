import Spec.Leases

/-! Reachable positive/negative controls, not recordings from a real service.
All example theorems use Lean's kernel reduction (`decide`), not native_decide. -/
namespace Plasma.Leases.Examples

def a : Caller := ⟨1, 11, 1⟩
def b : Caller := ⟨2, 22, 1⟩
def c : Caller := ⟨3, 33, 1⟩ -- no authority
def init := initial 1 101 [a,b] [a] [a]
def first := step .nonShortening 100000 init (.claim a 501 30000)
def proofA : Proof := ⟨1,501⟩

-- Ready operation enabled and material state/event observed.
theorem initial_claim_reachable :
    first.observation = .accepted (.acquired ⟨11,1,501,130000⟩) ∧
    first.after.status = .claimed ∧ first.events = [.taskClaimed] := by decide

theorem competitor_before_deadline_denied :
    step .nonShortening 129999 first.after (.claim b 502 30000) =
      ⟨first.after,.denied .taskClaimed,[]⟩ := by decide

-- Same actor and same caller token recovers the earlier claim, not a new token.
theorem same_token_recovery_reachable :
    let r := step .nonShortening 129999 first.after (.claim a 501 30000)
    r.observation = .accepted (.recovered ⟨11,1,501,130000⟩) ∧
      r.after.claim = first.after.claim ∧ r.after.epoch = 1 ∧ r.events = [] := by decide

theorem equality_boundary_renew_denied :
    step .nonShortening 130000 first.after (.work a proofA (.renew 30000)) =
      ⟨first.after,.denied .claimLost,[]⟩ := by decide

theorem equality_boundary_complete_denied :
    step .nonShortening 130000 first.after (.work a proofA .complete) =
      ⟨first.after,.denied .claimLost,[]⟩ := by decide

def reclaimedB := step .nonShortening 130000 first.after (.claim b 502 30000)

theorem exact_reclaim_reachable :
    reclaimedB.observation = .accepted (.acquired ⟨22,2,502,160000⟩) ∧
      reclaimedB.events = [.taskExpired,.taskClaimed] ∧ reclaimedB.after.epoch = 2 := by decide

theorem stale_actor_denied_after_reclaim :
    step .nonShortening 130001 reclaimedB.after (.work a proofA .complete) =
      ⟨reclaimedB.after,.denied .claimLost,[]⟩ := by decide

-- Adversarial same actor AND deliberately reused symbolic token: generation
-- is what rules out old proof. The model does not assume global token uniqueness.
def reclaimedSameActor := step .nonShortening 130000 first.after (.claim a 501 30000)

theorem same_actor_token_reclaim_fenced :
    reclaimedSameActor.observation = .accepted (.acquired ⟨11,2,501,160000⟩) ∧
      step .nonShortening 130001 reclaimedSameActor.after (.work a proofA .complete) =
        ⟨reclaimedSameActor.after,.denied .claimLost,[]⟩ := by decide

theorem stale_expiration_after_reclaim_denied :
    step .nonShortening 160000 reclaimedB.after (.expire 1) =
      ⟨reclaimedB.after,.denied .claimLost,[]⟩ := by decide

theorem new_proof_can_complete :
    let r := step .nonShortening 130001 reclaimedB.after (.work b ⟨2,502⟩ .complete)
    r.observation = .accepted .completed ∧ r.after.claim = none ∧
      r.after.status = .completed ∧ r.events = [.taskCompleted] := by decide

def revokedA := step .nonShortening 120000 first.after (.revoke a)
theorem revoked_exact_proof_denied :
    step .nonShortening 120001 revokedA.after (.work a proofA .complete) =
      ⟨revokedA.after,.denied .forbidden,[]⟩ := by decide

def deleted := step .nonShortening 120000 first.after (.deleteRoot a)
theorem deleted_root_denies_acquisition :
    step .nonShortening 130000 deleted.after (.claim b 502 30000) =
      ⟨deleted.after,.denied .rootNotFound,[]⟩ := by decide

theorem unauthorized_ready_denied :
    step .nonShortening 100000 init (.claim c 503 30000) =
      ⟨init,.denied .forbidden,[]⟩ := by decide

def longFirst := step .nonShortening 100000 init (.claim a 701 3600000)
def longProof : Proof := ⟨1,701⟩
theorem old_baseline_shortens_amendment_never_shortens :
    let old := step .reset 101000 longFirst.after (.work a longProof (.renew 30000))
    let amended := step .nonShortening 101000 longFirst.after (.work a longProof (.renew 30000))
    old.observation = .accepted (.renewed 131000) ∧ old.events = [.taskRenewed] ∧
      amended.observation = .accepted (.renewed 3700000) ∧ amended.events = [] := by decide

theorem extending_renewal_emits_one_event :
    let r := step .nonShortening 120000 first.after (.work a proofA (.renew 30000))
    r.observation = .accepted (.renewed 150000) ∧ r.after.epoch = 1 ∧
      r.events = [.taskRenewed] := by decide

theorem invalid_duration_no_effect :
    step .nonShortening 100000 init (.claim a 501 29999) =
      ⟨init,.denied .invalidLease,[]⟩ := by decide

theorem assigned_actor_exactly_required :
    let s := { init with assigned := some a.actor }
    step .nonShortening 100000 s (.claim b 502 30000) =
      ⟨s,.denied .taskAssigned,[]⟩ := by decide

theorem expire_clears_and_second_expiry_does_not_emit :
    let r := step .nonShortening 130000 first.after (.expire 1)
    r.after.claim = none ∧ r.events = [.taskExpired] ∧
      (step .nonShortening 130000 r.after (.expire 1)).events = [] := by decide

theorem release_clears_and_new_claim_has_new_generation :
    let r := step .nonShortening 120000 first.after (.work a proofA .release)
    let r2 := step .nonShortening 120001 r.after (.claim a 501 30000)
    r.after.claim = none ∧ r.events = [.taskReleased] ∧
      r2.observation = .accepted (.acquired ⟨11,2,501,150001⟩) := by decide

end Plasma.Leases.Examples
