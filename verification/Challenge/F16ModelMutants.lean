import Spec.LeaseReplay
import Spec.Commit

/-! Isolated single-defect executable model variants. They do not replace the
oracle, modify production code, or assert mutant relations to be legal.
Each counterexample uses explicit independent expected observations. -/
namespace Plasma.Challenge
open Plasma.Leases

def a : Caller := ⟨701,51,9⟩
def b : Caller := ⟨702,52,10⟩
def c : Claim := ⟨51,1,809,43000⟩
def c2 : Claim := ⟨51,2,809,85000⟩
def held : State := ⟨83,97,.claimed,1,some c,none,[a,b],[b],[b],1000⟩
def reclaimed : State := {held with epoch := 2, claim := some c2, lastWall := 43000}
def revoked : State := {held with workers := [b],lastWall := 1600}
def proof1 : Proof := ⟨1,809⟩
def expectedDenied (s : State) (why : Denied := .claimLost) : Result := ⟨s,.denied why,[]⟩
def expectedComplete (s : State) (n : Nat) : Result :=
  ⟨{s with status := .completed,claim := none,lastWall := n},.accepted .completed,[.taskCompleted]⟩

inductive Defect | inclusiveDeadline | ignoreGeneration | ignoreToken | ignoreAuthority | dropExpiry
deriving DecidableEq

/-- Only one guard/output differs at a time; all other guards remain in step. -/
def mutant (defect : Defect) (sample : Nat) (s : State) (op : Operation) : Result :=
  let now := decisionTime s sample
  match defect, s.claim, op with
  | .inclusiveDeadline, some claim, .work caller p action =>
      if now = claim.«until» ∧ (caller.actor = claim.actor) ∧ (p.epoch = claim.epoch) ∧
        (p.token = claim.token) ∧ (step .reset (now-1) s op).observation =
          .accepted .completed ∧ action = .complete
      then expectedComplete s now else step .reset sample s op
  | .ignoreGeneration, some claim, .work caller p action =>
      step .reset sample s (.work caller {p with epoch := claim.epoch} action)
  | .ignoreToken, some claim, .work caller p action =>
      step .reset sample s (.work caller {p with token := claim.token} action)
  | .ignoreAuthority, some _, .work caller p action =>
      let r := step .reset sample {s with workers := caller :: s.workers} (.work caller p action)
      {r with after := {r.after with workers := s.workers}}
  | .dropExpiry, some _, .claim _ _ _ =>
      let r := step .reset sample s op
      {r with events := r.events.filter (· != .taskExpired)}
  | _, _, _ => step .reset sample s op

def exactBoundary := Operation.work a proof1 .complete
def staleGeneration := Operation.work a proof1 .complete
def wrongToken := Operation.work a ⟨1,810⟩ .complete
def revokeProof := Operation.work a proof1 .complete
def reclaim := Operation.claim a 809 42000
def expectedReclaim : Result := ⟨reclaimed,.accepted (.acquired c2),[.taskExpired,.taskClaimed]⟩

theorem killsInclusive :
  step .reset 43000 held exactBoundary = expectedDenied held ∧
  mutant .inclusiveDeadline 43000 held exactBoundary ≠ expectedDenied held := by decide
theorem killsGeneration :
  step .reset 43001 reclaimed staleGeneration = expectedDenied reclaimed ∧
  mutant .ignoreGeneration 43001 reclaimed staleGeneration ≠ expectedDenied reclaimed := by decide
theorem killsActorOnly :
  step .reset 2000 held wrongToken = expectedDenied held ∧
  mutant .ignoreToken 2000 held wrongToken ≠ expectedDenied held := by decide
theorem killsAuthority :
  step .reset 1700 revoked revokeProof = expectedDenied revoked .forbidden ∧
  mutant .ignoreAuthority 1700 revoked revokeProof ≠ expectedDenied revoked .forbidden := by decide
theorem killsMissingExpiry :
  step .reset 43000 held reclaim = expectedReclaim ∧
  mutant .dropExpiry 43000 held reclaim ≠ expectedReclaim := by decide

open Plasma.Commit in
def transactionDefect (ws : WorkspaceId) (omitEvent : Bool) (ackAsSuccess : Bool)
    (s : Plasma.Commit.State Nat Nat) : Plasma.Commit.State Nat Nat × Reply Nat Nat :=
  let (after, reply) := Plasma.Commit.step ws s (.commit false)
  let after := if omitEvent then {after with durable := {after.durable with events := s.durable.events}} else after
  (after, if ackAsSuccess then .committed else reply)

def precommit : Plasma.Commit.State Nat Nat :=
  ⟨true,⟨13,61,[],[],0⟩,some ⟨19,67,[],[⟨97,.taskCreated,1⟩]⟩,[]⟩
def expectedDurable : Plasma.Commit.Snapshot Nat Nat :=
  ⟨19,67,[],[⟨83,1,97,.taskCreated,1⟩],1⟩
theorem killsPartialCommit :
  (Plasma.Commit.step 83 precommit (.commit false)).1.durable = expectedDurable ∧
  (transactionDefect 83 true false precommit).1.durable ≠ expectedDurable := by decide
theorem killsAckMutation :
  (Plasma.Commit.step 83 precommit (.commit false)).2 = .unknownCommit ∧
  (transactionDefect 83 false true precommit).2 ≠ .unknownCommit := by decide

#print axioms killsInclusive
#print axioms killsGeneration
#print axioms killsActorOnly
#print axioms killsAuthority
#print axioms killsMissingExpiry
#print axioms killsPartialCommit
#print axioms killsAckMutation
end Plasma.Challenge
