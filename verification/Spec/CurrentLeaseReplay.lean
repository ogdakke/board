import Spec.SealedLeaseReplay
import Spec.DispositionReplay

/-!
Explicit v3 binding to the landed C2 contract. Historical v2 C2 was
fd27cd38d604e4a3d22774c2a5e38cda45868d58b404db93765f206245fe3232; the
prior v3 C2 was 3e388898132c93a4783dbb8a988f11ab0390567c54b8ff38cb17cfc0810a006a
(one C3 authority note "actor.list is governed by C3" from v2). Current C2
aa60471099508861d4b553c8a3b2e679ee09675824a754c1fc36e923f7466c20 changes
message post/reply/task-root retry identity (same author + channel/root/replyTo
place, not request digest; task batch keeps digest) and states the
channel.create rule for first posts/channels while rename stays manage-only.
No lease or event rule changed. This model does not model message/channel
authorization or actor.list and does not infer caller authorization; F3/C3 and
live observations remain separate.

v2 remains an independent historical contract checker: no version retag or
mixed contract hashes. v3 intentionally reuses the already proven legal
lease relation, and does not widen its operation or failure alphabet.
-/
namespace Plasma.CurrentLeaseReplay
open Plasma.Leases

def priorC2 : String := Plasma.SealedLeaseReplay.contractC2
def contractC2 : String := "aa60471099508861d4b553c8a3b2e679ee09675824a754c1fc36e923f7466c20"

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
