import Spec.Delivery

namespace Plasma.Delivery.Examples

def filt : Filter := ⟨some [1],none,none⟩
def binding : Binding := ⟨⟨11,1,7,9,13,filt⟩,4⟩
def policy : Policy := ⟨true,[21],[1,2]⟩
def current : Current := ⟨true,binding,policy⟩
def cursor0 : Cursor := ⟨100,true,binding,0,500⟩

def hidden : Event := ⟨33,7,some 22,none,9,1,1,10,1⟩
def filtered : Event := ⟨34,7,some 21,none,9,2,1,11,1⟩
def visible1 : Event := ⟨35,7,some 21,none,9,1,1,12,1⟩
def foreign : Event := ⟨36,8,some 21,none,9,1,1,13,1⟩
def visible2 : Event := ⟨37,7,some 21,some 9,9,1,1,14,1⟩
def otherRecipient : Event := ⟨38,7,some 21,some 99,9,1,1,15,1⟩
def log : Log := [hidden,filtered,visible1,foreign,visible2,otherRecipient]
def start : State := init current cursor0 0 1

theorem start_valid : Valid log start := init_valid _ _ _ _ _ (by decide) (by decide)
theorem start_ordered : QueueOrdered start := by simp [start,init,QueueOrdered]
theorem valid_open : openSession log current cursor0 0 100 1 = .ok start := rfl

def hiddenScanned := scanPage log start current 2
theorem hidden_empty_checkpoint :
    hiddenScanned.scanned = 2 ∧ hiddenScanned.queue = [] ∧
    (checkpoint hiddenScanned current 101 true).frame = some (.checkpoint 101) := by decide

def acknowledgedFirst := (acknowledge (checkpoint hiddenScanned current 101 true).after 101 true).after
theorem acknowledged_filtered_only : acknowledgedFirst.acknowledged = 2 ∧ acknowledgedFirst.sent = [] := by decide
theorem unissued_token_no_advance : (acknowledge acknowledgedFirst 999 true).after = acknowledgedFirst := by decide
theorem unprocessed_token_no_advance :
    (acknowledge (checkpoint hiddenScanned current 101 true).after 101 false).after.acknowledged = 0 := by decide

def queuedFirst := scanPage log acknowledgedFirst current 3
theorem cap_stops_before_visible :
    queuedFirst.scanned = 4 ∧ queuedFirst.queue = [⟨3,visible1⟩] ∧
    scanOne log queuedFirst current = quiet queuedFirst := by decide
theorem queued_no_checkpoint :
    checkpoint queuedFirst current 102 true = quiet queuedFirst := by decide
theorem queue_zero_never_consumes_visible :
    (scanPage log (init current cursor0 0 0) current 6).scanned = 2 := by decide

def sentFirst := (emitOne queuedFirst current true).after
theorem first_frame_exact :
    (emitOne queuedFirst current true).frame = some (.event (publicEvent visible1)) ∧
    sentFirst.sent = [3] ∧ sentFirst.queue = [] := by decide
def ack4 := (acknowledge (checkpoint sentFirst current 102 true).after 102 true).after
def secondQueued := scanPage log ack4 current 6
def bothSent := (emitOne secondQueued current true).after
def ackAll := (acknowledge (checkpoint bothSent current 103 true).after 103 true).after
theorem both_visible_sent_in_order :
    ackAll.scanned = 6 ∧ ackAll.acknowledged = 6 ∧ ackAll.sent = [3,5] := by decide
theorem checkpoint_token_reuse_denied :
    checkpoint bothSent current 101 true = quiet bothSent := by decide

def revoked : Current := {current with authenticated := false}
def newScope : Current := {current with binding := {binding with epoch:=5}}
def noChannel : Current := {current with policy := {policy with visibleChannels:=[]}}
theorem revoked_queued_no_leak :
    (emitOne queuedFirst revoked true).frame = some (.terminated .permissionDenied) ∧
    (emitOne queuedFirst revoked true).after.queue = [] ∧
    (emitOne queuedFirst revoked true).after.acknowledged = 2 := by decide
theorem epoch_changed_no_leak :
    (emitOne queuedFirst newScope true).frame = some (.terminated .scopeChanged) ∧
    (emitOne queuedFirst newScope true).after.queue = [] := by decide
theorem visibility_changed_no_leak :
    (emitOne queuedFirst noChannel true).frame = some (.terminated .scopeChanged) := by decide
theorem transport_failure_no_sent :
    (emitOne queuedFirst current false).after.sent = [] ∧
    (emitOne queuedFirst current false).after.scanned = 2 := by decide
theorem checkpoint_write_failure_no_advance :
    (checkpoint sentFirst current 102 false).after.issued = 2 ∧
    (checkpoint sentFirst current 102 false).frame = some (.terminated .disconnected) := by decide

def disconnected := closed sentFirst
def c2 : Cursor := {cursor0 with token:=101,position:=2}
def reconnected := (resume log disconnected current c2 100).after
def resent := (emitOne (scanPage log reconnected current 1) current true).after
theorem reconnect_duplicates_and_no_skip :
    reconnected.online = true ∧ reconnected.scanned = 2 ∧ resent.sent = [3,3] := by decide
theorem wrong_resume_token_denied :
    (resume log disconnected current {c2 with token:=999} 100).frame = some (.terminated .cursorInvalid) := by decide

theorem retention_overtake_closes :
    (prune log disconnected 3).frame = some (.terminated .cursorExpired) ∧
    (prune log disconnected 3).after.acknowledged = 2 := by decide
theorem retention_floor_equal_valid : validateCursor current c2 2 6 100 = none := by decide
theorem retention_floor_minus_one_expired :
    validateCursor current c2 3 6 100 = some .cursorExpired := by decide
theorem expiry_equality_invalid : validateCursor current c2 0 6 500 = some .cursorExpired := by decide
theorem ahead_head_invalid :
    validateCursor current {c2 with position:=7} 0 6 100 = some .cursorInvalid := by decide
theorem wrong_filter_invalid :
    validateCursor current {c2 with binding:={binding with core:={binding.core with filter:={filt with kinds:=some [2]}}}} 0 6 100 =
      some .cursorInvalid := by decide
theorem wrong_workspace_invalid :
    validateCursor current {c2 with binding:={binding with core:={binding.core with workspace:=8}}} 0 6 100 =
      some .cursorInvalid := by decide
theorem wrong_principal_invalid :
    validateCursor current {c2 with binding:={binding with core:={binding.core with principal:=99}}} 0 6 100 =
      some .cursorInvalid := by decide
theorem wrong_scope_invalid :
    validateCursor current {c2 with binding:={binding with core:={binding.core with scopeId:=14}}} 0 6 100 =
      some .cursorInvalid := by decide
theorem wrong_namespace_invalid :
    validateCursor current {c2 with binding:={binding with core:={binding.core with namespaceId:=12}}} 0 6 100 =
      some .cursorInvalid := by decide
theorem forged_cursor_invalid :
    validateCursor current {c2 with authentic:=false} 0 6 100 = some .cursorInvalid := by decide
theorem old_epoch_scope_changed :
    validateCursor newScope c2 0 6 100 = some .scopeChanged := by decide
theorem heartbeat_cannot_advance :
    (heartbeat queuedFirst current true).frame = some .heartbeat ∧
    (heartbeat queuedFirst current true).after = queuedFirst := by decide

/-- Crucial negative model mutation: advancing an acknowledged cursor across
a still queued visible event without transport would contradict the invariant. -/
theorem skipped_queue_invalid :
    ¬ Valid log {queuedFirst with acknowledged:=4,issued:=4} := by
  intro hv
  have sent := acknowledged_no_skip hv (pos:=3) (e:=visible1)
    (by decide) (by decide) (by decide) (by decide)
  exact (by decide : ¬ (3 ∈ ({queuedFirst with acknowledged:=4,issued:=4} : State).sent)) sent

/-- Real event id remains stable on replay. -/
theorem repeated_id_stable :
    (emitOne queuedFirst current true).frame =
    (emitOne (scanPage log reconnected current 1) current true).frame := by decide

end Plasma.Delivery.Examples
