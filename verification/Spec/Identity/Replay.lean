import Spec.Identity

namespace Plasma.Identity.Replay
open Plasma.Identity

/-- External committed policy changes are assumptions, not agent commands
exposed by Plasma. Each following operation reauthorizes current state. -/
inductive Command
  | apply (context : Context) (operation : Operation) (target : Target)
  | read (context : Context) (query : ReadQuery)
  | revokeGrant | revokeCredential | removeMembership | demoteViewer
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure State where
  action : ActionState
  resources : List Resource
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Observation
  | decision (value : Decision)
  | query (value : ReadObservation)
  | trustedPolicyCommit
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Outcome where
  after : State
  observed : Observation
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def update (s : State) (policy : Policy) : State :=
  { s with action := {s.action with policy := policy}}

inductive Legal (s : State) : Command → Outcome → Prop
  | apply {q o t r} : ActionStep s.action s.resources q o t r →
      Legal s (.apply q o t) ⟨{s with action := r.after},.decision r.decision⟩
  | read {q rq r} : ReadRel s.action.policy s.resources q rq r →
      Legal s (.read q rq) ⟨s,.query r⟩
  | revokeGrant : Legal s .revokeGrant ⟨update s (Identity.revokeGrant s.action.policy),.trustedPolicyCommit⟩
  | revokeCredential : Legal s .revokeCredential ⟨update s (Identity.revokeCredential s.action.policy),.trustedPolicyCommit⟩
  | removeMembership : Legal s .removeMembership ⟨update s (Identity.removeMembership s.action.policy),.trustedPolicyCommit⟩
  | demoteViewer : Legal s .demoteViewer ⟨update s (Identity.demoteViewer s.action.policy),.trustedPolicyCommit⟩

def transition (s : State) : Command → Outcome
  | .apply q o t =>
    let r := step s.action s.resources q o t
    ⟨{s with action := r.after},.decision r.decision⟩
  | .read q rq => ⟨s,.query (Identity.read s.action.policy s.resources q rq)⟩
  | .revokeGrant => ⟨update s (Identity.revokeGrant s.action.policy),.trustedPolicyCommit⟩
  | .revokeCredential => ⟨update s (Identity.revokeCredential s.action.policy),.trustedPolicyCommit⟩
  | .removeMembership => ⟨update s (Identity.removeMembership s.action.policy),.trustedPolicyCommit⟩
  | .demoteViewer => ⟨update s (Identity.demoteViewer s.action.policy),.trustedPolicyCommit⟩

theorem transition_sound (s c) : Legal s c (transition s c) := by
  cases c with
  | apply q o t => exact .apply (step_sound s.action s.resources q o t)
  | read q rq => exact .read (read_sound s.action.policy s.resources q rq)
  | revokeGrant => exact .revokeGrant
  | revokeCredential => exact .revokeCredential
  | removeMembership => exact .removeMembership
  | demoteViewer => exact .demoteViewer

theorem transition_complete {s c out} (h : Legal s c out) : transition s c = out := by
  cases h with
  | apply h => simp [transition,step_complete h]
  | read h => simp [transition,read_complete h]
  | revokeGrant => rfl
  | revokeCredential => rfl
  | removeMembership => rfl
  | demoteViewer => rfl

structure Record where
  command : Command
  outcome : Outcome
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive LegalTrace : State → List Record → State → Prop
  | nil : LegalTrace s [] s
  | cons : Legal s r.command r.outcome → LegalTrace r.outcome.after rs finish →
      LegalTrace s (r :: rs) finish

def replay (s : State) : List Record → Option State
  | [] => some s
  | r :: rs =>
    let actual := transition s r.command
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
      · rw [← eq]; exact transition_sound _ _
      · rw [← eq]; exact ih h
    next => contradiction

theorem replay_complete {s rs finish} (h : LegalTrace s rs finish) :
    replay s rs = some finish := by
  induction h with
  | nil => rfl
  | @cons s r rs finish legal tail ih =>
    simp [replay,transition_complete legal,ih]

/-- Initial effect history must be empty; initial policy may be denied or
malformed, to test fail-closed behavior. Trusted policy changes never
invent rows or confer new authority in this slice.
Resource/domain validity is outside this selected authorization lane. -/
def contractC3 : String := "5841baf4ccd496127b8673a9d7e9050a1e26bba43c5883e54d57846569acb8fc"

structure Witness where
  version : Nat
  contractC3Sha256 : String
  initial : State
  records : List Record
  final : State
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def accepts (w : Witness) : Bool :=
  w.version == 1 && w.contractC3Sha256 == contractC3 &&
  w.initial.action.effects.isEmpty && w.records.length ≤ 4096 &&
  decide (replay w.initial w.records = some w.final)

theorem accepted_legal {w} (h : accepts w = true) :
    w.initial.action.effects = [] ∧ LegalTrace w.initial w.records w.final := by
  simp only [accepts,Bool.and_eq_true] at h
  exact ⟨List.isEmpty_iff.mp h.1.1.2,replay_sound (of_decide_eq_true h.2)⟩

end Plasma.Identity.Replay
