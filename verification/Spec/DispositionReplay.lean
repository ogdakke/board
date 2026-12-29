import Spec.SealedLeaseReplay

/-! Exact sequential witness for the generalized v2 expiry transaction.
Public observations, optional privileged effects and a final durable readback
are distinguished from the witness's candidate hidden disposition. A legal
witness explains observations; it does not prove which physical commit occurred.
Ordinary transaction failures, interval clocks and concurrent ordering are
outside this exact witness model. -/
namespace Plasma.DispositionReplay
open Plasma.Leases Plasma.Leases.SealedExpiry

structure ObservedStep where
  request : Request
  sample : LogicalTime
  choice : ExpiryDisposition
  publicObservation : PublicObservation
  durableReadback : Option State
  observedEvents : Option (List EventKind)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Witness where
  version : Nat
  rule : RenewRule
  contractC2Sha256 : String
  kind : String
  initial : State
  records : List ObservedStep
  finalReadback : Option State
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- Only eligible, syntactically valid expiry work has generalized failure
choices. Committed remains the exact ordinary observation choice; F5 must
model failure of non-expiry operations separately. -/
def Allowed (s : State) (r : ObservedStep) : Prop :=
  r.choice = .committed ∨
    (r.request.syntaxValid = true ∧ Eligible s (decisionTime s r.sample) r.request.operation)

def allowedB (s : State) (r : ObservedStep) : Bool :=
  if r.choice = .committed then true
  else r.request.syntaxValid && eligible s (decisionTime s r.sample) r.request.operation

theorem allowed_sound {s r} (h : allowedB s r = true) : Allowed s r := by
  unfold allowedB at h
  split at h
  next hc => exact .inl hc
  next _ =>
    rw [Bool.and_eq_true] at h
    exact .inr ⟨h.1, eligible_sound h.2⟩

theorem allowed_complete {s r} (h : Allowed s r) : allowedB s r = true := by
  unfold Allowed at h
  rcases h with hc | ⟨hs, he⟩
  · simp [allowedB, hc]
  · simp [allowedB, hs, eligible_complete he]

def ReadbackMatches (r : ObservedStep) (o : Outcome) : Prop :=
  (r.durableReadback = none ∨ r.durableReadback = some o.after) ∧
  (r.observedEvents = none ∨ r.observedEvents = some o.events) ∧
  r.publicObservation = o.observation

instance (r : ObservedStep) (o : Outcome) : Decidable (ReadbackMatches r o) := by
  unfold ReadbackMatches
  infer_instance

def matchesB (r : ObservedStep) (o : Outcome) : Bool :=
  decide (ReadbackMatches r o)

theorem matches_iff (r : ObservedStep) (o : Outcome) :
    matchesB r o = true ↔ ReadbackMatches r o := by
  simp [matchesB]

inductive LegalTrace (rule : RenewRule) : State → List ObservedStep → State → Prop
  | nil (s : State) : LegalTrace rule s [] s
  | cons {s r rest finish o}
      (allowed : Allowed s r)
      (legal : SealedExpiry.Relation rule r.sample s r.request r.choice o)
      (matched : ReadbackMatches r o)
      (tail : LegalTrace rule o.after rest finish) :
      LegalTrace rule s (r :: rest) finish

def replay (rule : RenewRule) (s : State) : List ObservedStep → Option State
  | [] => some s
  | r :: rest =>
    let computed := SealedExpiry.step rule r.sample s r.request r.choice
    if allowedB s r && matchesB r computed then replay rule computed.after rest else none

theorem replay_sound {rule : RenewRule} {s finish : State} {records : List ObservedStep}
    (h : replay rule s records = some finish) : LegalTrace rule s records finish := by
  induction records generalizing s with
  | nil =>
      simp [replay] at h
      subst finish
      exact .nil s
  | cons r rest ih =>
      simp only [replay] at h
      split at h
      next hb =>
        rw [Bool.and_eq_true] at hb
        exact .cons (allowed_sound hb.1) (SealedExpiry.step_sound _ _ _ _ _)
          ((matches_iff _ _).mp hb.2) (ih h)
      next => contradiction

theorem replay_complete {rule : RenewRule} {s finish : State} {records : List ObservedStep}
    (h : LegalTrace rule s records finish) : replay rule s records = some finish := by
  induction h with
  | nil => rfl
  | @cons s r rest finish o allowed legal matched _ ih =>
    have eq := SealedExpiry.step_complete legal
    simp [replay, allowed_complete allowed, ← eq, (matches_iff _ _).mpr matched, ih]

def accepts (w : Witness) : Bool :=
  w.version == 2 && w.rule == .nonShortening &&
  w.contractC2Sha256 == SealedLeaseReplay.contractC2 &&
  w.kind == "sealed-expiry-disposition" &&
  LeaseReplay.validInitial w.initial && w.records.length ≤ 4096 &&
  match w.finalReadback with
  | none => false
  | some finish => decide (replay w.rule w.initial w.records = some finish)

theorem accepted_witness_legal (w : Witness) (h : accepts w = true) :
    valid w.initial ∧ ∃ finish, w.finalReadback = some finish ∧
      LegalTrace w.rule w.initial w.records finish := by
  simp only [accepts, Bool.and_eq_true] at h
  refine ⟨LeaseReplay.valid_initial_sound w.initial h.1.1.2, ?_⟩
  cases hf : w.finalReadback with
  | none => simp [hf] at h
  | some finish =>
    exact ⟨finish, rfl, replay_sound (of_decide_eq_true (by simpa [hf] using h.2))⟩

theorem accepted_metadata_pinned (w : Witness) (h : accepts w = true) :
    w.version = 2 ∧ w.rule = .nonShortening ∧
    w.contractC2Sha256 = SealedLeaseReplay.contractC2 ∧ w.kind = "sealed-expiry-disposition" := by
  simp only [accepts, Bool.and_eq_true, beq_iff_eq] at h
  refine ⟨h.1.1.1.1.1.1, ?_, h.1.1.1.1.2, h.1.1.1.2⟩
  have hb := h.1.1.1.1.1.2
  cases hr : w.rule with
  | reset =>
      rw [hr] at hb
      change false = true at hb
      contradiction
  | nonShortening => rfl

end Plasma.DispositionReplay
