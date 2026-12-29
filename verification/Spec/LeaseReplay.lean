import Spec.Leases

/-! F10 starter: a checked sequential witness, not a linearizability search,
nor a complete capture validator. Model legality is F1's independently defined
Relation, not a replay of database source. A valid initial state and exact
recorded observations are explicit assumptions; F11/F12 discharge history
and observation conditions separately. -/
namespace Plasma.LeaseReplay
open Plasma.Leases

structure ObservedStep where
  operation : Operation
  sample : LogicalTime
  observed : Result
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Witness where
  version : Nat
  rule : RenewRule
  contractC2Sha256 : String
  initial : State
  steps : List ObservedStep
  final : State
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def contractFor : RenewRule → String
  | .reset => "699f5ba7ab4af6370b184dddcad8427aab567d091cf701df184a3d6ba11eaec1"
  | .nonShortening => "ada7b96d08109bcd4d306e1733839dfb3822fb81d59e6a4831b8c9371802951e"

def validInitial (s : State) : Bool :=
  match s.claim with
  | none => decide (s.status ≠ .claimed)
  | some c => decide (s.status = .claimed ∧ c.epoch = s.epoch ∧ 0 < c.epoch)

theorem valid_initial_sound (s : State) (h : validInitial s = true) :
    valid s := by
  unfold validInitial at h
  unfold valid
  cases hc : s.claim <;> simpa [hc] using h

/-- A legal sequential explanation of every supplied exact observation. -/
inductive LegalTrace (rule : RenewRule) : State → List ObservedStep → State → Prop
  | nil (s : State) : LegalTrace rule s [] s
  | cons {s first rest finish}
      (legal : Relation rule first.sample s first.operation first.observed)
      (tail : LegalTrace rule first.observed.after rest finish) :
      LegalTrace rule s (first :: rest) finish

def replay (rule : RenewRule) (s : State) : List ObservedStep → Option State
  | [] => some s
  | first :: rest =>
    let computed := step rule first.sample s first.operation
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
        exact step_sound rule first.sample s first.operation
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
    have eq := step_complete legal
    simp [replay, ← eq, ih]

def accepts (w : Witness) : Bool :=
  w.version == 1 && w.contractC2Sha256 == contractFor w.rule &&
  validInitial w.initial && w.steps.length ≤ 4096 &&
  decide (replay w.rule w.initial w.steps = some w.final)

theorem accepted_witness_legal (w : Witness) (h : accepts w = true) :
    valid w.initial ∧ LegalTrace w.rule w.initial w.steps w.final := by
  simp only [accepts, Bool.and_eq_true] at h
  exact ⟨valid_initial_sound w.initial h.1.1.2, replay_sound (of_decide_eq_true h.2)⟩

end Plasma.LeaseReplay
