import Spec.LeaseReplay

/-! Initial F15 finite exploration, model-only. Choosing an explicit fixed
alphabet avoids hiding omitted branches behind a random seed. These checks are
independently written local transition properties, not the executable step
itself and not an implementation mutation test. -/
namespace Plasma.LeaseExplore
open Plasma.Leases Plasma.LeaseReplay

structure TimedOp where
  sample : LogicalTime
  operation : Operation
  deriving Repr, Lean.ToJson, Lean.FromJson

def alice : Caller := ⟨7, 1, 0⟩
def bob : Caller := ⟨8, 2, 0⟩
def initial : State :=
  ⟨1, 1, .ready, 0, none, none, [alice, bob], [alice], [alice], 0⟩

/-- Fixed native-millisecond samples; bounds and exact alphabet are emitted by
the executable. All words up to depth four in this alphabet are explored. -/
def alphabet : List TimedOp :=
  [⟨100000, .claim alice 11 30000⟩,
   ⟨100000, .claim bob 22 30000⟩,
   ⟨129999, .claim bob 22 30000⟩,
   ⟨129999, .work alice ⟨1, 11⟩ (.renew 30000)⟩,
   ⟨130000, .work alice ⟨1, 11⟩ .complete⟩,
   ⟨130000, .claim alice 12 30000⟩,
   ⟨130000, .claim bob 22 30000⟩,
   ⟨130000, .expire 1⟩,
   ⟨130001, .work alice ⟨1, 11⟩ .complete⟩,
   ⟨130001, .work alice ⟨2, 12⟩ .complete⟩,
   ⟨130001, .work bob ⟨2, 22⟩ (.renew 30000)⟩,
   ⟨129999, .revoke alice⟩,
   ⟨130000, .deleteRoot alice⟩]

/-- Independently checked local obligations. Actual Step may additionally
enforce many restrictions not covered by this finite check. -/
def checkTransition (s : State) (timed : TimedOp) (r : Result) : Bool :=
  let now := max s.lastWall timed.sample
  validInitial r.after &&
  (s.epoch ≤ r.after.epoch) &&
  (s.lastWall ≤ r.after.lastWall) &&
  match r.observation with
  | .denied _ => decide (r.after = s ∧ r.events = [])
  | .accepted accepted =>
    match accepted with
    | .acquired c =>
      r.after.epoch == s.epoch + 1 &&
      c.epoch == r.after.epoch &&
      now < c.«until» &&
      (r.after.claim == some c) &&
      (match s.claim with
       | none => s.status == .ready && r.events == [.taskClaimed]
       | some old => old.«until» ≤ now && r.events == [.taskExpired, .taskClaimed])
    | .recovered c =>
      r.after.epoch == s.epoch && r.after.claim == s.claim &&
      s.claim == some c && now < c.«until» && r.events.isEmpty
    | .renewed deadline =>
      match s.claim, timed.operation with
      | some old, .work caller proof (.renew _) =>
        caller.actor == old.actor && proof.epoch == old.epoch && proof.token == old.token &&
        now < old.«until» && old.«until» ≤ deadline &&
        r.after.epoch == s.epoch &&
        (if deadline == old.«until» then r.events.isEmpty else r.events == [.taskRenewed])
      | _, _ => false
    | .released | .completed | .failed | .blocked =>
      match s.claim, timed.operation with
      | some old, .work caller proof _ =>
        caller.actor == old.actor && proof.epoch == old.epoch && proof.token == old.token &&
        now < old.«until» && r.after.claim.isNone && r.after.epoch == s.epoch
      | _, _ => false
    | .expired =>
      match s.claim, timed.operation with
      | some old, .expire e =>
        e == old.epoch && old.«until» ≤ now && r.after.claim.isNone && r.events == [.taskExpired]
      | _, _ => false
    | .deleted => r.after.status == .deleted && r.after.claim.isNone
    | .canceled => r.after.status == .canceled && r.after.claim.isNone
    | .revoked => r.events.isEmpty

structure Exploration where
  transitions : Nat := 0
  accepted : Nat := 0
  denied : Nat := 0
  leaves : Nat := 0
  firstFailure : Option (List TimedOp) := none
  deriving Repr, Lean.ToJson

def combine (a b : Exploration) : Exploration :=
  ⟨a.transitions + b.transitions, a.accepted + b.accepted, a.denied + b.denied,
   a.leaves + b.leaves, a.firstFailure.orElse (fun _ => b.firstFailure)⟩

def explore (depth : Nat) (s : State) (revPrefix : List TimedOp) : Exploration :=
  match depth with
  | 0 => { leaves := 1 }
  | n + 1 =>
    alphabet.foldl (fun acc op =>
      let r := step .nonShortening op.sample s op.operation
      let pre := op :: revPrefix
      let good := checkTransition s op r
      let denied := match r.observation with | .denied _ => true | _ => false
      let current : Exploration :=
        ⟨1, if denied then 0 else 1, if denied then 1 else 0, 0,
          if good then none else some pre.reverse⟩
      combine acc (combine current (explore n r.after pre))) {}

end Plasma.LeaseExplore
