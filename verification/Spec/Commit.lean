import Spec.Core

/-!
F5: a single workspace's durable transaction specification (C4/C8).
Domain legality, identity, authorization, event catalogue, and receipt-key
legality are inputs established by their respective domain specs. This module
proves the all-or-nothing transaction envelope and replay order, not those
inputs, a concrete database's guarantees, or its crash recovery mechanism.
-/
namespace Plasma.Commit

structure EventDraft where
  task : TaskId
  kind : EventKind
  version : Nat
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Snapshot (D P : Type) where
  domain : D
  projection : P
  receipts : List Receipt
  events : List LogicalEvent
  head : LogPosition
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Proposal (D P : Type) where
  domain : D
  projection : P
  newReceipts : List Receipt
  newEvents : List EventDraft
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure State (D P : Type) where
  online : Bool
  durable : Snapshot D P
  pending : Option (Proposal D P)
  -- Ghost committed history, not an exposed product observation.
  committed : List (Proposal D P)
  deriving Repr, DecidableEq, BEq

inductive Command (D P : Type)
  | prepare (p : Proposal D P)
  | commit (responseDelivered : Bool)
  | rollback (responseDelivered : Bool)
  | crash
  | reopen
  | read
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Reply (D P : Type)
  | internal
  | committed
  | aborted
  | denied
  | unknownCommit
  -- A privileged test readback, not a public authorization projection.
  | readback (s : Snapshot D P)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def genesis (domain : D) (projection : P) : Snapshot D P :=
  ⟨domain, projection, [], [], 0⟩

def initial (domain : D) (projection : P) : State D P :=
  ⟨true, genesis domain projection, none, []⟩

/-- Assign positions from the actual committed head, not an independent
allocator. Rollback never calls this function on durable state. -/
def stamp (ws : WorkspaceId) (head : LogPosition) :
    List EventDraft → List LogicalEvent
  | [] => []
  | e :: es => ⟨ws, head + 1, e.task, e.kind, e.version⟩ :: stamp ws (head + 1) es

/-- Relational definition of a consecutively positioned append, separate
from the recursive executable allocator. -/
inductive Consecutive (ws : WorkspaceId) :
    LogPosition → List EventDraft → List LogicalEvent → Prop
  | nil (n) : Consecutive ws n [] []
  | cons (n : LogPosition) (e : EventDraft) (es : List EventDraft)
      (rows : List LogicalEvent) :
      Consecutive ws (n + 1) es rows →
      Consecutive ws n (e :: es) (⟨ws, n + 1, e.task, e.kind, e.version⟩ :: rows)

theorem stamp_sound (ws : WorkspaceId) (head : LogPosition) (es : List EventDraft) :
    Consecutive ws head es (stamp ws head es) := by
  induction es generalizing head with
  | nil => exact Consecutive.nil head
  | cons e es ih => exact Consecutive.cons head e es _ (ih _)

theorem consecutive_unique (h : Consecutive ws head es rows) :
    rows = stamp ws head es := by
  induction h with
  | nil => rfl
  | cons n e es rows h ih => simp [stamp, ih]

theorem stamp_length (ws : WorkspaceId) (head : LogPosition) (es : List EventDraft) :
    (stamp ws head es).length = es.length := by
  induction es generalizing head with
  | nil => rfl
  | cons e es ih => simp [stamp, ih]

/-- Every allocated row has the precisely numbered position, and belongs
to the selected workspace. -/
theorem stamp_index (ws : WorkspaceId) (head : LogPosition) (es : List EventDraft)
    (i : Nat) (h : i < (stamp ws head es).length) :
    ((stamp ws head es)[i]).position = head + i + 1 ∧
    ((stamp ws head es)[i]).workspace = ws := by
  induction es generalizing head i with
  | nil => simp [stamp] at h
  | cons e es ih =>
    cases i with
    | zero => simp [stamp]
    | succ i =>
      have hi : i < (stamp ws (head + 1) es).length := by
        simp only [stamp, List.length_cons] at h
        omega
      have hh := ih (head + 1) i hi
      simp only [stamp, List.getElem_cons_succ]
      constructor
      · rw [hh.1]; simp [Nat.add_assoc, Nat.add_comm, Nat.add_left_comm]
      · exact hh.2

def apply (ws : WorkspaceId) (before : Snapshot D P) (p : Proposal D P) :
    Snapshot D P :=
  { domain := p.domain
    projection := p.projection
    receipts := before.receipts ++ p.newReceipts
    events := before.events ++ stamp ws before.head p.newEvents
    head := before.head + p.newEvents.length }

/-- Independent legal durable effect, including event payload/order and
all four separately observable components. -/
def Applies (ws : WorkspaceId) (before : Snapshot D P) (p : Proposal D P)
    (after : Snapshot D P) : Prop :=
  after.domain = p.domain ∧ after.projection = p.projection ∧
  after.receipts = before.receipts ++ p.newReceipts ∧
  after.head = before.head + p.newEvents.length ∧
  ∃ rows, Consecutive ws before.head p.newEvents rows ∧ after.events = before.events ++ rows

theorem apply_sound (ws : WorkspaceId) (before : Snapshot D P) (p : Proposal D P) :
    Applies ws before p (apply ws before p) :=
  ⟨rfl, rfl, rfl, rfl, _, stamp_sound ws before.head p.newEvents, rfl⟩

theorem applies_unique (h : Applies ws before p after) :
    after = apply ws before p := by
  rcases h with ⟨hd, hp, hr, hh, rows, hc, he⟩
  have hs := consecutive_unique hc
  cases after
  simp_all [apply]

def commitReply (delivered : Bool) : Reply D P :=
  if delivered then .committed else .unknownCommit

def rollbackReply (delivered : Bool) : Reply D P :=
  if delivered then .aborted else .unknownCommit

/-- Deterministic executable transition with explicit delivery-loss choices.
The choice records what actually happened, independently of client knowledge. -/
def step (ws : WorkspaceId) (s : State D P) (c : Command D P) :
    State D P × Reply D P :=
  match c with
  | .prepare p =>
    if s.online && s.pending.isNone then ({s with pending := some p}, .internal)
    else (s, .denied)
  | .commit delivered =>
    match s.online, s.pending with
    | true, some p =>
      ({s with durable := apply ws s.durable p, pending := none,
               committed := s.committed ++ [p]}, commitReply delivered)
    | _, _ => (s, .denied)
  | .rollback delivered =>
    if s.online && s.pending.isSome then ({s with pending := none}, rollbackReply delivered)
    else (s, .denied)
  | .crash => ({s with online := false, pending := none}, .unknownCommit)
  | .reopen =>
    if !s.online then ({s with online := true}, .internal) else (s, .denied)
  | .read =>
    if s.online then (s, .readback s.durable) else (s, .denied)

/-- Independent relation of legal outcomes. Denied outcomes and observable
readback have explicit rules rather than being omitted from the model. -/
inductive Legal (ws : WorkspaceId) :
    State D P → Command D P → State D P → Reply D P → Prop
  | prepare (s : State D P) (p : Proposal D P)
      (online : s.online = true) (empty : s.pending = none) :
      Legal ws s (.prepare p) {s with pending := some p} .internal
  | prepareDenied (s : State D P) (p : Proposal D P)
      (blocked : s.online = false ∨ s.pending.isSome = true) :
      Legal ws s (.prepare p) s .denied
  | commit (s : State D P) (p : Proposal D P) (d : Bool) (after : Snapshot D P)
      (online : s.online = true) (pending : s.pending = some p)
      (effect : Applies ws s.durable p after) :
      Legal ws s (.commit d)
        {s with durable := after, pending := none, committed := s.committed ++ [p]}
        (commitReply d)
  | commitDenied (s : State D P) (d : Bool)
      (blocked : s.online = false ∨ s.pending = none) :
      Legal ws s (.commit d) s .denied
  | rollback (s : State D P) (d : Bool) (online : s.online = true)
      (pending : s.pending.isSome = true) :
      Legal ws s (.rollback d) {s with pending := none} (rollbackReply d)
  | rollbackDenied (s : State D P) (d : Bool)
      (blocked : s.online = false ∨ s.pending = none) :
      Legal ws s (.rollback d) s .denied
  | crash (s : State D P) :
      Legal ws s .crash {s with online := false, pending := none} .unknownCommit
  | reopen (s : State D P) (offline : s.online = false) :
      Legal ws s .reopen {s with online := true} .internal
  | reopenDenied (s : State D P) (online : s.online = true) :
      Legal ws s .reopen s .denied
  | read (s : State D P) (online : s.online = true) :
      Legal ws s .read s (.readback s.durable)
  | readDenied (s : State D P) (offline : s.online = false) :
      Legal ws s .read s .denied

theorem step_sound (ws : WorkspaceId) (s : State D P) (c : Command D P) :
    Legal ws s c (step ws s c).1 (step ws s c).2 := by
  cases c with
  | prepare p =>
    cases ho : s.online <;> cases hp : s.pending
    · simpa [step, ho, hp] using Legal.prepareDenied (ws:=ws) s p (Or.inl ho)
    · simpa [step, ho, hp] using Legal.prepareDenied (ws:=ws) s p (Or.inl ho)
    · simpa [step, ho, hp] using Legal.prepare (ws:=ws) s p ho hp
    · simpa [step, ho, hp] using Legal.prepareDenied (ws:=ws) s p (Or.inr (by simp [hp]))
  | commit d =>
    cases ho : s.online <;> cases hp : s.pending
    · simpa [step, ho, hp] using Legal.commitDenied (ws:=ws) s d (Or.inl ho)
    · simpa [step, ho, hp] using Legal.commitDenied (ws:=ws) s d (Or.inl ho)
    · simpa [step, ho, hp] using Legal.commitDenied (ws:=ws) s d (Or.inr hp)
    · rename_i p
      simpa [step, ho, hp] using Legal.commit (ws:=ws) s p d _ ho hp (apply_sound ws s.durable p)
  | rollback d =>
    cases ho : s.online <;> cases hp : s.pending
    · simpa [step, ho, hp] using Legal.rollbackDenied (ws:=ws) s d (Or.inl ho)
    · simpa [step, ho, hp] using Legal.rollbackDenied (ws:=ws) s d (Or.inl ho)
    · simpa [step, ho, hp] using Legal.rollbackDenied (ws:=ws) s d (Or.inr hp)
    · simpa [step, ho, hp] using Legal.rollback (ws:=ws) s d ho (by simp [hp])
  | crash => exact Legal.crash (ws:=ws) s
  | reopen =>
    cases ho : s.online
    · simpa [step, ho] using Legal.reopen (ws:=ws) s ho
    · simpa [step, ho] using Legal.reopenDenied (ws:=ws) s ho
  | read =>
    cases ho : s.online
    · simpa [step, ho] using Legal.readDenied (ws:=ws) s ho
    · simpa [step, ho] using Legal.read (ws:=ws) s ho

/-- Every legal relation outcome is reachable by the executable operation
with that explicit failure choice. -/
theorem step_complete (h : Legal ws s c after reply) :
    step ws s c = (after, reply) := by
  cases h with
  | prepare p ho hp => simp [step, ho, hp]
  | prepareDenied p h =>
    rcases h with h | h
    · simp [step, h]
    · cases hp : s.pending <;> simp_all [step]
  | commit p d after ho hp effect =>
    simp [step, ho, hp, applies_unique effect]
  | commitDenied d h =>
    rcases h with h | h <;> simp [step, h]
  | rollback d ho hp => simp [step, ho, hp]
  | rollbackDenied d h =>
    rcases h with h | h <;> simp [step, h]
  | crash => rfl
  | reopen ho => simp [step, ho]
  | reopenDenied ho => simp [step, ho]
  | read ho => simp [step, ho]
  | readDenied ho => simp [step, ho]

def coherent (ws : WorkspaceId) (base : Snapshot D P) (s : State D P) : Prop :=
  s.durable = s.committed.foldl (apply ws) base

theorem initial_coherent (ws : WorkspaceId) (d : D) (p : P) :
    coherent ws (genesis d p) (initial d p) := rfl

/-- Preservation relates separately stored domain/projection/receipt/log
observations to a fold of complete committed effects. Pending work does not
enter the fold; this invariant is not an assumption about a DB wrapper. -/
theorem coherent_preserved (hc : coherent ws base s) (h : Legal ws s c after reply) :
    coherent ws base after := by
  cases h <;> try exact hc
  rename_i effect
  simp only [coherent, List.foldl_append, List.foldl_cons, List.foldl_nil] at *
  rw [← hc]
  exact applies_unique effect

inductive Run (ws : WorkspaceId) :
    State D P → List (Command D P) → State D P → Prop
  | nil (s : State D P) : Run ws s [] s
  | cons (h : Legal ws s op mid reply) (t : Run ws mid ops last) :
      Run ws s (op :: ops) last

theorem trace_coherent (hc : coherent ws base s) (run : Run ws s ops last) :
    coherent ws base last := by
  induction run with
  | nil => exact hc
  | cons h t ih => exact ih (coherent_preserved hc h)

def numbered (ws : WorkspaceId) (s : Snapshot D P) : Prop :=
  s.head = s.events.length ∧
  ∀ (i : Nat) (hi : i < s.events.length),
    (s.events[i]).position = i + 1 ∧ (s.events[i]).workspace = ws

theorem genesis_numbered (ws : WorkspaceId) (d : D) (p : P) :
    numbered ws (genesis d p) := by simp [numbered, genesis]

theorem apply_numbered (h : numbered ws before) :
    numbered ws (apply ws before proposal) := by
  obtain ⟨head, pos⟩ := h
  constructor
  · simp [apply, stamp_length, head]
  · intro i hi
    by_cases hlt : i < before.events.length
    · simpa [apply, List.getElem_append_left hlt] using pos i hlt
    · have hge : before.events.length ≤ i := Nat.le_of_not_gt hlt
      have hnew : i - before.events.length < (stamp ws before.head proposal.newEvents).length := by
        simp only [apply, List.length_append] at hi
        omega
      have hstamp := stamp_index ws before.head proposal.newEvents _ hnew
      simp only [apply, List.getElem_append_right hge]
      constructor
      · rw [hstamp.1, head, Nat.add_sub_of_le hge]
      · exact hstamp.2

theorem numbering_preserved (hnum : numbered ws s.durable) (h : Legal ws s c after reply) :
    numbered ws after.durable := by
  cases h <;> try exact hnum
  rename_i effect
  rw [applies_unique effect]
  exact apply_numbered hnum

theorem trace_numbered (hnum : numbered ws s.durable) (run : Run ws s ops last) :
    numbered ws last.durable := by
  induction run with
  | nil => exact hnum
  | cons h t ih => exact ih (numbering_preserved hnum h)

def isPrefix (a b : List α) : Prop := ∃ rest, b = a ++ rest

/-- Every legal transition preserves the committed event prefix. Retention
is a separate operation outside F5, so no deletion rule is present here. -/
theorem event_prefix (h : Legal ws s c after reply) :
    isPrefix s.durable.events after.durable.events := by
  cases h
  case commit =>
    rename_i effect
    obtain ⟨_, _, _, _, rows, _, he⟩ := effect
    exact ⟨rows, he⟩
  all_goals exact ⟨[], by simp⟩

theorem prefix_trans (hab : isPrefix a b) (hbc : isPrefix b c) : isPrefix a c := by
  obtain ⟨x, hx⟩ := hab
  obtain ⟨y, hy⟩ := hbc
  exact ⟨x ++ y, by simp [hy, hx, List.append_assoc]⟩

theorem trace_prefix (run : Run ws s ops last) :
    isPrefix s.durable.events last.durable.events := by
  induction run with
  | nil => exact ⟨[], by simp⟩
  | cons h t ih => exact prefix_trans (event_prefix h) ih

/-- Only commit commands can change any durable component. -/
theorem noncommit_unchanged (h : Legal ws s c after reply)
    (nh : ∀ d, c ≠ .commit d) : after.durable = s.durable := by
  cases h <;> try rfl
  exact False.elim (nh _ rfl)

theorem read_durable (h : Legal ws s .read after reply) :
    after = s ∧ (reply = .denied ∨ reply = .readback s.durable) := by
  cases h <;> simp

theorem crash_reopen_preserves (ws : WorkspaceId) (s : State D P) :
    let crashed := (step ws s .crash).1
    let restored := (step ws crashed .reopen).1
    restored.durable = s.durable ∧ restored.pending = none ∧ restored.online = true := by
  simp [step]

/-- Ambiguous response loss cannot distinguish these two durable outcomes:
one commit has all four effects, rollback has none. -/
theorem loss_is_ambiguous (ws : WorkspaceId) (s : State D P) (p : Proposal D P)
    (ho : s.online = true) (hp : s.pending = some p) :
    (step ws s (.commit false)).2 = (step ws s (.rollback false)).2 ∧
    (step ws s (.commit false)).1.durable = apply ws s.durable p ∧
    (step ws s (.rollback false)).1.durable = s.durable := by
  simp [step, ho, hp, commitReply, rollbackReply]


/-- Pending state is not recovered after a crash. This is a separate
reachable-state condition, not a requirement on arbitrary malformed inputs. -/
def offlineEmpty (s : State D P) : Prop :=
  s.online = false → s.pending = none

theorem initial_offlineEmpty (d : D) (p : P) : offlineEmpty (initial d p) := by
  simp [offlineEmpty, initial]

theorem offlineEmpty_preserved (hv : offlineEmpty s) (h : Legal ws s c after reply) :
    offlineEmpty after := by
  cases h <;> simp_all [offlineEmpty]

/-- Initial validity and all inductive safety obligations together. -/
def Valid (ws : WorkspaceId) (base : Snapshot D P) (s : State D P) : Prop :=
  coherent ws base s ∧ numbered ws s.durable ∧ offlineEmpty s

theorem initial_valid (ws : WorkspaceId) (d : D) (p : P) :
    Valid ws (genesis d p) (initial d p) :=
  ⟨initial_coherent ws d p, genesis_numbered ws d p, initial_offlineEmpty d p⟩

theorem valid_preserved (hv : Valid ws base s) (h : Legal ws s c after reply) :
    Valid ws base after :=
  ⟨coherent_preserved hv.1 h, numbering_preserved hv.2.1 h,
    offlineEmpty_preserved hv.2.2 h⟩

theorem trace_valid (hv : Valid ws base s) (run : Run ws s ops last) :
    Valid ws base last := by
  induction run with
  | nil => exact hv
  | cons h t ih => exact ih (valid_preserved hv h)

/-- A proposed linear witness specifies each transaction-boundary choice.
The readback field is optional privileged test evidence, never sent to an
ordinary user. An unknown response can be explained by either physical
commit or rollback; the witness search (F11) selects the choice. This checks
a candidate witness, it does not search either physical outcomes or orders. -/
structure Record (D P : Type) where
  command : Command D P
  observed : Reply D P
  durableReadback : Option (Snapshot D P) := none
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def ReadbackMatches (r : Record D P) (s : State D P) : Prop :=
  ∀ x, r.durableReadback = some x → x = s.durable

inductive CheckedRun (ws : WorkspaceId) :
    State D P → List (Record D P) → State D P → Prop
  | nil (s : State D P) : CheckedRun ws s [] s
  | cons (r : Record D P) (legal : Legal ws s r.command mid r.observed)
      (obs : ReadbackMatches r mid) (tail : CheckedRun ws mid rs last) :
      CheckedRun ws s (r :: rs) last

def checkReadback [DecidableEq D] [DecidableEq P]
    (r : Record D P) (s : State D P) : Bool :=
  match r.durableReadback with
  | none => true
  | some x => decide (x = s.durable)

theorem checkReadback_iff [DecidableEq D] [DecidableEq P]
    {r : Record D P} {s : State D P} :
    checkReadback r s = true ↔ ReadbackMatches r s := by
  cases h : r.durableReadback <;> simp [checkReadback, ReadbackMatches, h]

def replay [DecidableEq D] [DecidableEq P] (ws : WorkspaceId) (s : State D P) :
    List (Record D P) → Option (State D P)
  | [] => some s
  | r :: rs =>
    let (after, reply) := step ws s r.command
    if reply = r.observed ∧ checkReadback r after = true then
      replay ws after rs
    else none

theorem replay_sound [DecidableEq D] [DecidableEq P]
    {s last : State D P} {records : List (Record D P)}
    (h : replay ws s records = some last) : CheckedRun ws s records last := by
  induction records generalizing s with
  | nil =>
    simp [replay] at h
    subst last
    exact CheckedRun.nil s
  | cons r rs ih =>
    simp only [replay] at h
    split at h
    · rename_i hobs
      have legal := step_sound ws s r.command
      rw [hobs.1] at legal
      exact CheckedRun.cons r legal ((checkReadback_iff).mp hobs.2) (ih h)
    · contradiction

theorem replay_complete [DecidableEq D] [DecidableEq P]
    {s last : State D P} {records : List (Record D P)}
    (h : CheckedRun ws s records last) : replay ws s records = some last := by
  induction h with
  | nil => rfl
  | cons r legal obs tail ih =>
    simp [replay, step_complete legal, (checkReadback_iff).mpr obs, ih]

theorem checkedRun_safe (hv : Valid ws base s)
    (h : CheckedRun ws s records last) : Valid ws base last := by
  induction h with
  | nil => exact hv
  | cons r legal obs tail ih => exact ih (valid_preserved hv legal)

end Plasma.Commit

