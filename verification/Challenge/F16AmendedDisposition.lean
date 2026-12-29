import Spec.Leases.SealedExpiry

/-! Independent concrete cases for unknown commit and malformed requests, excluded
from the exact known-commit F16AmendedReplay checker. -/
namespace Plasma.Challenge.Amended
open Plasma.Leases
open Plasma.Leases.SealedExpiry

def holder : Caller := ⟨703,53,11⟩
def outsider : Caller := ⟨704,54,12⟩
def current : Claim := ⟨53,7,811,77000⟩
def beforeSeal : State := ⟨88,99,.claimed,7,some current,none,[holder,outsider],[],[],35000⟩
def afterSeal : State := {beforeSeal with status := .ready, claim := none,lastWall := 77000}
def wrongEpoch : Request := ⟨.work holder ⟨6,811⟩ .complete,true⟩
def wrongActor : Request := ⟨.work outsider ⟨7,811⟩ .complete,true⟩
def wrongToken : Request := ⟨.work holder ⟨7,812⟩ .complete,true⟩
def exact : Request := ⟨.work holder ⟨7,811⟩ .complete,true⟩
def invalidRenew : Request := ⟨.work holder ⟨7,811⟩ (.renew 29999),true⟩
def good (d : ExpiryDisposition) : Outcome := SealedExpiry.step .nonShortening 77000 beforeSeal exact d

theorem commitSeal : good .committed =
  ⟨afterSeal,.definite (.denied .claimLost),[.taskExpired]⟩ := by decide
theorem rollbackNotDefinite : good .rolledBack = ⟨beforeSeal,.unavailable,[]⟩ := by decide
theorem unknownCommitRealEffect : good .unknownCommitted =
  ⟨afterSeal,.commitUnknown,[.taskExpired]⟩ := by decide
theorem unknownRollbackNoEffect : good .unknownRolledBack =
  ⟨beforeSeal,.commitUnknown,[]⟩ := by decide
theorem unknownPublicAmbiguous :
  (good .unknownCommitted).observation = (good .unknownRolledBack).observation ∧
  (good .unknownCommitted).after ≠ (good .unknownRolledBack).after := by decide
theorem rollbackThenBackwardsWork :
  SealedExpiry.step .nonShortening 76999 (good .rolledBack).after exact .committed =
    ⟨{beforeSeal with status := .completed,claim := none,lastWall := 76999},
      .definite (.accepted .completed),[.taskCompleted]⟩ := by decide
theorem committedThenBackwardsNoWork :
  SealedExpiry.step .nonShortening 76999 (good .unknownCommitted).after exact .committed =
    ⟨afterSeal,.definite (.denied .claimLost),[]⟩ := by decide
theorem malformedNoSeal :
  SealedExpiry.step .nonShortening 77000 beforeSeal {exact with syntaxValid := false} .committed =
    ⟨beforeSeal,.invalidRequest,[]⟩ := by decide
theorem wrongEpochNoSeal :
  SealedExpiry.step .nonShortening 77000 beforeSeal wrongEpoch .committed =
    ⟨beforeSeal,.definite (.denied .claimLost),[]⟩ := by decide
theorem wrongActorNoSeal :
  SealedExpiry.step .nonShortening 77000 beforeSeal wrongActor .committed =
    ⟨beforeSeal,.definite (.denied .claimLost),[]⟩ := by decide
theorem wrongTokenNoSeal :
  SealedExpiry.step .nonShortening 77000 beforeSeal wrongToken .committed =
    ⟨beforeSeal,.definite (.denied .claimLost),[]⟩ := by decide
theorem invalidRenewNoSeal :
  SealedExpiry.step .nonShortening 77000 beforeSeal invalidRenew .committed =
    ⟨beforeSeal,.definite (.denied .invalidLease),[]⟩ := by decide
theorem revokedNoSeal :
  SealedExpiry.step .nonShortening 77000 {beforeSeal with workers := [outsider]} exact .committed =
    ⟨{beforeSeal with workers := [outsider]},.definite (.denied .forbidden),[]⟩ := by decide
#print axioms commitSeal
#print axioms rollbackNotDefinite
#print axioms unknownCommitRealEffect
#print axioms unknownRollbackNoEffect
#print axioms unknownPublicAmbiguous
#print axioms rollbackThenBackwardsWork
#print axioms committedThenBackwardsNoWork
#print axioms malformedNoSeal
#print axioms wrongEpochNoSeal
#print axioms wrongActorNoSeal
#print axioms wrongTokenNoSeal
#print axioms invalidRenewNoSeal
#print axioms revokedNoSeal
end Plasma.Challenge.Amended
