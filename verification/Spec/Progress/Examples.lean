import Spec.Progress
import Spec.Delivery.Examples

namespace Plasma.Progress.Examples
open Plasma.Delivery Plasma.Delivery.Examples

def one : Log := [visible1]
def begin : State := init current cursor0 0 1
def examined : State := (scanOne one begin current).after
def sent : State := (emitOne examined current true).after
def issued : State := (checkpoint sent current 101 true).after
def persisted : State := (acknowledge issued 101 true).after

/-- One actual idle tick, then the four productive F6 operations. -/
def schedule : Nat → State
  | 0 | 1 => begin
  | 2 => examined
  | 3 => sent
  | 4 => issued
  | _ => persisted

theorem initial_valid : Valid one begin := init_valid _ _ _ _ _ (by decide) (by decide)
theorem begin_ready : Ready begin current := by decide
theorem examined_ready : Ready examined current := by decide
theorem sent_ready : Ready sent current := by decide
theorem issued_ready : Ready issued current := by decide

theorem scan_choice : Productive one current begin (.scan current) :=
  .scan begin_ready (by decide) (by decide) (by decide)
theorem emit_choice : Productive one current examined (.emit current true) :=
  .emit examined_ready (q := ⟨1,visible1⟩) (rest := []) (by decide) (by decide)
theorem checkpoint_choice : Productive one current sent (.checkpoint current 101 true) :=
  .checkpoint sent_ready (by decide) (by decide) (by decide) (by decide)
theorem persist_choice : Productive one current issued (.acknowledge 101 true) :=
  .persist issued_ready (by decide) (by decide) (by decide)

theorem schedule_legal : LegalSchedule one current schedule := by
  intro n
  rcases n with _ | n
  · exact .inl rfl
  rcases n with _ | n
  · exact .inr ⟨_,scan_choice,rfl⟩
  rcases n with _ | n
  · exact .inr ⟨_,emit_choice,rfl⟩
  rcases n with _ | n
  · exact .inr ⟨_,checkpoint_choice,rfl⟩
  rcases n with _ | n
  · exact .inr ⟨_,persist_choice,rfl⟩
  exact .inl rfl

theorem schedule_bounded_fair : BoundedFair one current schedule 2 := by
  intro n pending
  rcases n with _ | n
  · exact ⟨1,by decide,by decide,_,scan_choice,rfl⟩
  rcases n with _ | n
  · exact ⟨1,by decide,by decide,_,scan_choice,rfl⟩
  rcases n with _ | n
  · exact ⟨2,by decide,by decide,_,emit_choice,rfl⟩
  rcases n with _ | n
  · exact ⟨3,by decide,by decide,_,checkpoint_choice,rfl⟩
  rcases n with _ | n
  · exact ⟨4,by decide,by decide,_,persist_choice,rfl⟩
  change persisted.acknowledged < one.length at pending
  have equal : persisted.acknowledged = one.length := by decide
  exact False.elim (Nat.not_lt_of_ge (Nat.le_of_eq equal.symm) pending)

theorem actual_eventual_target : ∃ n, 1 ∈ (schedule n).sent ∧ 1 ≤ (schedule n).acknowledged :=
  eventually_delivered schedule_legal initial_valid (bounded_implies_fair schedule_bounded_fair)
    (pos := 1) (e := visible1) (by decide) (by decide) (by decide) (by decide)

theorem exact_after_five : (schedule 5).sent = [1] ∧ (schedule 5).acknowledged = 1 ∧
    potential one (schedule 5) = 0 := by decide

theorem not_yet_processed_at_four : (schedule 4).sent = [1] ∧ (schedule 4).acknowledged = 0 := by decide

def idle : Nat → State := fun _ => begin

theorem unfair_idle_legal : LegalSchedule one current idle := fun _ => .inl rfl

theorem unfair_idle_no_delivery : ∀ n, 1 ∉ (idle n).sent ∧ (idle n).acknowledged = 0 := by
  intro n
  change 1 ∉ begin.sent ∧ begin.acknowledged = 0
  decide

theorem unfair_idle_not_fair : ¬ Fair one current idle := by
  intro h
  obtain ⟨m,_,op,p,e⟩ := h 0 (by decide)
  have hd := productive_decreases (show Valid one (idle m) from initial_valid) p
  rw [← e] at hd
  change potential one begin < potential one begin at hd
  omega

/-- Retention advances past reader before successful emission. Even if the
service subsequently polls forever, the old authentic cursor requires a
resync rather than silently jumping the retained floor. -/
def overtaken := (prune one examined 1).after

theorem retention_overtake_counterexample :
    (prune one examined 1).frame = some (.terminated .cursorExpired) ∧
    overtaken.floor = 1 ∧ overtaken.acknowledged = 0 ∧ overtaken.sent = [] ∧
    (resume one overtaken current cursor0 100).frame = some (.terminated .cursorExpired) := by decide

theorem repeated_after_overtake_no_progress : ∀ ticks,
    scanPage one overtaken current ticks = overtaken := by
  intro ticks
  induction ticks with
  | zero => rfl
  | succ ticks ih =>
    have unchanged : (scanOne one overtaken current).after = overtaken := by decide
    simp [scanPage,unchanged,ih]

theorem zero_capacity_stall : (scanOne one (init current cursor0 0 0) current).after.scanned = 0 := by decide

theorem transport_loss_no_delivery : (emitOne examined current false).after.sent = [] ∧
    (emitOne examined current false).frame = some (.terminated .disconnected) := by decide

theorem revocation_no_delivery : (emitOne examined revoked true).after.sent = [] ∧
    (emitOne examined revoked true).frame = some (.terminated .permissionDenied) := by decide

theorem scope_change_no_delivery : (emitOne examined newScope true).after.sent = [] ∧
    (emitOne examined newScope true).frame = some (.terminated .scopeChanged) := by decide

theorem unprocessed_ack_stalls : (acknowledge issued 101 false).after.acknowledged = 0 := by decide

theorem disconnected_then_resumed :
    (resume one (closed examined) current cursor0 100).after = begin ∧
    (emitOne (scanOne one (resume one (closed examined) current cursor0 100).after current).after current true).after.sent = [1] := by decide

end Plasma.Progress.Examples
