import Spec.Blobs

namespace Plasma.Blobs.Replay
open Plasma.Blobs

def contractC5 : String := "6d3ad4b6ef313e54dd2659bd17f9fe03dc69a9bb57739d2f6c7f753d50b4726d"

structure Record where
  command : Command
  outcome : Outcome
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Witness where
  version : Nat
  contractC5Sha256 : String
  initial : State
  records : List Record
  final : State
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive LegalTrace : State → List Record → State → Prop
  | nil : LegalTrace s [] s
  | cons : Legal s r.command r.outcome → LegalTrace r.outcome.after rs finish →
      LegalTrace s (r :: rs) finish

def replay (s : State) : List Record → Option State
  | [] => some s
  | r :: rs =>
    let actual := step s r.command
    if actual = r.outcome then replay actual.after rs else none

theorem replay_sound {s rs finish} (h : replay s rs = some finish) :
    LegalTrace s rs finish := by
  induction rs generalizing s with
  | nil => simp [replay] at h; subst finish; exact .nil
  | cons r rs ih =>
    simp only [replay] at h
    split at h
    next eq =>
      apply LegalTrace.cons
      · rw [← eq]; exact step_sound _ _
      · rw [← eq]; exact ih h
    next => contradiction

theorem replay_complete {s rs finish} (h : LegalTrace s rs finish) :
    replay s rs = some finish := by
  induction h with
  | nil => rfl
  | @cons s r rs finish legal tail ih =>
    simp [replay,step_complete legal,ih]

theorem trace_preserves_valid {s rs finish} (h : LegalTrace s rs finish) (valid : Valid s) : Valid finish := by
  induction h with
  | nil => exact valid
  | @cons s r rs finish legal tail ih =>
    apply ih
    rw [← step_complete legal]
    exact step_preserves_valid valid

theorem trace_preserves_reserved {s rs finish k} (h : LegalTrace s rs finish) (old : k ∈ s.reserved) :
    k ∈ finish.reserved := by
  induction h with
  | nil => exact old
  | @cons s r rs finish legal tail ih =>
    apply ih
    rw [← step_complete legal]
    exact reserved_keys_retained old

theorem trace_preserves_identity {s rs finish k} (h : LegalTrace s rs finish)
    (old : identity s.slot = some k) : identity finish.slot = some k := by
  induction h with
  | nil => exact old
  | @cons s r rs finish legal tail ih =>
    apply ih
    rw [← step_complete legal]
    exact identity_no_reassignment old

theorem trace_preserves_foreign {s rs finish info} (h : LegalTrace s rs finish)
    (old : s.physical = .foreign info) : finish.physical = .foreign info := by
  induction h with
  | nil => exact old
  | @cons s r rs finish legal tail ih =>
    apply ih
    rw [← step_complete legal]
    exact foreign_bytes_never_changed old

def Initial (s : State) : Prop :=
  s.slot = .empty ∧ s.leases = [] ∧ s.retiredReadIds = [] ∧ s.events = [] ∧ s.backupActive = false ∧
  0 < s.grace ∧ (match s.physical with | .owned _ => False | _ => True)

instance (s : State) : Decidable (Initial s) := by
  cases s with
  | mk tk rs slot physical now grace ls retired backup ev =>
    cases physical <;> unfold Initial <;> infer_instance

theorem initial_sound {s} (h : Initial s) : Valid s := by
  simp [Valid,slotSound,reservedSound,Slot.intent,h.1]

def accepts (w : Witness) : Bool :=
  w.version == 1 && w.contractC5Sha256 == contractC5 &&
    decide (Initial w.initial) && w.records.length ≤ 4096 &&
    decide (replay w.initial w.records = some w.final)

theorem accepted_legal {w} (h : accepts w = true) :
    Initial w.initial ∧ LegalTrace w.initial w.records w.final ∧ Valid w.final := by
  simp only [accepts,Bool.and_eq_true] at h
  have ini := of_decide_eq_true h.1.1.2
  have trace := replay_sound (of_decide_eq_true h.2)
  exact ⟨ini,trace,trace_preserves_valid trace (initial_sound ini)⟩

end Plasma.Blobs.Replay
