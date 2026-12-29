import Spec.LeaseReplay
import Spec.Trace

/-! F11 normalizes finite, single-task lease histories. Raw record validation
and any projection to this model are explicit external assumptions. A client
disconnect is not an abort: an unknown invocation may be absent from the
committed model or perform one legal step. It has no assumed response bound. -/
namespace Plasma.History
open Plasma.Leases

inductive Recorded
  | exact (observation : Observation) (events : Option (List EventKind))
  | successOnly
  | denialOnly
  | unknown
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Entry where
  id : String
  invocation : Nat
  response : Option Nat
  barrierAfter : List Nat -- indices of explicitly established predecessors
  decision : DecisionInterval
  operation : Operation
  recorded : Recorded
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Readback
  | exact (state : State)
  | lease (status : TaskStatus) (epoch : Epoch) (claim : Option Claim)
      (assigned : Option ActorId) (clockFloor : Option LogicalTime)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure History where
  header : TraceHeader
  rule : RenewRule
  scope : String -- declared abstraction, not a proof of capture completeness
  initial : State
  entries : List Entry
  final : Readback
  finalEvents : Option (List EventKind)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Disposition
  | performed
  | absent
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
structure Choice where
  index : Nat
  disposition : Disposition
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def Recorded.matches (r : Recorded) (v : Result) : Prop :=
  match r with
  | .exact o events => v.observation = o ∧ (events = none ∨ events = some v.events)
  | .successOnly => ∃ a, v.observation = .accepted a
  | .denialOnly => ∃ d, v.observation = .denied d
  | .unknown => True

def Recorded.matchesB (r : Recorded) (v : Result) : Bool :=
  match r with
  | .exact o events => decide (v.observation = o ∧ (events = none ∨ events = some v.events))
  | .successOnly => match v.observation with | .accepted _ => true | _ => false
  | .denialOnly => match v.observation with | .denied _ => true | _ => false
  | .unknown => true

theorem matchesB_sound (r : Recorded) (v : Result) (h : r.matchesB v = true) :
    r.matches v := by
  cases r with
  | exact o events => simpa [Recorded.matches, Recorded.matchesB] using h
  | successOnly =>
    cases v with
    | mk after observation events =>
      cases observation <;> simp_all [Recorded.matchesB, Recorded.matches]
  | denialOnly =>
    cases v with
    | mk after observation events =>
      cases observation <;> simp_all [Recorded.matchesB, Recorded.matches]
  | unknown => trivial

def Readback.matches (r : Readback) (s : State) : Prop :=
  match r with
  | .exact expected => s = expected
  | .lease status epoch claim assigned clock => s.status = status ∧ s.epoch = epoch ∧
      s.claim = claim ∧ s.assigned = assigned ∧ (clock = none ∨ clock = some s.lastWall)

def Readback.matchesB (r : Readback) (s : State) : Bool :=
  match r with
  | .exact expected => decide (s = expected)
  | .lease status epoch claim assigned clock => decide (s.status = status ∧ s.epoch = epoch ∧
      s.claim = claim ∧ s.assigned = assigned ∧ (clock = none ∨ clock = some s.lastWall))

theorem readback_sound (r : Readback) (s : State) (h : r.matchesB s = true) :
    r.matches s := by
  cases r with
  | exact expected => simpa [Readback.matches, Readback.matchesB] using h
  | lease status epoch claim assigned clock => simpa [Readback.matches, Readback.matchesB] using h

/-- Only exact authoritative samples are supported. Intervals requiring
additional time search (including straddled expiry) remain inconclusive. -/
def entrySupported (n : Nat) (e : Entry) : Bool :=
  !e.id.isEmpty && e.invocation > 0 && e.decision.lower == e.decision.upper &&
  e.barrierAfter.all (fun i => i < n) &&
  match e.recorded, e.response with
  | .unknown, none => true
  | .unknown, some _ => false
  | _, some r => e.invocation < r
  | _, none => false

def History.supported (h : History) : Bool :=
  h.header.valid && !h.scope.isEmpty &&
  decide (h.header.contractSha256.filter (fun x => x.1 == "C2") =
    [("C2", LeaseReplay.contractFor h.rule)]) &&
  LeaseReplay.validInitial h.initial &&
  h.entries.length ≤ 6 &&
  h.entries.all (entrySupported h.entries.length) &&
  decide ((h.entries.map Entry.id).Nodup) &&
  decide ((h.entries.flatMap (fun e => e.invocation :: e.response.toList)).Nodup)

/-- Actual completed responses constrain later invocations. Unknown deliveries
have no invented return point; explicit causal barriers add edges. -/
def predecessors (h : History) (e : Entry) : List Nat :=
  h.entries.zipIdx.filterMap (fun (other,i) =>
    if other.response.any (fun r => r < e.invocation) || e.barrierAfter.contains i
    then some i else none)

def available (h : History) (seen : List Nat) (i : Nat) (e : Entry) : Bool :=
  !seen.contains i && (predecessors h e).all (fun p => seen.contains p)

structure Accumulator where
  state : State
  events : List EventKind
  seen : List Nat
  replay : List LeaseReplay.ObservedStep
  deriving Repr

def initialAcc (h : History) : Accumulator := ⟨h.initial, [], [], []⟩

/-- The witness carries only index/disposition; never an asserted state or
outcome. The checker recomputes model steps and compares recorded constraints. -/
def advance (h : History) (a : Accumulator) (c : Choice) : Option Accumulator := do
  let e ← h.entries[c.index]?
  if !available h a.seen c.index e then none else
    match c.disposition with
    | .performed =>
      let r := step h.rule e.decision.lower a.state e.operation
      if e.recorded.matchesB r then some ⟨r.after, a.events ++ r.events,
         a.seen ++ [c.index], a.replay ++ [⟨e.operation, e.decision.lower, r⟩]⟩ else none
    | .absent =>
      if e.recorded = .unknown then some { a with seen := a.seen ++ [c.index] } else none

/-- Relational order/effect obligation for a single chosen invocation. -/
inductive LegalAdvance (h : History) (a : Accumulator) (c : Choice) : Accumulator → Prop
  | performed {e r}
      (entry : h.entries[c.index]? = some e)
      (fresh : c.index ∉ a.seen)
      (order : ∀ p ∈ predecessors h e, p ∈ a.seen)
      (choice : c.disposition = .performed)
      (legal : Relation h.rule e.decision.lower a.state e.operation r)
      (observed : e.recorded.matches r) :
      LegalAdvance h a c ⟨r.after, a.events ++ r.events, a.seen ++ [c.index],
        a.replay ++ [⟨e.operation, e.decision.lower, r⟩]⟩
  | absent {e}
      (entry : h.entries[c.index]? = some e)
      (fresh : c.index ∉ a.seen)
      (order : ∀ p ∈ predecessors h e, p ∈ a.seen)
      (choice : c.disposition = .absent)
      (unknown : e.recorded = .unknown) :
      LegalAdvance h a c { a with seen := a.seen ++ [c.index] }

theorem available_sound {h seen i e} (ha : available h seen i e = true) :
    i ∉ seen ∧ (∀ p ∈ predecessors h e, p ∈ seen) := by
  simpa [available, List.all_eq_true] using ha

theorem advance_sound {h a c b} (ha : advance h a c = some b) :
    LegalAdvance h a c b := by
  cases he : h.entries[c.index]? with
  | none => simp [advance, he] at ha
  | some e =>
    by_cases av : available h a.seen c.index e = true
    · have ⟨fresh, order⟩ := available_sound av
      cases hc : c.disposition with
      | performed =>
        by_cases ok : e.recorded.matchesB (step h.rule e.decision.lower a.state e.operation) = true
        · simp [advance, he, av, hc, ok] at ha
          subst b
          exact .performed he fresh order hc (step_sound _ _ _ _)
            (matchesB_sound _ _ ok)
        · simp [advance, he, av, hc, ok] at ha
      | absent =>
        by_cases hu : e.recorded = .unknown
        · simp [advance, he, av, hc, hu] at ha
          subst b
          exact .absent he fresh order hc hu
        · simp [advance, he, av, hc, hu] at ha
    · simp [advance, he, av] at ha

def traverse (h : History) : Accumulator → List Choice → Option Accumulator
  | a, [] => some a
  | a, c :: cs => do
    let b ← advance h a c
    traverse h b cs

inductive LegalSchedule (h : History) : Accumulator → List Choice → Accumulator → Prop
  | nil (a) : LegalSchedule h a [] a
  | cons {a b d c cs} (hd : LegalAdvance h a c b) (tl : LegalSchedule h b cs d) :
      LegalSchedule h a (c :: cs) d

theorem traverse_sound {h a cs b} (hv : traverse h a cs = some b) :
    LegalSchedule h a cs b := by
  induction cs generalizing a with
  | nil => simp [traverse] at hv; subst b; exact .nil _
  | cons c cs ih =>
    simp only [traverse] at hv
    cases hc : advance h a c with
    | none => simp [hc] at hv
    | some m => exact .cons (advance_sound hc) (ih (by simpa [hc] using hv))

def complete (h : History) (a : Accumulator) : Bool :=
  (decide a.seen.Nodup && (List.range h.entries.length).all (fun i => a.seen.contains i) &&
    a.seen.all (fun i => i < h.entries.length)) &&
  h.final.matchesB a.state &&
  decide (h.finalEvents = none ∨ h.finalEvents = some a.events)

def witness (h : History) (a : Accumulator) : LeaseReplay.Witness :=
  ⟨1, h.rule, LeaseReplay.contractFor h.rule, h.initial, a.replay, a.state⟩

/-- The replay exported to F10 is checked again by its native exact-step
checker, as well as the history checker. -/
def checkWitness (h : History) (choices : List Choice) : Bool :=
  h.supported && choices.length == h.entries.length &&
  match traverse h (initialAcc h) choices with
  | none => false
  | some a => complete h a && LeaseReplay.accepts (witness h a)

theorem accepted_history_legal (h : History) (choices : List Choice)
    (ok : checkWitness h choices = true) :
    ∃ a, LegalSchedule h (initialAcc h) choices a ∧
      a.seen.Nodup ∧ (∀ i ∈ List.range h.entries.length, i ∈ a.seen) ∧
      (∀ i ∈ a.seen, i < h.entries.length) ∧ h.final.matches a.state ∧
      (h.finalEvents = none ∨ h.finalEvents = some a.events) ∧
      valid h.initial ∧ LeaseReplay.LegalTrace h.rule h.initial a.replay a.state := by
  simp only [checkWitness, Bool.and_eq_true] at ok
  cases ht : traverse h (initialAcc h) choices with
  | none => simp [ht] at ok
  | some a =>
    have hp := ok.2
    simp only [ht, Bool.and_eq_true, complete, decide_eq_true_eq] at hp
    obtain ⟨⟨⟨⟨⟨unique, includes⟩, range⟩, final⟩, events⟩, accepted⟩ := hp
    have coverage : ∀ i ∈ List.range h.entries.length, i ∈ a.seen := by
      simpa [List.all_eq_true] using includes
    have bounded : ∀ i ∈ a.seen, i < h.entries.length := by
      simpa [List.all_eq_true] using range
    have replay := LeaseReplay.accepted_witness_legal (witness h a) accepted
    exact ⟨a, traverse_sound ht, unique, coverage, bounded, readback_sound _ _ final, events, replay⟩

end Plasma.History
