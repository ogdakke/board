import Spec.LeaseReplay
import Spec.Leases.SealedExpiry

/-! Known-commit exact sequential witness for the explicitly amended C2 contract.
Unknown disposal outcomes and malformed rich payloads require a different
witness; historical v1 and its history search remain unchanged. -/
namespace Plasma.SealedLeaseReplay
open Plasma.Leases Plasma.LeaseReplay

def contractC2 : String := "fd27cd38d604e4a3d22774c2a5e38cda45868d58b404db93765f206245fe3232"

/-- A legal sequential explanation of every supplied exact observation. -/
inductive LegalTrace (rule : RenewRule) : State → List ObservedStep → State → Prop
  | nil (s : State) : LegalTrace rule s [] s
  | cons {s first rest finish}
      (legal : SealedExpiry.KnownRelation rule first.sample s first.operation first.observed)
      (tail : LegalTrace rule first.observed.after rest finish) :
      LegalTrace rule s (first :: rest) finish

def replay (rule : RenewRule) (s : State) : List ObservedStep → Option State
  | [] => some s
  | first :: rest =>
    let computed := SealedExpiry.knownStep rule first.sample s first.operation
    if computed = first.observed then replay rule computed.after rest else none

theorem replay_sound {rule : RenewRule} {s finish : State} {records : List ObservedStep}
    (h : replay rule s records = some finish) :
    LegalTrace rule s records finish := by
  induction records generalizing s with
  | nil =>
    simp [replay] at h
    subst finish
    exact .nil s
  | cons first rest ih =>
    simp only [replay] at h
    split at h
    next eq =>
      apply LegalTrace.cons
      · rw [← eq]
        exact SealedExpiry.knownStep_sound rule first.sample s first.operation
      · apply ih
        rw [← eq]
        exact h
    next =>
      contradiction

theorem replay_complete {rule : RenewRule} {s finish : State} {records : List ObservedStep}
    (h : LegalTrace rule s records finish) :
    replay rule s records = some finish := by
  induction h with
  | nil => rfl
  | @cons s first rest finish legal _ ih =>
    have eq := SealedExpiry.knownStep_complete legal
    simp [replay, ← eq, ih]

def accepts (w : Witness) : Bool :=
  w.version == 2 && w.rule == .nonShortening &&
  w.contractC2Sha256 == contractC2 && validInitial w.initial && w.steps.length ≤ 4096 &&
  decide (replay w.rule w.initial w.steps = some w.final)

theorem accepted_witness_legal (w : Witness) (h : accepts w = true) :
    valid w.initial ∧ LegalTrace w.rule w.initial w.steps w.final := by
  simp only [accepts, Bool.and_eq_true] at h
  exact ⟨valid_initial_sound w.initial h.1.1.2, replay_sound (of_decide_eq_true h.2)⟩

theorem accepted_contract_pinned (w : Witness) (h : accepts w = true) :
    w.version = 2 ∧ w.rule = .nonShortening ∧ w.contractC2Sha256 = contractC2 := by
  simp only [accepts, Bool.and_eq_true, beq_iff_eq] at h
  refine ⟨h.1.1.1.1.1, ?_, h.1.1.1.2⟩
  have hb := h.1.1.1.1.2
  cases hr : w.rule with
  | reset =>
      rw [hr] at hb
      change false = true at hb
      contradiction
  | nonShortening => rfl

end Plasma.SealedLeaseReplay
