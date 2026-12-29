import Spec.Progress

namespace F16Heldout
open Plasma.Delivery Plasma.Progress

-- Independent symbolic fixtures. Nonzero retained floor, two visible events
-- bracketing hidden and unknown-kind rows, and distinct recipient grants.
def b : Binding := ⟨⟨829,1,77,19,51,⟨none,none,none⟩⟩,8⟩
def p : Policy := ⟨true,[30],[5]⟩
def c : Current := ⟨true,b,p⟩
def t : Cursor := ⟨901,true,b,1,777⟩
def prior : Event := ⟨410,77,some 30,none,52,5,7,90,1⟩
def visibleA : Event := ⟨411,77,some 30,none,52,5,7,91,1⟩
def hiddenOther : Event := ⟨412,77,some 30,some 999,52,5,7,92,1⟩
def wrongKind : Event := ⟨413,77,some 30,none,52,8,7,93,1⟩
def visibleB : Event := ⟨414,77,some 30,some 19,52,5,7,94,1⟩
def log : Log := [prior,visibleA,hiddenOther,wrongKind,visibleB]
def initial := init c t 1 1
def queuedA := (scanOne log initial c).after
def sentA := (emitOne queuedA c true).after
def skipHidden := (scanOne log sentA c).after
def skipKind := (scanOne log skipHidden c).after
def queuedB := (scanOne log skipKind c).after
def sentB := (emitOne queuedB c true).after
def issued := (checkpoint sentB c 902 true).after
def persisted := (acknowledge issued 902 true).after

theorem retained_equal_and_hidden_prefix :
    validateCursor c t 1 5 5 = none ∧
    initial.start = 1 ∧ initial.sent = [] ∧ queuedA.queue = [⟨2,visibleA⟩] := by decide
theorem exact_replay_for_nonzero_floor :
    persisted.sent = [2,5] ∧ persisted.acknowledged = 5 ∧ potential log persisted = 0 := by decide
theorem checkpoint_unsent_target_stopped :
    (checkpoint queuedB c 902 true) = quiet queuedB := by decide
theorem rejected_ack_is_not_persistence :
    (acknowledge issued 902 false).after = issued ∧
    (acknowledge issued 901 true).after = issued ∧ issued.acknowledged = 1 := by decide
theorem expired_at_equality :
    validateCursor c t 1 5 777 = some .cursorExpired := by decide
theorem floor_overtakes_already_sent_but_not_ack :
    (prune log sentB 2).frame = some (.terminated .cursorExpired) ∧
    (prune log sentB 2).after.sent = [2,5] ∧
    (prune log sentB 2).after.acknowledged = 1 ∧
    (resume log (prune log sentB 2).after c t 5).frame = some (.terminated .cursorExpired) := by decide
theorem no_skip_mutant_rejected :
    ¬ Valid log {queuedB with issued := 5, acknowledged := 5} := by
  intro valid
  have sent := acknowledged_no_skip valid (pos := 5) (e := visibleB)
    (by decide) (by decide) (by decide) (by decide)
  exact (by decide : ¬ (5 ∈ ({queuedB with issued := 5, acknowledged := 5} : State).sent)) sent

def delayed : Nat → State := fun _ => issued
/-- Polling + repeated unsuccessfully persisted token alone does not satisfy Fair. -/
theorem failed_ack_stutter_legal : LegalSchedule log c delayed := fun _ => .inl rfl
theorem failed_ack_stutter_not_fair : ¬ Fair log c delayed := by
  intro fair
  obtain ⟨m,_,op,h,e⟩ := fair 0 (by decide)
  have vv : Valid log issued := by
    have v0 : Valid log initial := init_valid _ _ _ _ _ (by decide) (by decide)
    have v1 : Valid log queuedA := step_valid log initial (.scan c) v0
    have v2 : Valid log sentA := step_valid log queuedA (.emit c true) v1
    have v3 : Valid log skipHidden := step_valid log sentA (.scan c) v2
    have v4 : Valid log skipKind := step_valid log skipHidden (.scan c) v3
    have v5 : Valid log queuedB := step_valid log skipKind (.scan c) v4
    have v6 : Valid log sentB := step_valid log queuedB (.emit c true) v5
    exact step_valid log sentB (.checkpoint c 902 true) v6
  have d := productive_decreases (show Valid log (delayed m) from vv) h
  rw [← e] at d
  change potential log issued < potential log issued at d
  omega

-- When capacity exceeds one, the raw F6 engine may legitimately scan again
-- while a visible row is queued. F7 explicitly selects a stricter class;
-- never claim it characterizes every valid F6 schedule.
def capacityTwo := init c t 1 2
def qA2 := (scanOne log capacityTwo c).after
theorem legal_f6_but_not_selected_productive :
    (scanOne log qA2 c).after.scanned = 3 ∧ ¬ Productive log c qA2 (.scan c) := by
  constructor
  · decide
  · intro h
    cases h with
    | scan _ empty _ _ =>
      exact (by decide : qA2.queue ≠ []) empty

-- Independent positive liveness witness: 3 arbitrary idle ticks, then
-- drain the retained fixed prefix; successful proof of eventual target.
def scheduler : Nat → State
  | 0 | 1 | 2 | 3 => initial
  | 4 => queuedA
  | 5 => sentA
  | 6 => skipHidden
  | 7 => skipKind
  | 8 => queuedB
  | 9 => sentB
  | 10 => issued
  | _ => persisted

theorem initial_ok : Valid log initial := init_valid _ _ _ _ _ (by decide) (by decide)
theorem p1 : Productive log c initial (.scan c) := .scan (by decide) (by decide) (by decide) (by decide)
theorem p2 : Productive log c queuedA (.emit c true) :=
  .emit (by decide) (q := ⟨2,visibleA⟩) (rest := []) (by decide) (by decide)
theorem p3 : Productive log c sentA (.scan c) := .scan (by decide) (by decide) (by decide) (by decide)
theorem p4 : Productive log c skipHidden (.scan c) := .scan (by decide) (by decide) (by decide) (by decide)
theorem p5 : Productive log c skipKind (.scan c) := .scan (by decide) (by decide) (by decide) (by decide)
theorem p6 : Productive log c queuedB (.emit c true) :=
  .emit (by decide) (q := ⟨5,visibleB⟩) (rest := []) (by decide) (by decide)
theorem p7 : Productive log c sentB (.checkpoint c 902 true) :=
  .checkpoint (by decide) (by decide) (by decide) (by decide) (by decide)
theorem p8 : Productive log c issued (.acknowledge 902 true) :=
  .persist (by decide) (by decide) (by decide) (by decide)

theorem legal_scheduler : LegalSchedule log c scheduler := by
  intro n
  rcases n with _ | n
  · exact .inl rfl
  rcases n with _ | n
  · exact .inl rfl
  rcases n with _ | n
  · exact .inl rfl
  rcases n with _ | n
  · exact .inr ⟨_,p1,rfl⟩
  rcases n with _ | n
  · exact .inr ⟨_,p2,rfl⟩
  rcases n with _ | n
  · exact .inr ⟨_,p3,rfl⟩
  rcases n with _ | n
  · exact .inr ⟨_,p4,rfl⟩
  rcases n with _ | n
  · exact .inr ⟨_,p5,rfl⟩
  rcases n with _ | n
  · exact .inr ⟨_,p6,rfl⟩
  rcases n with _ | n
  · exact .inr ⟨_,p7,rfl⟩
  rcases n with _ | n
  · exact .inr ⟨_,p8,rfl⟩
  exact .inl rfl

theorem fair_scheduler : BoundedFair log c scheduler 4 := by
  intro n pending
  rcases n with _ | n
  · exact ⟨3,by decide,by decide,_,p1,rfl⟩
  rcases n with _ | n
  · exact ⟨3,by decide,by decide,_,p1,rfl⟩
  rcases n with _ | n
  · exact ⟨3,by decide,by decide,_,p1,rfl⟩
  rcases n with _ | n
  · exact ⟨3,by decide,by decide,_,p1,rfl⟩
  rcases n with _ | n
  · exact ⟨4,by decide,by decide,_,p2,rfl⟩
  rcases n with _ | n
  · exact ⟨5,by decide,by decide,_,p3,rfl⟩
  rcases n with _ | n
  · exact ⟨6,by decide,by decide,_,p4,rfl⟩
  rcases n with _ | n
  · exact ⟨7,by decide,by decide,_,p5,rfl⟩
  rcases n with _ | n
  · exact ⟨8,by decide,by decide,_,p6,rfl⟩
  rcases n with _ | n
  · exact ⟨9,by decide,by decide,_,p7,rfl⟩
  rcases n with _ | n
  · exact ⟨10,by decide,by decide,_,p8,rfl⟩
  change persisted.acknowledged < log.length at pending
  exact False.elim ((by decide : ¬ persisted.acknowledged < log.length) pending)

theorem heldout_eventually_delivered :
    ∃ n, 5 ∈ (scheduler n).sent ∧ 5 ≤ (scheduler n).acknowledged :=
  eventually_delivered legal_scheduler initial_ok (bounded_implies_fair fair_scheduler)
    (pos := 5) (e := visibleB) (by decide) (by decide) (by decide) (by decide)

theorem heldout_discrete_deadline :
    ∃ n ≤ 4 * potential log initial, (scheduler n).acknowledged = log.length := by
  obtain ⟨n,_,h,d⟩ := bounded_eventually_persisted legal_scheduler initial_ok fair_scheduler 0
  have hn : n ≤ potential log initial * 4 := by
    change n ≤ 0 + potential log initial * 4 at h
    exact Nat.zero_add (potential log initial * 4) ▸ h
  exact ⟨n,Nat.mul_comm (potential log initial) 4 ▸ hn,d⟩

#print axioms heldout_eventually_delivered
#print axioms heldout_discrete_deadline
#print axioms failed_ack_stutter_not_fair
#print axioms no_skip_mutant_rejected

end F16Heldout
