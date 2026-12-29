import Spec.Blobs.Replay

/-! Independent synthetic expected outcomes; no calls to step/effect in
fixture construction. State fields and hidden disposition candidates explicit.
-/
namespace Plasma.Blobs.Fixtures
open Plasma Plasma.Blobs Plasma.Blobs.Replay

def bytes : Info := ⟨5,90⟩
def i : Intent := ⟨10,55,1,2,7,100,10,some bytes,"document","text/plain"⟩
def v : Verified := ⟨i,bytes⟩
def owner : Context := ⟨7,1,2,true,true,true,true,true⟩
def other : Context := ⟨8,1,2,true,true,true,true,true⟩
def deniedCtx : Context := {owner with upload := false}
def foreignCtx : Context := {owner with workspace := 9}
def parent : Parent := ⟨20,1,2,true⟩
def foreignParent : Parent := ⟨20,9,2,true⟩
def view : PublicAttachment := ⟨10,"document","text/plain",5⟩
def eLink : LinkEvent := ⟨10,1,20,true⟩
def eUnlink : LinkEvent := ⟨10,1,20,false⟩
def lease : Lease := ⟨1,60⟩
def fullProof : Verification := ⟨bytes,true,true⟩

def start : State := initial 55 [99] .absent 10 5
def pending : State := {start with slot := .pending i, reserved := [55,99]}
def verified : State := {pending with slot := .verifiedPending v,physical := .owned bytes}
def staged : State := {verified with slot := .staged v}
def linked : State := {staged with slot := .attached v parent,events := [eLink]}
def orphan : State := {linked with slot := .orphan v 15,events := [eLink,eUnlink]}
def rec (cmd : Command) (after : State) (reply : Reply := .ok) : Record := ⟨cmd,⟨after,reply⟩⟩
def reject (s : State) (cmd : Command) : Record := rec cmd s .denied
def hidden (s : State) (ctx : Context) (id : AttachmentId := 10) : Record :=
  rec (.openRead ctx id lease) s .notFound
def witness (s : State) (rs : List Record) : Witness :=
  ⟨1,contractC5,s,rs,(rs.getLast?.map (·.outcome.after)).getD s⟩

def alloc := rec (.allocate owner i) pending
def put := rec (.put bytes .committed) verified
def finalize := rec (.finalize owner .committed) staged (.view view)
def link := rec (.link owner parent .committed) linked
def unlink := rec (.unlink owner .committed) orphan
def uploadSteps := [alloc,put,finalize]
def attachSteps := uploadSteps ++ [link]
def openStageState : State := {staged with leases := [lease]}
def openStage := rec (.openRead owner 10 lease) openStageState (.opened view 1)
def openLinkedState : State := {linked with leases := [lease]}
def openLinked := rec (.openRead other 10 lease) openLinkedState (.opened view 1)
def closedLinked : State := {linked with retiredReadIds := [1]}
def closeLinked := rec (.closeRead 1) closedLinked
def orphanRead : State := {orphan with leases := [lease]}
def orphanReadAtGrace : State := {orphanRead with now := 15}
def orphanClosed : State := {orphan with now := 15,retiredReadIds := [1]}
def backup : State := {orphanClosed with backupActive := true}
def deleted : State := {orphanClosed with slot := .deleted i,physical := .absent}

def unknown : State := {pending with slot := .putUnknown i,physical := .owned bytes}
def unknownPut := rec (.put bytes .unknownStored) unknown .unknownCommit
def verifiedAfterUnknown := rec (.reconcile fullProof) verified
def uncertainFinalizeCommitted := rec (.finalize owner .unknownCommitted) staged .unknownCommit
def uncertainFinalizeRollback := rec (.finalize owner .unknownRolledBack) verified .unknownCommit
def uncertainLinkCommitted := rec (.link owner parent .unknownCommitted) linked .unknownCommit
def uncertainLinkRollback := rec (.link owner parent .unknownRolledBack) staged .unknownCommit

def foreignStart : State := {start with physical := .foreign bytes}
def foreignPending : State := {pending with physical := .foreign bytes}
def foreignUnknown : State := {foreignPending with slot := .putUnknown i}
def foreignAbandoned : State := {foreignPending with slot := .abandoned i}
def foreignAlloc := rec (.allocate owner i) foreignPending
def foreignPutUnknown := rec (.put bytes .unknownCollision) foreignUnknown .unknownCommit
def foreignPutCollision := rec (.put bytes .knownCollision) foreignAbandoned .collision
def foreignExpired : State := {foreignUnknown with now := 105}
def foreignAbandonedLate : State := {foreignAbandoned with now := 105}

def iMissing : Intent := {i with expected := none}
def pMissing : State := {pending with slot := .pending iMissing}
def unknownMissing : State := {unknown with slot := .putUnknown iMissing}
def orphanPendingState : State := {verified with slot := .orphan v 15}
def unknownDeleteRetained : State := {orphanClosed with slot := .deleteUnknown v 15}
def unknownDeleteRemoved : State := {unknownDeleteRetained with physical := .absent}
def expiredStaged : State := {staged with now := 100}
def expiredOrphan : State := {expiredStaged with slot := .orphan v 105}
def expiredOrphanEarly : State := {expiredOrphan with now := 104}
def expiredOrphanReady : State := {expiredOrphan with now := 105}
def expiredDeleted : State := {expiredOrphanReady with slot := .deleted i,physical := .absent}

def gcSetup := attachSteps ++ [openLinked,
  rec (.unlink owner .committed) orphanRead,
  rec (.advance 15) orphanReadAtGrace,
  reject orphanReadAtGrace (.collect .committed),
  rec (.closeRead 1) orphanClosed,
  rec .beginBackup backup,
  reject backup (.collect .committed),
  rec .endBackup orphanClosed]

def cases : List (String × String × Witness) :=
  [("authorized staged upload + owner read","accepted",witness start (uploadSteps ++ [openStage])),
   ("pending upload no read","accepted",witness start [alloc,hidden pending owner]),
   ("verified pending still no read","accepted",witness start [alloc,put,hidden verified owner]),
   ("staged nonowner hidden","accepted",witness start (uploadSteps ++ [hidden staged other])),
   ("staged foreign tenant hidden","accepted",witness start (uploadSteps ++ [hidden staged foreignCtx])),
   ("staged wrong attachment ID hidden","accepted",witness start (uploadSteps ++ [hidden staged owner 11])),
   ("authorized attachment linked and peer read","accepted",witness start (attachSteps ++ [openLinked])),
   ("attached message read permission required","accepted",witness start (attachSteps ++ [hidden linked {other with messageRead := false}])),
   ("attached not reassignable","accepted",witness start (attachSteps ++ [reject linked (.link owner {parent with id := 21} .committed)])),
   ("foreign parent link denied","accepted",witness start (uploadSteps ++ [reject staged (.link owner foreignParent .committed)])),
   ("wrong owner link denied","accepted",witness start (uploadSteps ++ [reject staged (.link other parent .committed)])),
   ("dead parent link denied","accepted",witness start (uploadSteps ++ [reject staged (.link owner {parent with live := false} .committed)])),
   ("link rollback preserves state and events","accepted",witness start (uploadSteps ++ [rec (.link owner parent .rolledBack) staged .unavailable])),
   ("uncertain link committed candidate","accepted",witness start (uploadSteps ++ [uncertainLinkCommitted])),
   ("uncertain link rolled-back candidate","accepted",witness start (uploadSteps ++ [uncertainLinkRollback])),
   ("revocation before SQL publication -> verified orphan","accepted",witness start [alloc,put,reject verified (.finalize deniedCtx .committed),rec .orphanPending orphanPendingState,hidden orphanPendingState owner]),
   ("unknown PUT exact full verify same key","accepted",witness start [alloc,unknownPut,hidden unknown owner,verifiedAfterUnknown,finalize]),
   ("unknown PUT forbids blind retries and new key","accepted",witness start [alloc,unknownPut,reject unknown (.put bytes .committed),reject unknown (.allocate owner {i with key := 56}),reject unknown .orphanPending,reject unknown (.collect .committed)]),
   ("metadata-only SHA cannot prove recovery","accepted",witness start [alloc,unknownPut,reject unknown (.reconcile {fullProof with fullHash := false})]),
   ("missing trusted ownership provenance","accepted",witness start [alloc,unknownPut,reject unknown (.reconcile {fullProof with ownedEvidence := false})]),
   ("mismatched full read digest","accepted",witness start [alloc,unknownPut,reject unknown (.reconcile {fullProof with info := {bytes with sha256 := 91}})]),
   ("unknown SQL committed retained staged","accepted",witness start [alloc,put,uncertainFinalizeCommitted,reject staged .orphanPending]),
   ("unknown SQL rolled back retains pending","accepted",witness start [alloc,put,uncertainFinalizeRollback,hidden verified owner]),
   ("known collision no delete even matching bytes","accepted",witness foreignStart [foreignAlloc,foreignPutCollision,reject foreignAbandoned (.collect .committed),reject foreignAbandoned (.allocate owner i)]),
   ("unknown collision full digest match still foreign","accepted",witness foreignStart [foreignAlloc,foreignPutUnknown,reject foreignUnknown (.reconcile fullProof),reject foreignUnknown (.collect .committed),rec (.advance 105) foreignExpired,rec .abandonUnknown foreignAbandonedLate]),
   ("unknown no stored bytes cannot verify","accepted",
      let miss := {pending with slot := .putUnknown i}
      witness start [alloc,rec (.put bytes .unknownAbsent) miss .unknownCommit,reject miss (.reconcile fullProof)]),
   ("missing durable expected digest cannot settle","accepted",witness start [rec (.allocate owner iMissing) pMissing,rec (.put bytes .unknownStored) unknownMissing .unknownCommit,reject unknownMissing (.reconcile fullProof)]),
   ("trusted staged expected info recovered then full verification","accepted",witness start [rec (.allocate owner iMissing) pMissing,rec (.put bytes .unknownStored) unknownMissing .unknownCommit,rec (.rememberExpected bytes) unknown,verifiedAfterUnknown,finalize]),
   ("live reference prevents GC","accepted",witness start (attachSteps ++ [reject linked (.collect .committed)])),
   ("unlink atomically orphan and no fresh read","accepted",witness start (attachSteps ++ [unlink,hidden orphan owner])),
   ("live read + backup pin defer collection","accepted",witness start (gcSetup ++ [rec (.collect .committed) deleted])),
   ("closed lease ID cannot reopen same handle","accepted",witness start (attachSteps ++ [openLinked,closeLinked,hidden closedLinked other])),
   ("uncertain delete retained and exact retry","accepted",witness start (gcSetup ++ [rec (.collect .unknownRetained) unknownDeleteRetained .unknownCommit,reject unknownDeleteRetained (.collect .committed),rec .reconcileDelete orphanClosed,rec (.collect .committed) deleted])),
   ("uncertain delete removed and exact reconciliation","accepted",witness start (gcSetup ++ [rec (.collect .unknownRemoved) unknownDeleteRemoved .unknownCommit,rec .reconcileDelete deleted])),
   ("expiry equality hides stage, grace required","accepted",witness start (uploadSteps ++ [rec (.advance 100) expiredStaged,hidden expiredStaged owner,rec .expireStage expiredOrphan,rec (.advance 104) expiredOrphanEarly,reject expiredOrphanEarly (.collect .committed),rec (.advance 105) expiredOrphanReady,rec (.collect .committed) expiredDeleted])),
   ("foreign keys in durable SQL inventory cannot allocate","accepted",
      let before := {start with reserved := [55,99]}
      witness before [reject before (.allocate owner i)]),
   ("oversize PUT denied","accepted",witness start [alloc,reject pending (.put {bytes with size := 11} .committed)]),
   ("forged visible pending read","rejected",witness start [alloc,rec (.openRead owner 10 lease) {pending with leases := [lease]} (.opened view 1)]),
   ("forged link without verified bytes","rejected",witness start [alloc,rec (.link owner parent .committed) linked]),
   ("forged unowned collision deletion","rejected",witness foreignStart [foreignAlloc,foreignPutUnknown,rec (.collect .committed) {foreignUnknown with physical := .absent}]),
   ("forged expected info from metadata alone","rejected",witness start [alloc,unknownPut,rec (.reconcile {fullProof with fullHash := false}) verified]),
   ("forged new key after unknown PUT","rejected",witness start [alloc,unknownPut,rec (.allocate owner {i with key := 56}) {pending with reserved := [56,55,99]}]),
   ("cross tenant linked mutant","rejected",witness start (uploadSteps ++ [rec (.link owner foreignParent .committed) {linked with slot := .attached v foreignParent}])),
   ("link lost event mutant","rejected",witness start (uploadSteps ++ [rec (.link owner parent .committed) {linked with events := []}])),
   ("rollback incorrectly causes link","rejected",witness start (uploadSteps ++ [rec (.link owner parent .rolledBack) linked .unavailable])),
   ("unknown SQL outcome wrongly assumed rollback","rejected",witness start [alloc,put,rec (.finalize owner .unknownCommitted) verified .unknownCommit]),
   ("GC while still referenced","rejected",witness start (attachSteps ++ [rec (.collect .committed) {linked with physical := .absent}])),
   ("GC despite active lease","rejected",witness start (attachSteps ++ [openLinked,rec (.unlink owner .committed) orphanRead,rec (.advance 15) orphanReadAtGrace,rec (.collect .committed) {orphanReadAtGrace with physical := .absent}])),
   ("GC despite backup pin","rejected",witness start ((gcSetup.take (gcSetup.length - 2)) ++ [rec (.collect .committed) {backup with physical := .absent}])),
   ("GC before grace","rejected",witness start (uploadSteps ++ [rec (.advance 100) expiredStaged,rec .expireStage expiredOrphan,rec (.collect .committed) {expiredOrphan with physical := .absent}])),
   ("reject everything violates enabled upload","rejected",witness start [reject start (.allocate owner i)]),
   ("wrong C5 contract","contract_mismatch",{witness start [alloc] with contractC5Sha256 := "wrong"}),
   ("wrong witness version","unsupported_version",{witness start [alloc] with version := 2})]

theorem reachable_link : accepts (witness start attachSteps) = true := by decide
theorem reachable_unknown_recovery : accepts (witness start [alloc,unknownPut,verifiedAfterUnknown,finalize]) = true := by decide
theorem reachable_guarded_gc : accepts (witness start (gcSetup ++ [rec (.collect .committed) deleted])) = true := by decide
theorem collision_mutant_rejected :
    accepts (witness foreignStart [foreignAlloc,foreignPutUnknown,rec (.collect .committed) {foreignUnknown with physical := .absent}]) = false := by decide
theorem link_event_mutant_rejected :
    accepts (witness start (uploadSteps ++ [rec (.link owner parent .committed) {linked with events := []}])) = false := by decide
theorem pending_private :
    step pending (.openRead owner 10 lease) = ⟨pending,.notFound⟩ := by decide
theorem staged_owner_exception :
    (step staged (.openRead owner 10 lease)).reply = .opened view 1 := by decide

end Plasma.Blobs.Fixtures

def main : IO Unit := do
  for (name,expected,w) in Plasma.Blobs.Fixtures.cases do
    IO.println (Lean.Json.mkObj [("name", Lean.toJson name),("expected", Lean.toJson expected),
      ("witness", Lean.toJson w)]).compress
