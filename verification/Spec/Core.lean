import Lean

/-! Shared symbolic identifiers and observables. This module is independent
of implementation, SQL, transport, cryptography and provider clocks. Natural
numbers are symbolic, not a claim about concrete counter width. -/
namespace Plasma

abbrev WorkspaceId := Nat
abbrev ActorId := Nat
abbrev PrincipalId := Nat
abbrev TaskId := Nat
abbrev MessageId := Nat
abbrev ChannelId := Nat
abbrev LogicalTime := Nat
abbrev Epoch := Nat
abbrev TokenId := Nat
abbrev LogPosition := Nat

structure Caller where
  principal : PrincipalId
  actor : ActorId
  authEpoch : Epoch
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Claim where
  actor : ActorId
  epoch : Epoch
  token : TokenId
  «until» : LogicalTime
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive TaskStatus
  | waiting | ready | claimed | blocked | completed | failed | canceled | deleted
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-! Expiration is an abstract logical effect required by C2, not a claim
that pinned C8 has a wire event name. Root deletion is likewise abstract.
The wire mapping must be reviewed before a trace can claim C8 coverage. -/
inductive EventKind
  | taskCreated | taskReady | taskClaimed | taskRenewed | taskReleased
  | taskCompleted | taskFailed | taskCanceled | taskExpired | rootDeleted
  | taskBlocked | taskUnblocked | taskReopened | taskAssigned
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure LogicalEvent where
  workspace : WorkspaceId
  position : LogPosition
  task : TaskId
  kind : EventKind
  version : Nat
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure PublicClaim where
  actor : ActorId
  «until» : LogicalTime
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def Claim.publicView (claim : Claim) : PublicClaim :=
  ⟨claim.actor, claim.«until»⟩

/-- Neither the symbolic proof nor epoch is in C2's public claim projection.
Task epoch remains a separate public field on the containing task view. -/
theorem public_claim_token_independent (claim : Claim) (replacement : TokenId) :
    ({ claim with token := replacement } : Claim).publicView = claim.publicView :=
  rfl

structure Membership where
  workspace : WorkspaceId
  principal : PrincipalId
  actor : ActorId
  epoch : Epoch
  active : Bool
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure IdempotencyKey where
  workspace : WorkspaceId
  actor : ActorId
  operation : String
  key : String
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Receipt where
  key : IdempotencyKey
  normalizedRequest : String
  resultRef : Nat
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- Authoritative time is an explicit input under the write lock (C4).
This is only the logical max operation, not a proof of clock sampling. -/
def nextClock (last sample : LogicalTime) : LogicalTime :=
  max last sample

theorem clock_monotone (last sample : LogicalTime) :
    last ≤ nextClock last sample :=
  Nat.le_max_left _ _

theorem clock_sample_floor (last sample : LogicalTime) :
    sample ≤ nextClock last sample :=
  Nat.le_max_right _ _

end Plasma
