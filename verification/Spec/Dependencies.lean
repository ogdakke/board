import Spec.Core

/-! F2: finite, single-workspace dependency graph. Each Fin n is an existing
symbolic task root in this workspace; deleted roots are not valid targets.
Current visibility and management authority are trusted policy snapshots
obtained in the same serialized writer transaction. All edits are atomic.
Completion authority/claim proof is a separate F1/C3 premise. -/
namespace Plasma.Dependencies

abbrev Vertex (n : Nat) := Fin n
abbrev Graph (n : Nat) := Vertex n → Vertex n → Bool

def vertices (n : Nat) : List (Vertex n) := List.ofFn id

theorem mem_vertices (x : Vertex n) : x ∈ vertices n := by
  exact List.mem_ofFn.mpr ⟨x, rfl⟩

def every (p : Vertex n → Bool) : Bool := (vertices n).all p

theorem every_eq (p : Vertex n → Bool) : every p = true ↔ ∀ x, p x = true := by
  rw [every, List.all_eq_true]
  exact ⟨fun h x => h x (mem_vertices x), fun h x _ => h x⟩

/-- All Boolean subsets of Fin n, by adding one independent bit. -/
def subsets : (n : Nat) → List (Vertex n → Bool)
  | 0 => [Fin.elim0]
  | n+1 => (subsets n).flatMap fun f => [Fin.cases false f, Fin.cases true f]

theorem mem_subsets (p : Vertex n → Bool) : p ∈ subsets n := by
  induction n with
  | zero =>
    have h : p = Fin.elim0 := funext (fun x => Fin.elim0 x)
    simp [subsets, h]
  | succ n ih =>
    let q : Vertex n → Bool := fun i => p i.succ
    have h : p = Fin.cases (p 0) q := by
      funext i
      exact Fin.cases (by simp) (fun j => by simp [q]) i
    rw [subsets, List.mem_flatMap]
    refine ⟨q, ih q, ?_⟩
    rw [h]
    cases p 0 <;> simp

/-- Nonempty directed path. Edges point from dependent to prerequisite. -/
inductive Path (g : Graph n) : Vertex n → Vertex n → Prop
  | edge : g a b = true → Path g a b
  | cons : g a b = true → Path g b c → Path g a c

def Acyclic (g : Graph n) : Prop := ∀ x, ¬ Path g x x

def Closed (g : Graph n) (p : Vertex n → Bool) : Prop :=
  ∀ a b, p a = true → g a b = true → p b = true

def closedB (g : Graph n) (p : Vertex n → Bool) : Bool :=
  every fun a => every fun b => !p a || !g a b || p b

theorem closedB_correct (g : Graph n) (p : Vertex n → Bool) :
    closedB g p = true ↔ Closed g p := by
  simp only [closedB, every_eq, Bool.or_eq_true, Bool.not_eq_true, Closed]
  constructor
  · intro h a b ha hb
    rcases h a b with (h | h) | h
    · simp [ha] at h
    · simp [hb] at h
    · exact h
  · intro h a b
    cases ha : p a <;> cases hb : g a b <;> simp [ha, hb, h a b]

def separated (g : Graph n) (a b : Vertex n) : Bool :=
  (subsets n).any fun p => p a && !p b && closedB g p

theorem separated_correct (g : Graph n) (a b : Vertex n) :
    separated g a b = true ↔ ∃ p, p a = true ∧ p b = false ∧ Closed g p := by
  rw [separated, List.any_eq_true]
  simp only [Bool.and_eq_true, Bool.not_eq_true, closedB_correct]
  constructor
  · rintro ⟨p, _, ⟨ha, hb⟩, hc⟩
    exact ⟨p, ha, by simpa using hb, hc⟩
  · rintro ⟨p, ha, hb, hc⟩
    exact ⟨p, mem_subsets p, ⟨ha, by simpa using hb⟩, hc⟩

theorem closed_path (h : Closed g p) (path : Path g a b) (ha : p a = true) : p b = true := by
  induction path with
  | edge edge => exact h _ _ ha edge
  | cons edge _ ih => exact ih (h _ _ ha edge)

theorem separated_no_path (hs : separated g a b = true) : ¬ Path g a b := by
  rcases separated_correct g a b |>.mp hs with ⟨p, ha, hb, hc⟩
  intro path
  have := closed_path hc path ha
  simp [hb] at this

/-- Reachability is reflected by a finite closed-set oracle. A separating
set must contain the start, exclude the goal, and be closed under all edges.
The reverse implication constructs the reachable set by finite saturation;
the executable oracle itself enumerates finite Boolean vectors only. -/
theorem path_append_edge {g : Graph n} (p : Path g a b) (h : g b c = true) : Path g a c := by
  induction p with
  | edge e => exact .cons e (.edge h)
  | cons e _ ih => exact .cons e (ih h)

/-- Expand a reachable set by one edge; the count increases strictly if
it was not closed. This gives a constructive finite saturation witness. -/
def grow (g : Graph n) (p : Vertex n → Bool) (y : Vertex n) : Bool :=
  p y || (vertices n).any (fun x => p x && g x y)

theorem grow_mono (g : Graph n) (p : Vertex n → Bool) (y : Vertex n) :
    p y = true → grow g p y = true := by intro h; simp [grow, h]

theorem grow_edge (g : Graph n) (p : Vertex n → Bool) (x y : Vertex n)
    (hx : p x = true) (he : g x y = true) : grow g p y = true := by
  apply (Bool.or_eq_true _ _).mpr
  right
  exact List.any_eq_true.mpr ⟨x, mem_vertices x, by simp [hx, he]⟩

theorem count_mono (l : List α) (p q : α → Bool)
    (h : ∀ x, p x = true → q x = true) : l.countP p ≤ l.countP q := by
  induction l with
  | nil => simp
  | cons a rest ih =>
    rw [List.countP_cons, List.countP_cons]
    cases hp : p a <;> cases hq : q a <;> simp [hp, hq]
    · exact ih
    · omega
    · have hh := h a hp; simp [hq] at hh
    · exact ih

theorem count_strict (l : List α) (p q : α → Bool)
    (h : ∀ x, p x = true → q x = true)
    (hx : x ∈ l) (hp : p x = false) (hq : q x = true) :
    l.countP p < l.countP q := by
  induction l with
  | nil => simp at hx
  | cons a rest ih =>
    rw [List.mem_cons] at hx
    rw [List.countP_cons, List.countP_cons]
    rcases hx with rfl | hm
    · simp [hp, hq]
      have := count_mono rest p q h
      omega
    · have hlt := ih hm
      cases ha : p a <;> cases hb : q a <;> simp [ha, hb]
      · exact hlt
      · omega
      · have := h a ha; simp [hb] at this
      · exact hlt

theorem all_false_witness (l : List α) (p : α → Bool)
    (h : l.all p = false) : ∃ x, x ∈ l ∧ p x = false := by
  induction l with
  | nil => change true = false at h; contradiction
  | cons a rest ih =>
    cases ha : p a
    · exact ⟨a, List.mem_cons_self, ha⟩
    · have hrest : rest.all p = false := by rw [List.all_cons, ha, Bool.true_and] at h; exact h
      rcases ih hrest with ⟨x, hx, hp⟩
      exact ⟨x, List.mem_cons.mpr (Or.inr hx), hp⟩

theorem not_closed_grows (g : Graph n) (p : Vertex n → Bool)
    (h : closedB g p = false) :
    (vertices n).countP p < (vertices n).countP (grow g p) := by
  unfold closedB every at h
  rcases all_false_witness _ _ h with ⟨x, _, hx⟩
  have hx' : (vertices n).all (fun b => !p x || !g x b || p b) = false := by
    exact hx
  rcases all_false_witness _ _ hx' with ⟨y, hy, hxy⟩
  have hxy' : p x = true ∧ g x y = true ∧ p y = false := by
    cases hp : p x <;> cases hg : g x y <;> cases hq : p y <;> simp [hp, hg, hq] at hxy ⊢
  exact count_strict _ _ _ (grow_mono g p) hy hxy'.2.2
    (grow_edge g p x y hxy'.1 hxy'.2.1)

def saturate (g : Graph n) : Nat → (Vertex n → Bool) → (Vertex n → Bool)
  | 0, p => p
  | fuel+1, p => if closedB g p then p else saturate g fuel (grow g p)

theorem saturate_closed (g : Graph n) (fuel : Nat) (p : Vertex n → Bool)
    (h : n ≤ (vertices n).countP p + fuel) : Closed g (saturate g fuel p) := by
  induction fuel generalizing p with
  | zero =>
    have hlen : (vertices n).length = n := List.length_ofFn
    have hc : (vertices n).countP p = (vertices n).length := by
      have := List.countP_le_length (p := p) (l := vertices n)
      omega
    intro x y _ _
    exact List.countP_eq_length.mp hc y (mem_vertices y)
  | succ fuel ih =>
    cases hc : closedB g p
    · simp only [saturate, hc, Bool.false_eq_true, ↓reduceIte]
      apply ih
      have := not_closed_grows g p hc
      omega
    · simpa [saturate, hc] using (closedB_correct g p).mp hc

theorem saturate_includes (g : Graph n) (fuel : Nat) (p : Vertex n → Bool)
    (x : Vertex n) (h : p x = true) : saturate g fuel p x = true := by
  induction fuel generalizing p with
  | zero => exact h
  | succ fuel ih =>
    cases hc : closedB g p
    · simp only [saturate, hc, Bool.false_eq_true, ↓reduceIte]
      exact ih _ (grow_mono g p x h)
    · simpa [saturate, hc] using h

theorem grow_reachable (g : Graph n) (p : Vertex n → Bool) (a : Vertex n)
    (h : ∀ x, p x = true → x = a ∨ Path g a x) :
    ∀ x, grow g p x = true → x = a ∨ Path g a x := by
  intro x hx
  rcases (Bool.or_eq_true _ _).mp hx with hp | he
  · exact h x hp
  · rcases List.any_eq_true.mp he with ⟨y, _, hy⟩
    have hw := (Bool.and_eq_true _ _).mp hy
    right
    rcases h y hw.1 with hya | path
    · subst y; exact .edge hw.2
    · exact path_append_edge path hw.2

theorem saturate_reachable (g : Graph n) (fuel : Nat) (p : Vertex n → Bool) (a : Vertex n)
    (h : ∀ x, p x = true → x = a ∨ Path g a x) :
    ∀ x, saturate g fuel p x = true → x = a ∨ Path g a x := by
  induction fuel generalizing p with
  | zero => exact h
  | succ fuel ih =>
    cases hc : closedB g p
    · simp only [saturate, hc, Bool.false_eq_true, ↓reduceIte]
      exact ih _ (grow_reachable g p a h)
    · simpa [saturate, hc] using h

theorem no_path_separated {n : Nat} {g : Graph n} {a b : Vertex n} (hne : a ≠ b)
    (hn : ¬ Path g a b) : separated g a b = true := by
  let seed : Vertex n → Bool := fun x => decide (x = a)
  let p := saturate g n seed
  apply (separated_correct g a b).mpr
  refine ⟨p, saturate_includes g n seed a (by simp [seed]), ?_, saturate_closed g n seed (by omega)⟩
  cases h : p b
  · rfl
  · have hr := saturate_reachable g n seed a (fun x hx => Or.inl (by simpa [seed] using hx)) b h
    exact False.elim (hr.elim (fun h => hne h.symm) hn)

def acyclicB (g : Graph n) : Bool :=
  every fun a => every fun b => !g a b || separated g b a

theorem acyclicB_correct (g : Graph n) : acyclicB g = true ↔ Acyclic g := by
  constructor
  · intro h x path
    simp only [acyclicB, every_eq, Bool.or_eq_true, Bool.not_eq_true] at h
    cases path with
    | edge e =>
      rcases h x x with hn | hs
      · simp [e] at hn
      · exact separated_no_path hs (.edge e)
    | @cons _ b _ e tail =>
      rcases h x b with hn | hs
      · simp [e] at hn
      · exact separated_no_path hs tail
  · intro h
    simp only [acyclicB, every_eq, Bool.or_eq_true, Bool.not_eq_true]
    intro a b
    cases e : g a b
    · exact Or.inl rfl
    · right
      apply no_path_separated
      · intro he; subst b; exact h a (.edge e)
      · intro p; exact h a (.cons e p)

structure State (n : Nat) where
  workspace : WorkspaceId
  status : Vertex n → TaskStatus
  deps : Graph n
  readable : Vertex n → Bool
  manageable : Vertex n → Bool

def completed (status : TaskStatus) : Bool := decide (status = .completed)

def allDone (s : State n) (x : Vertex n) : Bool :=
  every fun y => !s.deps x y || completed (s.status y)

theorem allDone_correct (s : State n) (x : Vertex n) :
    allDone s x = true ↔ ∀ y, s.deps x y = true → s.status y = .completed := by
  simp only [allDone, every_eq, Bool.or_eq_true, Bool.not_eq_true, completed, decide_eq_true_eq]
  constructor
  · intro h y hy; rcases h y with hn | hc
    · simp [hy] at hn
    · exact hc
  · intro h y; cases e : s.deps x y
    · exact Or.inl rfl
    · exact Or.inr (h y e)

def eligible (p : TaskStatus) : Bool := decide (p = .waiting ∨ p = .ready)

def readyStatus (b : Bool) : TaskStatus := if b then .ready else .waiting

def normalize (s : State n) : State n := {s with status := fun x =>
  (if (eligible (s.status x) = true) then readyStatus (allDone s x) else s.status x)}

theorem completed_normalize (s : State n) (x : Vertex n) :
    completed ((normalize s).status x) = completed (s.status x) := by
  cases h : s.status x <;> cases b : allDone s x <;> simp [normalize, eligible, readyStatus, completed, h, b]

theorem allDone_normalize (s : State n) (x : Vertex n) :
    allDone (normalize s) x = allDone s x := by
  unfold allDone normalize
  change every (fun y => !s.deps x y || completed ((normalize s).status y)) = _
  simp only [completed_normalize]

def Valid (s : State n) : Prop :=
  Acyclic s.deps ∧ ∀ x, eligible (s.status x) = true →
    (s.status x = .ready ↔ allDone s x = true)

theorem normalize_valid (s : State n) (h : Acyclic s.deps) : Valid (normalize s) := by
  refine ⟨h, ?_⟩
  intro x hel
  rw [allDone_normalize]
  cases hs : s.status x <;> cases b : allDone s x <;>
    simp [normalize, eligible, readyStatus, hs, b] at hel ⊢

theorem normalize_ineligible (s : State n) (x : Vertex n) (h : eligible (s.status x) = false) :
    (normalize s).status x = s.status x := by simp [normalize, h]

def replaceDeps (s : State n) (x : Vertex n) (needs : List (Vertex n)) : State n :=
  {s with deps := fun a b => if a = x then decide (b ∈ needs) else s.deps a b}

def replaceStatus (s : State n) (x : Vertex n) (status : TaskStatus) : State n :=
  {s with status := fun y => if y = x then status else s.status y}

abbrev editable (p : TaskStatus) : Prop := p = .waiting ∨ p = .ready ∨ p = .blocked
abbrev targetLive (p : TaskStatus) : Prop := p ≠ .deleted ∧ p ≠ .canceled

def editGuard (s : State n) (x : Vertex n) (needs : List (Vertex n)) : Prop :=
  s.readable x = true ∧ s.manageable x = true ∧ editable (s.status x) ∧
  needs.length ≤ 20 ∧ needs.Nodup ∧ (∀ y ∈ needs, s.readable y = true ∧ targetLive (s.status y)) ∧
  Acyclic (replaceDeps s x needs).deps

def editGuardB (s : State n) (x : Vertex n) (needs : List (Vertex n)) : Bool :=
  s.readable x && s.manageable x && decide (editable (s.status x)) &&
  decide (needs.length ≤ 20) && decide needs.Nodup &&
  needs.all (fun y => s.readable y && decide (targetLive (s.status y))) &&
  acyclicB (replaceDeps s x needs).deps

theorem editGuardB_correct (s : State n) (x : Vertex n) (needs : List (Vertex n)) :
    editGuardB s x needs = true ↔ editGuard s x needs := by
  simp only [editGuardB, editGuard, Bool.and_eq_true, decide_eq_true_eq,
    List.all_eq_true, acyclicB_correct]
  simp only [and_assoc]

inductive Operation (n : Nat)
  | setNeeds (x : Vertex n) (needs : List (Vertex n))
  | complete (x : Vertex n) (authorizedClaim : Bool)
  | cancel (x : Vertex n)

/-- Claim verification is external to this dependency projection (F1). -/
abbrev completeGuard (s : State n) (x : Vertex n) (authorizedClaim : Bool) : Prop :=
  s.readable x = true ∧ authorizedClaim = true ∧ s.status x = .claimed

abbrev cancelGuard (s : State n) (x : Vertex n) : Prop :=
  s.readable x = true ∧ s.manageable x = true ∧
  s.status x ≠ .completed ∧ s.status x ≠ .canceled ∧ s.status x ≠ .deleted

def Legal (s : State n) : Operation n → Prop
  | .setNeeds x needs => editGuard s x needs
  | .complete x auth => completeGuard s x auth
  | .cancel x => cancelGuard s x

def raw (s : State n) : Operation n → State n
  | .setNeeds x needs => replaceDeps s x needs
  | .complete x _ => replaceStatus s x .completed
  | .cancel x => replaceStatus s x .canceled

def readyEvents (s t : State n) (x : Vertex n) : List EventKind :=
  if s.status x ≠ .ready ∧ t.status x = .ready then [.taskReady] else []

structure Result (n : Nat) where
  accepted : Bool
  after : State n
  events : Vertex n → List EventKind

/-- Normative raw effects: independent per-vertex constraints, not an
equality to the executable raw-state constructor. -/
def RawEffect (s : State n) (op : Operation n) (u : State n) : Prop :=
  u.workspace = s.workspace ∧ u.readable = s.readable ∧ u.manageable = s.manageable ∧
  match op with
  | .setNeeds x needs =>
    (∀ a b, a = x → (u.deps a b = true ↔ b ∈ needs)) ∧
    (∀ a b, a ≠ x → u.deps a b = s.deps a b) ∧ u.status = s.status
  | .complete x _ =>
    u.deps = s.deps ∧ u.status x = .completed ∧
    (∀ y, y ≠ x → u.status y = s.status y)
  | .cancel x =>
    u.deps = s.deps ∧ u.status x = .canceled ∧
    (∀ y, y ≠ x → u.status y = s.status y)

theorem raw_satisfies (s : State n) (op : Operation n) : RawEffect s op (raw s op) := by
  cases op <;> simp [RawEffect, raw, replaceDeps, replaceStatus]
  · exact ⟨fun _ _ h hn => False.elim (hn h), fun _ _ hn h => False.elim (hn h)⟩
  all_goals exact fun _ hn h => False.elim (hn h)

theorem raw_unique (s : State n) (op : Operation n) (u : State n)
    (h : RawEffect s op u) : u = raw s op := by
  rcases h with ⟨hw, hr, hm, h⟩
  cases u with
  | mk workspace status deps readable manageable =>
    cases hw; cases hr; cases hm
    cases op with
    | setNeeds x needs =>
      rcases h with ⟨h1, h2, h3⟩
      cases h3
      simp only [raw, replaceDeps]
      congr
      funext a b
      by_cases ha : a = x
      · have hb := h1 a b ha
        subst a
        cases e : deps x b <;> simp [e] at hb ⊢
        · exact hb
        · exact hb
      · simpa [ha] using h2 a b ha
    | complete x _ =>
      rcases h with ⟨h1, h2, h3⟩
      cases h1
      simp only [raw, replaceStatus]
      congr
      funext y
      by_cases hy : y = x
      · simpa [hy] using h2
      · simpa [hy] using h3 y hy
    | cancel x =>
      rcases h with ⟨h1, h2, h3⟩
      cases h1
      simp only [raw, replaceStatus]
      congr
      funext y
      by_cases hy : y = x
      · simpa [hy] using h2
      · simpa [hy] using h3 y hy

/-- Normative readiness: only waiting/ready may change, and the post-status
must be the unique waiting/ready value determined by prerequisite completion.
This predicate does not call normalize, readyStatus, or allDone. -/
def NormEffect (u t : State n) : Prop :=
  t.workspace = u.workspace ∧ t.readable = u.readable ∧
  t.manageable = u.manageable ∧ t.deps = u.deps ∧
  ∀ x, (eligible (u.status x) = false → t.status x = u.status x) ∧
    (eligible (u.status x) = true →
      (t.status x = .ready ↔ ∀ y, u.deps x y = true → u.status y = .completed) ∧
      (t.status x = .waiting ∨ t.status x = .ready))

theorem normalize_satisfies (s : State n) : NormEffect s (normalize s) := by
  refine ⟨rfl, rfl, rfl, rfl, ?_⟩
  intro x; constructor
  · exact normalize_ineligible s x
  · intro h
    rw [← allDone_correct]
    cases e : allDone s x <;> simp [normalize, h, readyStatus, e]

theorem normalize_unique (u t : State n) (h : NormEffect u t) : t = normalize u := by
  rcases h with ⟨hw, hr, hm, hd, hs⟩
  cases t with
  | mk workspace status deps readable manageable =>
    cases hw; cases hr; cases hm; cases hd
    simp only [normalize]
    congr
    funext x
    rcases hs x with ⟨hn, hy⟩
    cases he : eligible (u.status x)
    · simpa [he] using hn he
    · have h := hy he
      rw [← allDone_correct] at h
      cases e : allDone u x
      · have hnr : status x ≠ .ready := fun hr => by simp [e] at h; exact h.1 hr
        have hw := h.2.resolve_right hnr
        simpa [he, e, readyStatus] using hw
      · have hr : status x = .ready := h.1.mpr e
        simp [he, e, readyStatus, hr]

/-- Independent transition relation, with separately stated event condition.
Only task.ready is projected here; the product emits other event kinds too.
Per-task lists preserve exact multiplicity, not cross-task sequence. -/
inductive Relation (s : State n) (op : Operation n) : Result n → Prop
  | denied : ¬ Legal s op → Relation s op ⟨false, s, fun _ => []⟩
  | allowed (r : Result n) : Legal s op → r.accepted = true →
      (∃ u, RawEffect s op u ∧ NormEffect u r.after) →
      (∀ x, (s.status x ≠ .ready ∧ r.after.status x = .ready →
               r.events x = [.taskReady]) ∧
            (¬ (s.status x ≠ .ready ∧ r.after.status x = .ready) →
               r.events x = [])) →
      Relation s op r

def guardB (s : State n) : Operation n → Bool
  | .setNeeds x needs => editGuardB s x needs
  | .complete x auth => decide (completeGuard s x auth)
  | .cancel x => decide (cancelGuard s x)

theorem guard_correct (s : State n) (op : Operation n) :
    guardB s op = true ↔ Legal s op := by
  cases op <;> simp [guardB, Legal, editGuardB_correct]

def step (s : State n) (op : Operation n) : Result n :=
  if guardB s op then
    let t := normalize (raw s op)
    ⟨true, t, readyEvents s t⟩
  else ⟨false, s, fun _ => []⟩

theorem step_sound (s : State n) (op : Operation n) : Relation s op (step s op) := by
  cases h : guardB s op
  · simp only [step, h, Bool.false_eq_true, ↓reduceIte]
    apply Relation.denied
    intro hl
    have := (guard_correct s op).mpr hl
    simp [h] at this
  · simp only [step, h, ↓reduceIte]
    refine Relation.allowed _ ((guard_correct s op).mp h) rfl ⟨raw s op, raw_satisfies s op, normalize_satisfies _⟩ ?_
    intro x; constructor <;> intro hx
    · exact if_pos hx
    · exact if_neg hx

theorem step_complete (s : State n) (op : Operation n) (r : Result n)
    (h : Relation s op r) : r = step s op := by
  cases h with
  | denied h =>
    have hb : guardB s op = false := by
      cases h' : guardB s op
      · rfl
      · exact False.elim (h ((guard_correct s op).mp h'))
    simp [step, hb]
  | allowed r hl ha hs he =>
    have hb := (guard_correct s op).mpr hl
    rcases hs with ⟨u, hraw, hnorm⟩
    have heq := raw_unique s op u hraw
    subst u
    have hs := normalize_unique _ _ hnorm
    cases r with
    | mk acc after events =>
      cases ha; cases hs
      simp only [step, hb, ↓reduceIte]
      congr
      funext x
      by_cases hx : s.status x ≠ .ready ∧ (normalize (raw s op)).status x = .ready
      · have := (he x).1 hx
        simpa [readyEvents, hx] using this
      · have := (he x).2 hx
        simpa [readyEvents, hx] using this

theorem step_preserves_valid (s : State n) (op : Operation n) (hv : Valid s) :
    Valid (step s op).after := by
  cases h : guardB s op
  · simpa [step, h] using hv
  · simp only [step, h, ↓reduceIte]
    apply normalize_valid
    have hl := (guard_correct s op).mp h
    cases op with
    | setNeeds x needs => exact hl.2.2.2.2.2.2
    | complete x auth => exact hv.1
    | cancel x => exact hv.1

theorem step_ready_requires_completed (s : State n) (op : Operation n)
    (hv : Valid s) (x y : Vertex n) (hr : (step s op).after.status x = .ready)
    (he : (step s op).after.deps x y = true) :
    (step s op).after.status y = .completed := by
  have h := (step_preserves_valid s op hv).2 x (by simp [eligible, hr])
  exact (allDone_correct _ x).mp (h.mp hr) y he

theorem denied_no_effect (s : State n) (op : Operation n) (h : ¬ Legal s op) :
    (step s op).after = s ∧ (step s op).events = fun _ => [] := by
  have h' : Relation s op ⟨false, s, fun _ => []⟩ := Relation.denied h
  have hr := step_complete s op _ h'
  rw [←hr]
  exact ⟨rfl, rfl⟩

theorem terminal_edit_denied (s : State n) (x : Vertex n) (needs : List (Vertex n))
    (h : ¬ editable (s.status x)) :
    (step s (.setNeeds x needs)).after = s := by
  exact (denied_no_effect s (.setNeeds x needs) (fun hl : editGuard s x needs => h hl.2.2.1)).1

theorem ready_events_exact (s : State n) (op : Operation n) (x : Vertex n) :
    ((step s op).events x = [.taskReady] ↔
      s.status x ≠ .ready ∧ (step s op).after.status x = .ready) ∧
    ((step s op).events x = [] ↔
      ¬ (s.status x ≠ .ready ∧ (step s op).after.status x = .ready)) := by
  cases h : guardB s op
  · simp [step, h]
  · by_cases hx : s.status x ≠ .ready ∧ (normalize (raw s op)).status x = .ready
    · simp [step, h, readyEvents, hx]
    · simp [step, h, readyEvents, hx]

theorem blocked_dependent_stays_blocked (s : State n) (op : Operation n)
    (x : Vertex n) (h : s.status x = .blocked)
    (notCanceled : ∀ y, op = .cancel y → x ≠ y) :
    (step s op).after.status x = .blocked := by
  cases hb : guardB s op
  · simpa [step, hb] using h
  · simp only [step, hb, ↓reduceIte]
    have hr : (raw s op).status x = .blocked := by
      cases op with
      | setNeeds y needs => exact h
      | complete y auth =>
        have hc : completeGuard s y auth := (guard_correct s (.complete y auth)).mp hb
        have hn : x ≠ y := by intro he; subst y; simp [completeGuard, h] at hc
        simpa [raw, replaceStatus, hn] using h
      | cancel y =>
        have hn := notCanceled y rfl
        simp [raw, replaceStatus, hn, h]
    rw [normalize_ineligible _ x (by simp [hr, eligible]), hr]

theorem opposing_edits_not_both_accepted (s : State n) (a b : Vertex n)
    (ha : a ≠ b) (hv : Valid s) :
    ¬ ((step s (.setNeeds a [b])).accepted = true ∧
      (step (step s (.setNeeds a [b])).after (.setNeeds b [a])).accepted = true) := by
  intro h
  cases e1 : guardB s (.setNeeds a [b])
  · simp [step, e1] at h
  · let mid := (step s (.setNeeds a [b])).after
    have hab : mid.deps a b = true := by simp [mid, step, e1, normalize, raw, replaceDeps]
    have hv2 := step_preserves_valid mid (.setNeeds b [a]) (step_preserves_valid s _ hv)
    cases e2 : guardB mid (.setNeeds b [a])
    · have h2 : (step mid (.setNeeds b [a])).accepted = true := h.2
      simp [step, e2] at h2
    · have hab2 : (step mid (.setNeeds b [a])).after.deps a b = true := by
        simpa [step, e2, normalize, raw, replaceDeps, ha] using hab
      have hba2 : (step mid (.setNeeds b [a])).after.deps b a = true := by
        simp [step, e2, normalize, raw, replaceDeps]
      exact hv2.1 a (.cons hab2 (.edge hba2))

theorem canceled_prerequisite_never_ready (s : State n) (op : Operation n)
    (hv : Valid s) (x y : Vertex n)
    (edge : (step s op).after.deps x y = true)
    (hc : (step s op).after.status y = .canceled) :
    (step s op).after.status x ≠ .ready := by
  intro hr
  have hd := step_ready_requires_completed s op hv x y hr edge
  rw [hc] at hd
  contradiction

theorem terminal_unchanged (s : State n) (op : Operation n) (x : Vertex n)
    (h : s.status x = .completed ∨ s.status x = .canceled ∨ s.status x = .deleted) :
    (step s op).after.status x = s.status x := by
  cases hb : guardB s op
  · simp [step, hb]
  · simp only [step, hb, ↓reduceIte]
    have hr : (raw s op).status x = s.status x := by
      cases op with
      | setNeeds y needs => rfl
      | complete y auth =>
        have hc : completeGuard s y auth := (guard_correct s (.complete y auth)).mp hb
        have hn : x ≠ y := by
          intro he; subst y
          rcases h with hh | hh | hh <;> simp [completeGuard, hh] at hc
        simp [raw, replaceStatus, hn]
      | cancel y =>
        have hc : cancelGuard s y := (guard_correct s (.cancel y)).mp hb
        have hn : x ≠ y := by
          intro he; subst y
          rcases h with hh | hh | hh <;> simp [cancelGuard, hh] at hc
        simp [raw, replaceStatus, hn]
    rw [normalize_ineligible _ x (by rw [hr]; rcases h with hh | hh | hh <;> simp [hh, eligible]), hr]

def run (s : State n) : List (Operation n) → State n
  | [] => s
  | op :: rest => run (step s op).after rest

theorem run_preserves_valid (s : State n) (ops : List (Operation n)) (hv : Valid s) :
    Valid (run s ops) := by
  induction ops generalizing s with
  | nil => exact hv
  | cons op rest ih => exact ih _ (step_preserves_valid s op hv)

end Plasma.Dependencies
