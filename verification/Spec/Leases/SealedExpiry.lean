import Spec.Leases

/-! F1 post-review expiry amendment, separate from the historical lease oracle.

C2/C3/C4/C8 source amendment 9d70158f598f57651dca40b4d05f8f1651615639.
A current authorized exact proof observed at/after its deadline commits an
expiry (not the requested work) before a definitive claim_lost response.
Actual SQL atomicity and commit classification are assumptions and require
F5/F12/F13 evidence. Symbolic tokens never contain real credentials. -/

namespace Plasma.Leases.SealedExpiry

abbrev version := "sealed-expiry-v2"

private def callerMemDecidable (c : Caller) (xs : List Caller) : Decidable (c ∈ xs) :=
  match xs with
  | [] => isFalse (by simp)
  | x :: rest =>
      let _ : Decidable (c ∈ rest) := callerMemDecidable c rest
      decidable_of_iff (c = x ∨ c ∈ rest) List.mem_cons.symm
local instance (c : Caller) (xs : List Caller) : Decidable (c ∈ xs) := callerMemDecidable c xs

/-- Independent eligibility relation. This is intentionally not an ordinary
work permit: expiredAt replaces the live-time predicate, and the sole effect
authorized below is clearing this same generation. Input validity precedes
sealing. Rich reason/result/kind payload validation is a trusted syntax
boundary, represented separately by Request.syntaxValid. -/
inductive Eligible (s : State) (now : LogicalTime) : Operation → Prop
  | work {caller p action c} :
      s.claim = some c → expiredAt s now c →
      caller ∈ s.workers → c.actor = caller.actor →
      matchesProof c p → actionValid action →
      Eligible s now (.work caller p action)

/-- Deterministic inspection of the current single claim slot. -/
def eligible (s : State) (now : LogicalTime) (op : Operation) : Bool :=
  match op with
  | .work caller p action =>
      match s.claim with
      | none => false
      | some c => decide (expiredAt s now c ∧ caller ∈ s.workers ∧ c.actor = caller.actor ∧
                           matchesProof c p ∧ actionValid action)
  | _ => false

theorem eligible_sound {s now op} (h : eligible s now op = true) : Eligible s now op := by
  cases op <;> simp only [eligible, Bool.false_eq_true] at h
  all_goals try contradiction
  case work caller p action =>
    cases hc : s.claim with
    | none => simp [hc] at h
    | some c =>
        simp only [hc, decide_eq_true_eq] at h
        exact .work hc h.1 h.2.1 h.2.2.1 h.2.2.2.1 h.2.2.2.2

theorem eligible_complete {s now op} (h : Eligible s now op) : eligible s now op = true := by
  cases h with
  | work hc he ha hx hp hv =>
      simp only [eligible, hc, decide_eq_true_eq]
      exact ⟨he, ha, hx, hp, hv⟩

theorem eligible_iff (s now op) : eligible s now op = true ↔ Eligible s now op :=
  ⟨eligible_sound, eligible_complete⟩

/-- Eligibility fixes current actor and generation and rules out any live
work authorization at that sample. This excludes a hidden or stale proof
from committing another claim's expiry. -/
theorem eligible_exact_current {s now caller p action} (h : Eligible s now (.work caller p action)) :
    ∃ c, s.claim = some c ∧ c.actor = caller.actor ∧ p.epoch = s.epoch ∧
      p.token = c.token ∧ caller ∈ s.workers ∧ c.«until» ≤ now ∧ actionValid action := by
  cases h with
  | work hc he ha hx hp hv =>
      exact ⟨_, hc, hx, hp.1.trans he.2.1, hp.2, ha, he.2.2, hv⟩

def sealedState (s : State) (now : LogicalTime) : State :=
  { s with status := .ready, claim := none, lastWall := now }

def sealedResult (s : State) (now : LogicalTime) : Leases.Result :=
  ⟨sealedState s now, .denied .claimLost, [.taskExpired]⟩

/-- The versioned known-commit oracle retains legacy wire codec for synthetic
sequential histories with valid input and known transaction outcome. Never
use it to force a particular outcome of an uncertain commit. -/
def knownStep (rule : RenewRule) (sample : LogicalTime) (s : State) (op : Operation) : Leases.Result :=
  if eligible s (decisionTime s sample) op then
    sealedResult s (decisionTime s sample)
  else
    Leases.step rule sample s op

/-- Relational specification for known-commit traces, not defined by the
decision function. An eligible expiry is the only new definitive denied
outcome with a committed effect. Other legal observations remain exactly
the previous accepted/denied relation. -/
inductive KnownRelation (rule : RenewRule) (sample : LogicalTime) (s : State) (op : Operation) :
    Leases.Result → Prop
  | sealed :
      Eligible s (decisionTime s sample) op →
      KnownRelation rule sample s op ⟨{ s with status := .ready, claim := none, lastWall := decisionTime s sample }, .denied .claimLost, [.taskExpired]⟩
  | ordinary {r} :
      ¬ Eligible s (decisionTime s sample) op →
      Leases.Relation rule sample s op r →
      KnownRelation rule sample s op r

theorem knownStep_sound (rule sample s op) :
    KnownRelation rule sample s op (knownStep rule sample s op) := by
  unfold knownStep
  split
  next h => exact .sealed (eligible_sound h)
  next h =>
    exact .ordinary (fun he => h (eligible_complete he)) (Leases.step_sound _ _ _ _)

theorem knownStep_complete {rule sample s op r} (h : KnownRelation rule sample s op r) :
    r = knownStep rule sample s op := by
  cases h with
  | sealed he => simp [knownStep, eligible_complete he, sealedResult, sealedState]
  | ordinary hn hleg =>
      have h : ¬ eligible s (decisionTime s sample) op = true :=
        fun x => hn (eligible_sound x)
      simp [knownStep, h, Leases.step_complete hleg]

/-- These choices describe the actual, possibly hidden transaction result
of an *eligible expiry seal*. They are not client inputs or an inference
from a transport exception. Ordinary operations are modeled by the legacy
committed transition; their failures belong in the F5 transaction model. -/
inductive ExpiryDisposition
  | committed | rolledBack | unknownCommitted | unknownRolledBack
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Request where
  operation : Operation
  syntaxValid : Bool
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- Caller observation only. Unknown does not distinguish the two actual
hidden database outcomes. InvalidRequest models malformed rich payloads
rejected before an eligible work request is handed to the lease layer. -/
inductive PublicObservation
  | definite (observation : Leases.Observation)
  | invalidRequest | unavailable | commitUnknown
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Outcome where
  after : State
  observation : PublicObservation
  events : List EventKind
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def fromLegacy (r : Leases.Result) : Outcome :=
  ⟨r.after, .definite r.observation, r.events⟩

def expiryOutcome (s : State) (now : LogicalTime) (d : ExpiryDisposition) : Outcome :=
  match d with
  | .committed => fromLegacy (sealedResult s now)
  | .rolledBack => ⟨s, .unavailable, []⟩
  | .unknownCommitted => ⟨sealedState s now, .commitUnknown, [.taskExpired]⟩
  | .unknownRolledBack => ⟨s, .commitUnknown, []⟩

def step (rule : RenewRule) (sample : LogicalTime) (s : State) (req : Request)
    (d : ExpiryDisposition) : Outcome :=
  if req.syntaxValid then
    if eligible s (decisionTime s sample) req.operation then
      expiryOutcome s (decisionTime s sample) d
    else
      fromLegacy (Leases.step rule sample s req.operation)
  else ⟨s, .invalidRequest, []⟩

/-- Independent legal outcomes, including rollback, uncertain response and
malformed request. The concrete event, domain state and clock update appear
together in each possible committed expiry outcome. The observed unknown
response cannot establish which branch occurred. -/
inductive Relation (rule : RenewRule) (sample : LogicalTime) (s : State) (req : Request) :
    ExpiryDisposition → Outcome → Prop
  | malformed {d} :
      req.syntaxValid = false →
      Relation rule sample s req d ⟨s, .invalidRequest, []⟩
  | ordinary {d r} :
      req.syntaxValid = true →
      ¬ Eligible s (decisionTime s sample) req.operation →
      Leases.Relation rule sample s req.operation r →
      Relation rule sample s req d ⟨r.after, .definite r.observation, r.events⟩
  | sealed :
      req.syntaxValid = true →
      Eligible s (decisionTime s sample) req.operation →
      Relation rule sample s req .committed
        ⟨{ s with status := .ready, claim := none, lastWall := decisionTime s sample },
          .definite (.denied .claimLost), [.taskExpired]⟩
  | rolledBack :
      req.syntaxValid = true →
      Eligible s (decisionTime s sample) req.operation →
      Relation rule sample s req .rolledBack ⟨s, .unavailable, []⟩
  | unknownCommitted :
      req.syntaxValid = true →
      Eligible s (decisionTime s sample) req.operation →
      Relation rule sample s req .unknownCommitted
        ⟨{ s with status := .ready, claim := none, lastWall := decisionTime s sample },
          .commitUnknown, [.taskExpired]⟩
  | unknownRolledBack :
      req.syntaxValid = true →
      Eligible s (decisionTime s sample) req.operation →
      Relation rule sample s req .unknownRolledBack ⟨s, .commitUnknown, []⟩

theorem step_sound (rule sample s req d) : Relation rule sample s req d (step rule sample s req d) := by
  unfold step
  split
  next hs =>
    split
    next he =>
      have h := eligible_sound he
      cases d with
      | committed => exact .sealed hs h
      | rolledBack => exact .rolledBack hs h
      | unknownCommitted => exact .unknownCommitted hs h
      | unknownRolledBack => exact .unknownRolledBack hs h
    next he =>
      exact .ordinary hs (fun h => he (eligible_complete h)) (Leases.step_sound _ _ _ _)
  next hs =>
    have h : req.syntaxValid = false := Bool.eq_false_iff.mpr hs
    exact .malformed h

theorem step_complete {rule sample s req d r} (h : Relation rule sample s req d r) :
    r = step rule sample s req d := by
  cases h with
  | malformed hs => simp [step, hs]
  | ordinary hs hn hl =>
      have he : ¬ eligible s (decisionTime s sample) req.operation = true :=
        fun x => hn (eligible_sound x)
      simp [step, hs, he, fromLegacy, Leases.step_complete hl]
  | sealed hs he => simp [step, hs, eligible_complete he, expiryOutcome, fromLegacy, sealedResult, sealedState]
  | rolledBack hs he => simp [step, hs, eligible_complete he, expiryOutcome]
  | unknownCommitted hs he => simp [step, hs, eligible_complete he, expiryOutcome, sealedState]
  | unknownRolledBack hs he => simp [step, hs, eligible_complete he, expiryOutcome]

theorem committed_step_matches_known (rule sample s op) :
    step rule sample s ⟨op,true⟩ .committed = fromLegacy (knownStep rule sample s op) := by
  simp only [step, knownStep, Bool.true_eq, if_true]
  split <;> rfl


theorem known_expiry_seals {rule sample s op}
    (h : Eligible s (decisionTime s sample) op) :
    knownStep rule sample s op = sealedResult s (decisionTime s sample) := by
  simp [knownStep, eligible_complete h]

theorem committed_expiry_seals {rule sample s req}
    (hs : req.syntaxValid = true) (he : Eligible s (decisionTime s sample) req.operation) :
    step rule sample s req .committed =
      ⟨{ s with status := .ready, claim := none, lastWall := decisionTime s sample },
        .definite (.denied .claimLost), [.taskExpired]⟩ := by
  simp [step, hs, eligible_complete he, expiryOutcome, fromLegacy, sealedResult, sealedState]

theorem failed_expiry_rollback_is_unavailable {rule sample s req}
    (hs : req.syntaxValid = true) (he : Eligible s (decisionTime s sample) req.operation) :
    step rule sample s req .rolledBack = ⟨s, .unavailable, []⟩ := by
  simp [step, hs, eligible_complete he, expiryOutcome]

theorem unknown_expiry_observation_not_definite {rule sample s req}
    (hs : req.syntaxValid = true) (he : Eligible s (decisionTime s sample) req.operation) :
    (step rule sample s req .unknownCommitted).observation = .commitUnknown ∧
    (step rule sample s req .unknownRolledBack).observation = .commitUnknown := by
  simp [step, hs, eligible_complete he, expiryOutcome]

theorem unknown_expiry_distinct_hidden_effects {rule sample s req}
    (hs : req.syntaxValid = true) (he : Eligible s (decisionTime s sample) req.operation) :
    step rule sample s req .unknownCommitted =
      ⟨sealedState s (decisionTime s sample), .commitUnknown, [.taskExpired]⟩ ∧
    step rule sample s req .unknownRolledBack = ⟨s, .commitUnknown, []⟩ ∧
    (step rule sample s req .unknownCommitted).observation =
      (step rule sample s req .unknownRolledBack).observation := by
  simp [step, hs, eligible_complete he, expiryOutcome]

theorem malformed_never_seals (rule sample s op d) :
    step rule sample s ⟨op,false⟩ d = ⟨s,.invalidRequest,[]⟩ := by
  simp [step]

theorem ineligible_falls_back {rule sample s req d}
    (hs : req.syntaxValid = true) (hn : ¬ Eligible s (decisionTime s sample) req.operation) :
    step rule sample s req d = fromLegacy (Leases.step rule sample s req.operation) := by
  have he : ¬ eligible s (decisionTime s sample) req.operation = true :=
    fun x => hn (eligible_sound x)
  simp [step, hs, he]

/-- An eligible expiry is *not* live authority, regardless of exact token. -/
theorem expired_seal_never_executes_work {s sample caller p action}
    (h : Eligible s (decisionTime s sample) (.work caller p action)) :
    ¬ effectiveAuthority s sample caller p := by
  cases h with
  | work hc he _ _ _ _ => exact exact_deadline_no_authority hc he.2.2

theorem wrong_binding_ineligible {s now caller p action c}
    (hc : s.claim = some c)
    (wrong : c.actor ≠ caller.actor ∨ p.epoch ≠ c.epoch ∨ p.token ≠ c.token ∨ caller ∉ s.workers) :
    ¬ Eligible s now (.work caller p action) := by
  intro h
  cases h with
  | work hslot he ha hx hp hv =>
      have heq := Option.some.inj (hc.symm.trans hslot)
      cases heq
      rcases wrong with hact | hep | htok | hau
      · exact hact hx
      · exact hep hp.1
      · exact htok hp.2
      · exact hau ha

theorem wrong_binding_no_work_authority {s sample caller p c}
    (hc : s.claim = some c)
    (wrong : c.actor ≠ caller.actor ∨ p.epoch ≠ c.epoch ∨ p.token ≠ c.token ∨ caller ∉ s.workers) :
    ¬ effectiveAuthority s sample caller p := by
  intro h
  rcases h with ⟨other,hslot,hl,hp⟩
  have heq := Option.some.inj (hc.symm.trans hslot)
  subst other
  rcases wrong with hact | hep | htok | hau
  · exact hact hl.2.2.2.1
  · exact hep hp.1
  · exact htok hp.2
  · exact hau hl.2.2.1

theorem legacy_no_authority_no_work {rule sample s caller p action}
    (hn : ¬ effectiveAuthority s sample caller p) :
    Leases.step rule sample s (.work caller p action) =
      ⟨s,.denied (denialReason s (decisionTime s sample) (.work caller p action)),[]⟩ := by
  have hb : ∀ g, ¬ Good rule s (decisionTime s sample) (.work caller p action) g := by
    intro g hg
    cases hg with
    | work hc hw hv => exact hn ⟨_,hc,hw⟩
  have hr : Leases.Relation rule sample s (.work caller p action)
      ⟨s,.denied (denialReason s (decisionTime s sample) (.work caller p action)),[]⟩ :=
    Or.inr ⟨hb, _, denialReason_sound _ _ _, rfl⟩
  exact (Leases.step_complete hr).symm

/-- Wrong actor, epoch, token or current authorization is side-effect-free,
including at/after expiry and regardless of the requested expiry disposition. -/
theorem wrong_binding_no_expiry_effect {rule sample s caller p action c d}
    (hc : s.claim = some c)
    (wrong : c.actor ≠ caller.actor ∨ p.epoch ≠ c.epoch ∨ p.token ≠ c.token ∨ caller ∉ s.workers) :
    let r := step rule sample s ⟨.work caller p action,true⟩ d
    r.after = s ∧ r.events = [] := by
  have hi := wrong_binding_ineligible (now := decisionTime s sample) (action := action) hc wrong
  have ha := wrong_binding_no_work_authority (sample := sample) hc wrong
  have hr := ineligible_falls_back (rule := rule) (d := d) (req := ⟨.work caller p action,true⟩) rfl hi
  rw [hr, legacy_no_authority_no_work ha]
  exact ⟨rfl,rfl⟩

/-- Invalid lease duration with otherwise exact current expired proof cannot
seal: input validation is part of the independent eligibility relation. -/
theorem invalid_action_ineligible {s now caller p action} (h : ¬ actionValid action) :
    ¬ Eligible s now (.work caller p action) := by
  intro he
  cases he with
  | work _ _ _ _ _ hv => exact h hv

theorem invalid_expired_action_no_effect {rule sample s caller p action c d}
    (hc : s.claim = some c) (ht : c.«until» ≤ decisionTime s sample)
    (hv : ¬ actionValid action) :
    let r := step rule sample s ⟨.work caller p action,true⟩ d
    r.after = s ∧ r.events = [] := by
  have hn := invalid_action_ineligible (s := s) (now := decisionTime s sample) (caller := caller) (p := p) hv
  have ha := exact_deadline_no_authority (caller := caller) (p := p) hc ht
  rw [ineligible_falls_back (rule := rule) (d := d) (req := ⟨.work caller p action,true⟩) rfl hn,
      legacy_no_authority_no_work ha]
  exact ⟨rfl,rfl⟩

theorem sealed_valid (s now) : valid (sealedState s now) := by
  simp [sealedState, valid]

theorem step_preserves_valid {rule sample s req d} (hv : valid s) :
    valid (step rule sample s req d).after := by
  unfold step
  split
  next =>
    split
    next =>
      cases d <;> simp [expiryOutcome, fromLegacy, sealedResult, sealedState, valid] at ⊢
      all_goals exact hv
    next => exact Leases.step_preserves_valid hv
  next => exact hv

theorem step_epoch_monotone (rule sample s req d) : s.epoch ≤ (step rule sample s req d).after.epoch := by
  unfold step
  split
  next =>
    split
    next => cases d <;> simp [expiryOutcome, fromLegacy, sealedResult, sealedState]
    next => exact Leases.step_epoch_monotone _ _ _ _
  next => exact Nat.le_refl _

theorem step_clock_monotone (rule sample s req d) : s.lastWall ≤ (step rule sample s req d).after.lastWall := by
  unfold step
  split
  next =>
    split
    next =>
      cases d <;> simp [expiryOutcome, fromLegacy, sealedResult, sealedState]
      all_goals exact clock_monotone _ _
    next => exact Leases.step_clock_monotone _ _ _ _
  next => exact Nat.le_refl _

/-- Exclusive effective proof authority remains a state property under both
legacy and amended reachable states. -/
theorem step_exclusive_effective_authority {rule sample s req d laterSample a b pa pb}
    (ha : effectiveAuthority (step rule sample s req d).after laterSample a pa)
    (hb : effectiveAuthority (step rule sample s req d).after laterSample b pb) :
    a.actor = b.actor ∧ pa = pb :=
  exclusive_effective_authority ha hb

/-- A generation is fenced if it is strictly older than current, or is the
current generation and the claim slot is empty. Unlike an expiry time check
this invariant does not depend on any future wall clock sample. -/
def fenced (old : Epoch) (s : State) : Prop :=
  old ≤ s.epoch ∧ (old = s.epoch → s.claim = none)

theorem fenced_no_authority {old s sample caller p} (hf : fenced old s) (hp : p.epoch = old) :
    ¬ effectiveAuthority s sample caller p := by
  intro h
  have he : old = s.epoch := hp.symm.trans (effective_authority_epoch h)
  exact absent_claim_no_authority (hf.2 he) h

theorem fenced_no_seal {old s now caller p action} (hf : fenced old s) (hp : p.epoch = old) :
    ¬ Eligible s now (.work caller p action) := by
  intro h
  rcases eligible_exact_current h with ⟨c,hc,_,hep,_,_,_,_⟩
  have he : old = s.epoch := hp.symm.trans hep
  simp [hf.2 he] at hc

theorem sealed_fences_epoch (s now) : fenced s.epoch (sealedState s now) :=
  ⟨Nat.le_refl _, fun _ => rfl⟩

/-- Legacy ordinary transitions cannot un-fence a previously cleared epoch.
The only operation that installs a new claim increases the generation. -/
theorem legacy_preserves_fenced {old rule sample s op} (hf : fenced old s) :
    fenced old (Leases.step rule sample s op).after := by
  have hm := Leases.step_epoch_monotone rule sample s op
  refine ⟨Nat.le_trans hf.1 hm, ?_⟩
  intro he
  have hback : s.epoch ≤ old := by rw [he]; exact hm
  have heq : old = s.epoch := Nat.le_antisymm hf.1 hback
  have hc := hf.2 heq
  rcases Leases.step_sound rule sample s op with ⟨g,hg,hr⟩ | ⟨_,_,_,hr⟩
  · rw [hr] at he ⊢
    cases hg with
    | ready =>
        have hs : old = s.epoch + 1 := he
        exact False.elim (Nat.not_succ_le_self _ (hs ▸ hf.1))
    | reclaimed _ _ hslot _ => simp [hc] at hslot
    | recovered _ hslot _ _ => simp [hc] at hslot
    | work hslot _ _ => simp [hc] at hslot
    | expire hslot _ _ => simp [hc] at hslot
    | cancel => rfl
    | delete => rfl
    | revoke => exact hc
  · rw [hr]; exact hc

theorem step_preserves_fenced {old rule sample s req d} (hf : fenced old s) :
    fenced old (step rule sample s req d).after := by
  unfold step
  split
  next =>
    split
    next =>
      cases d <;> simp only [expiryOutcome, fromLegacy, sealedResult, sealedState, fenced]
      all_goals first | exact hf | exact ⟨hf.1,fun _ => True.intro⟩
    next => exact legacy_preserves_fenced hf
  next => exact hf

structure Command where
  sample : LogicalTime
  request : Request
  disposition : ExpiryDisposition
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def run (rule : RenewRule) (s : State) : List Command → State
  | [] => s
  | cmd :: rest => run rule (step rule cmd.sample s cmd.request cmd.disposition).after rest

theorem run_preserves_valid (rule s trace) (h : valid s) : valid (run rule s trace) := by
  induction trace generalizing s with
  | nil => exact h
  | cons cmd rest ih => exact ih _ (step_preserves_valid h)

theorem run_preserves_fenced (old rule s trace) (h : fenced old s) : fenced old (run rule s trace) := by
  induction trace generalizing s with
  | nil => exact h
  | cons cmd rest ih => exact ih _ (step_preserves_fenced h)

theorem run_epoch_monotone (rule s trace) : s.epoch ≤ (run rule s trace).epoch := by
  induction trace generalizing s with
  | nil => exact Nat.le_refl _
  | cons cmd rest ih =>
      exact Nat.le_trans (step_epoch_monotone rule cmd.sample s cmd.request cmd.disposition) (ih _)

theorem run_clock_monotone (rule s trace) : s.lastWall ≤ (run rule s trace).lastWall := by
  induction trace generalizing s with
  | nil => exact Nat.le_refl _
  | cons cmd rest ih =>
      exact Nat.le_trans (step_clock_monotone rule cmd.sample s cmd.request cmd.disposition) (ih _)

/-- Definitive expiry with an exact proof fences that generation forever in
every finite legal continuation, even on backward samples, re-claims by the
same actor with the same symbolic token, or later uncertain expiry commits.
No assumptions about monotonic *sample* order are needed. -/
theorem known_expiry_no_revival {rule sample s caller p action}
    (he : Eligible s (decisionTime s sample) (.work caller p action))
    (trace : List Command) (laterSample : LogicalTime) (anyCaller : Caller) (anyToken : TokenId) :
    ¬ effectiveAuthority
      (run rule (step rule sample s ⟨.work caller p action,true⟩ .committed).after trace)
      laterSample anyCaller ⟨p.epoch,anyToken⟩ := by
  have hr := committed_expiry_seals (rule := rule) (req := ⟨.work caller p action,true⟩) rfl he
  rw [hr]
  have hf := run_preserves_fenced s.epoch rule (sealedState s (decisionTime s sample)) trace
    (sealed_fences_epoch _ _)
  rcases eligible_exact_current he with ⟨_,_,_,hp,_,_,_,_⟩
  exact fenced_no_authority hf hp

/-- A fenced generation can never produce another expiry via an explicit due
sweep. The original slot is gone, or a later generation is present. -/
theorem fenced_expire_no_event {old rule sample s d} (hv : valid s) (hf : fenced old s) :
    step rule sample s ⟨.expire old,true⟩ d = ⟨s,.definite (.denied .claimLost),[]⟩ := by
  have hn : ¬ Eligible s (decisionTime s sample) (.expire old) := by intro h; cases h
  rw [ineligible_falls_back (rule := rule) (req := ⟨.expire old,true⟩) (d := d) rfl hn]
  by_cases he : old = s.epoch
  · simp [Leases.step, decideGood, hf.2 he, denialReason, fromLegacy]
  · have hl : old < s.epoch := Nat.lt_of_le_of_ne hf.1 he
    rw [stale_expirer_denied hv hl]
    rfl

/-- A fenced work proof cannot seal either; no second expiry event can be
generated by a retry of the old proof, at any decision time. -/
theorem fenced_work_no_event {old rule sample s caller p action d}
    (hf : fenced old s) (hp : p.epoch = old) :
    let r := step rule sample s ⟨.work caller p action,true⟩ d
    r.after = s ∧ r.events = [] := by
  have hn := fenced_no_seal (now := decisionTime s sample) (caller := caller) (action := action) hf hp
  have ha := fenced_no_authority (sample := sample) (caller := caller) hf hp
  rw [ineligible_falls_back (rule := rule) (req := ⟨.work caller p action,true⟩) (d := d) rfl hn,
      legacy_no_authority_no_work ha]
  exact ⟨rfl,rfl⟩

/-- The serialized seal-first then reclaim order emits one expiry from the
seal and one fresh claim from an already-ready vacant slot, not a second
expiry, even when the new sample is backwards. -/
theorem reclaim_after_seal {rule sealSample sample s caller token lease}
    (ha : claimAuthorized s caller lease) (hz : assignmentAllows s caller) :
    let old := sealedState s (decisionTime s sealSample)
    let r := knownStep rule sample old (.claim caller token lease)
    r.events = [.taskClaimed] ∧ r.after.epoch = s.epoch + 1 := by
  have h := ready_claim_enabled (rule := rule) (sample := sample)
    (s := sealedState s (decisionTime s sealSample)) (caller := caller)
    (token := token) (lease := lease) ha hz rfl rfl
  simp only [knownStep, eligible, Bool.false_eq_true, if_false]
  rw [h]
  simp [takeClaim, newClaim, sealedState]


theorem knownStep_preserves_valid {rule sample s op} (hv : valid s) :
    valid (knownStep rule sample s op).after := by
  have h := step_preserves_valid (rule := rule) (sample := sample) (req := ⟨op,true⟩)
    (d := .committed) hv
  rw [committed_step_matches_known] at h
  exact h

theorem knownStep_epoch_monotone (rule sample s op) :
    s.epoch ≤ (knownStep rule sample s op).after.epoch := by
  have h := step_epoch_monotone rule sample s ⟨op,true⟩ .committed
  rw [committed_step_matches_known] at h
  exact h

/-- Only an exact eligible current expired proof can return claimLost with a
committed expiry event. Ordinary claimLost denial remains side-effect-free.
This is the intentional new exception to the historical rejected_no_effect. -/
theorem sealed_denial_effect_iff (rule sample s op) :
    ((knownStep rule sample s op).observation = .denied .claimLost ∧
     (knownStep rule sample s op).events = [.taskExpired]) ↔
      Eligible s (decisionTime s sample) op := by
  constructor
  · intro h
    cases he : eligible s (decisionTime s sample) op with
    | true => exact eligible_sound he
    | false =>
        have hleg : knownStep rule sample s op = Leases.step rule sample s op := by
          simp [knownStep, he]
        rw [hleg] at h
        have hn := rejected_no_effect h.1
        rw [h.2] at hn
        exact False.elim (List.noConfusion hn.2)
  · intro he
    rw [known_expiry_seals he]
    exact ⟨rfl,rfl⟩

/-- Committing expiry at/after the deadline persists a floor at least the old
deadline; the domain clear and event are part of the very same result. -/
theorem known_expiry_persists_floor {rule sample s caller p action c}
    (hc : s.claim = some c)
    (he : Eligible s (decisionTime s sample) (.work caller p action)) :
    let r := knownStep rule sample s (.work caller p action)
    c.«until» ≤ r.after.lastWall ∧ r.after.claim = none ∧
    r.after.epoch = c.epoch ∧ r.events = [.taskExpired] := by
  rw [known_expiry_seals he]
  cases he with
  | work hslot hx _ _ _ _ =>
      have heq := Option.some.inj (hc.symm.trans hslot)
      cases heq
      exact ⟨hx.2.2,rfl,hx.2.1.symm,rfl⟩

/-- Reclaim-first: if old expiry is processed by a new claim, its new epoch
fences every old proof and any later attempt to seal the old generation.
Works even when the actor/token are reused. -/
theorem reclaim_first_fences_old_seal {rule sample s caller token lease c}
    (ha : claimAuthorized s caller lease) (hz : assignmentAllows s caller)
    (hc : s.claim = some c) (he : expiredAt s (decisionTime s sample) c) :
    let r := knownStep rule sample s (.claim caller token lease)
    r.events = [.taskExpired,.taskClaimed] ∧ fenced c.epoch r.after := by
  have hr := explicit_reclaim (rule := rule) (token := token) ha hz hc he
  simp only [knownStep, eligible, Bool.false_eq_true, if_false]
  rw [hr]
  refine ⟨rfl, ?_⟩
  simp only [takeClaim, newClaim, fenced]
  have hce := he.2.1
  constructor
  · rw [hce]; exact Nat.le_succ _
  · intro h
    rw [hce] at h
    exact False.elim (Nat.ne_of_lt (Nat.lt_succ_self _) h)

end Plasma.Leases.SealedExpiry
