import Spec.Commit

/-! Independently hand-authored durable snapshots; input legality and the
physical disposition of a dropped response are not inferred by this checker. -/
namespace Plasma.Challenge
open Plasma.Commit

def base : State Nat Nat := initial 13 61
def receipt : Receipt := ⟨⟨83,51,"post","held-out"⟩,"msg=independent",97⟩
def proposal : Proposal Nat Nat := ⟨19,67,[receipt],[⟨97,.taskCreated,1⟩,⟨97,.taskReady,2⟩]⟩
def committedSnapshot : Snapshot Nat Nat :=
  ⟨19,67,[receipt],[⟨83,1,97,.taskCreated,1⟩,⟨83,2,97,.taskReady,2⟩],2⟩
def prepared : Record Nat Nat := ⟨.prepare proposal,.internal,some ⟨13,61,[],[],0⟩⟩
def dropped : Record Nat Nat := ⟨.commit false,.unknownCommit,some committedSnapshot⟩
def rolled : Record Nat Nat := ⟨.rollback false,.unknownCommit,some ⟨13,61,[],[],0⟩⟩
def crash : Record Nat Nat := ⟨.crash,.unknownCommit,none⟩
def reopen : Record Nat Nat := ⟨.reopen,.internal,none⟩
def committedRead : Record Nat Nat := ⟨.read,.readback committedSnapshot,some committedSnapshot⟩
def rolledRead : Record Nat Nat := ⟨.read,.readback ⟨13,61,[],[],0⟩,some ⟨13,61,[],[],0⟩⟩
def accepts (rs : List (Record Nat Nat)) : Bool := (replay 83 base rs).isSome
-- Explicit concrete controls with distinct durable results, identical unknown ack.
theorem unknownCommitPersists : accepts [prepared,dropped,crash,reopen,committedRead] = true := by decide
theorem unknownRollbackAbsent : accepts [prepared,rolled,crash,reopen,rolledRead] = true := by decide
theorem crashPendingAbsent : accepts [prepared,crash,reopen,rolledRead] = true := by decide
theorem synchronousCommit : accepts [prepared,{dropped with command := .commit true, observed := .committed},committedRead] = true := by decide
-- Single-component observation mutants: state-only, projection-only, receipt-only,
-- visibility gap, ordering, workspace, and falsely definitive client response.
theorem rejectMissingEvents : accepts [prepared,{dropped with durableReadback := some {committedSnapshot with events := []}}] = false := by decide
theorem rejectMissingReceipts : accepts [prepared,{dropped with durableReadback := some {committedSnapshot with receipts := []}}] = false := by decide
theorem rejectOldProjection : accepts [prepared,{dropped with durableReadback := some {committedSnapshot with projection := 61}}] = false := by decide
theorem rejectOldDomain : accepts [prepared,{dropped with durableReadback := some {committedSnapshot with domain := 13}}] = false := by decide
theorem rejectSkippedHead : accepts [prepared,{dropped with durableReadback := some {committedSnapshot with head := 3}}] = false := by decide
theorem rejectReorderedEvents : accepts [prepared,{dropped with durableReadback := some {committedSnapshot with events := committedSnapshot.events.reverse}}] = false := by decide
theorem rejectWrongWorkspace : accepts [prepared,{dropped with durableReadback := some {committedSnapshot with events := [⟨82,1,97,.taskCreated,1⟩,⟨83,2,97,.taskReady,2⟩]}}] = false := by decide
theorem rejectGhostReceiptAfterRollback : accepts [prepared,{rolled with durableReadback := some ⟨13,61,[receipt],[],0⟩}] = false := by decide
theorem rejectUnknownAsDefiniteSuccess : accepts [prepared,{dropped with observed := .committed}] = false := by decide
theorem rejectUnknownAsDefiniteAbort : accepts [prepared,{dropped with observed := .aborted}] = false := by decide
theorem rejectCommitDisappearsAfterRestart : accepts [prepared,dropped,crash,reopen,rolledRead] = false := by decide
theorem rejectRollbackAppearsAfterRestart : accepts [prepared,rolled,crash,reopen,committedRead] = false := by decide
-- Scope controls: no readback means either disposition can explain unknown.
theorem noReadbackAmbiguous :
  accepts [prepared,{dropped with durableReadback := none}] = true ∧
  accepts [prepared,{rolled with durableReadback := none}] = true := by decide
-- Scope: F5 transaction envelope does not enforce proposal legality/idempotency.
theorem duplicateProposalAccepted :
  accepts [prepared,dropped,{prepared with durableReadback := none},{dropped with durableReadback := none}] = true := by decide

#print axioms unknownCommitPersists
#print axioms unknownRollbackAbsent
#print axioms crashPendingAbsent
#print axioms synchronousCommit
#print axioms rejectMissingEvents
#print axioms rejectMissingReceipts
#print axioms rejectOldProjection
#print axioms rejectOldDomain
#print axioms rejectSkippedHead
#print axioms rejectReorderedEvents
#print axioms rejectWrongWorkspace
#print axioms rejectGhostReceiptAfterRollback
#print axioms rejectUnknownAsDefiniteSuccess
#print axioms rejectUnknownAsDefiniteAbort
#print axioms rejectCommitDisappearsAfterRestart
#print axioms rejectRollbackAppearsAfterRestart
#print axioms noReadbackAmbiguous
#print axioms duplicateProposalAccepted
end Plasma.Challenge
