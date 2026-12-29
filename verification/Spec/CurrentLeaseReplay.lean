import Spec.SealedLeaseReplay
import Spec.DispositionReplay

/-!
Explicit v3 binding to the landed C2 contract. The original C2 bytes at
c921c1a8c52856c1038bac9c14d47c55cd5478ea and the landed bytes at
5a3ca453d8e126e7bd06143208a2a35225cbe77f differ by exactly the C3 authority
note "actor.list is governed by C3." (one insertion). No lease or event rule
changed. This model does not model actor.list or infer caller authorization;
F3/C3 and live observations remain separate.

v2 remains an independent historical contract checker: no version retag or
mixed contract hashes. v3 intentionally reuses the already proven legal
lease relation, and does not widen its operation or failure alphabet.
-/
namespace Plasma.CurrentLeaseReplay
open Plasma.Leases

def priorC2 : String := Plasma.SealedLeaseReplay.contractC2
def contractC2 : String := "3e388898132c93a4783dbb8a988f11ab0390567c54b8ff38cb17cfc0810a006a"

def accepts (w : Plasma.LeaseReplay.Witness) : Bool :=
  w.version == 3 && w.rule == .nonShortening &&
  w.contractC2Sha256 == contractC2 && Plasma.LeaseReplay.validInitial w.initial &&
  w.steps.length ≤ 4096 &&
  decide (Plasma.SealedLeaseReplay.replay w.rule w.initial w.steps = some w.final)

theorem accepted_witness_legal (w : Plasma.LeaseReplay.Witness) (h : accepts w = true) :
    valid w.initial ∧ Plasma.SealedLeaseReplay.LegalTrace w.rule w.initial w.steps w.final := by
  simp only [accepts, Bool.and_eq_true] at h
  exact ⟨Plasma.LeaseReplay.valid_initial_sound w.initial h.1.1.2,
    Plasma.SealedLeaseReplay.replay_sound (of_decide_eq_true h.2)⟩

theorem accepted_contract_pinned (w : Plasma.LeaseReplay.Witness) (h : accepts w = true) :
    w.version = 3 ∧ w.rule = .nonShortening ∧ w.contractC2Sha256 = contractC2 := by
  simp only [accepts, Bool.and_eq_true, beq_iff_eq] at h
  refine ⟨h.1.1.1.1.1, ?_, h.1.1.1.2⟩
  have hb := h.1.1.1.1.2
  cases hr : w.rule with
  | reset => rw [hr] at hb; change false = true at hb; contradiction
  | nonShortening => rfl

theorem separate_from_v2 (w : Plasma.LeaseReplay.Witness) (h : accepts w = true) :
    Plasma.SealedLeaseReplay.accepts w = false := by
  have hv := (accepted_contract_pinned w h).1
  simp [Plasma.SealedLeaseReplay.accepts, hv]

/-- Same exact eligible-expiry dispositions as historical v2, separately bound
to current C2. No new ordinary-failure or concurrent/interval model. -/
def acceptsDisposition (w : Plasma.DispositionReplay.Witness) : Bool :=
  w.version == 3 && w.rule == .nonShortening &&
  w.contractC2Sha256 == contractC2 && w.kind == "sealed-expiry-disposition" &&
  Plasma.LeaseReplay.validInitial w.initial && w.records.length ≤ 4096 &&
  match w.finalReadback with
  | none => false
  | some finish => decide (Plasma.DispositionReplay.replay w.rule w.initial w.records = some finish)

theorem accepted_disposition_legal (w : Plasma.DispositionReplay.Witness)
    (h : acceptsDisposition w = true) :
    valid w.initial ∧ ∃ finish, w.finalReadback = some finish ∧
      Plasma.DispositionReplay.LegalTrace w.rule w.initial w.records finish := by
  simp only [acceptsDisposition, Bool.and_eq_true] at h
  refine ⟨Plasma.LeaseReplay.valid_initial_sound w.initial h.1.1.2, ?_⟩
  cases hf : w.finalReadback with
  | none => simp [hf] at h
  | some finish =>
    exact ⟨finish, rfl, Plasma.DispositionReplay.replay_sound
      (of_decide_eq_true (by simpa [hf] using h.2))⟩

theorem accepted_disposition_pinned (w : Plasma.DispositionReplay.Witness)
    (h : acceptsDisposition w = true) :
    w.version = 3 ∧ w.rule = .nonShortening ∧ w.contractC2Sha256 = contractC2 ∧
      w.kind = "sealed-expiry-disposition" := by
  simp only [acceptsDisposition, Bool.and_eq_true, beq_iff_eq] at h
  refine ⟨h.1.1.1.1.1.1, ?_, h.1.1.1.1.2, h.1.1.1.2⟩
  have hb := h.1.1.1.1.1.2
  cases hr : w.rule with
  | reset => rw [hr] at hb; change false = true at hb; contradiction
  | nonShortening => rfl

theorem disposition_separate_from_v2 (w : Plasma.DispositionReplay.Witness)
    (h : acceptsDisposition w = true) : Plasma.DispositionReplay.accepts w = false := by
  have hv := (accepted_disposition_pinned w h).1
  simp [Plasma.DispositionReplay.accepts, hv]

end Plasma.CurrentLeaseReplay
