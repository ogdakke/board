import Spec.Core

/-!
F1: abstract, committed single-task lease transition system.
Times are logical milliseconds, token identifiers are symbolic equality
classes (never actual credentials). Current role/scope/channel authority
snapshots are explicit inputs to the model. C3's policy implementation and
C4's transaction, clock and physical storage primitives are assumptions.
-/
namespace Plasma.Leases

-- Core derives DecidableEq; use it for exact current-caller membership,
-- rather than assume that a separately derived BEq is lawful.
private def callerMemDecidable (c : Caller) (xs : List Caller) : Decidable (c ∈ xs) :=
  match xs with
  | [] => isFalse (by simp)
  | x :: rest =>
      let _ : Decidable (c ∈ rest) := callerMemDecidable c rest
      decidable_of_iff (c = x ∨ c ∈ rest) List.mem_cons.symm
local instance (c : Caller) (xs : List Caller) : Decidable (c ∈ xs) := callerMemDecidable c xs

inductive RenewRule
  | reset          -- C2 at be92f53 (old deadline may shorten)
  | nonShortening  -- explicit C2 amendment 22a014b (pending integration)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure State where
  workspace : WorkspaceId
  task : TaskId
  status : TaskStatus
  epoch : Epoch
  claim : Option Claim
  assigned : Option ActorId
  workers : List Caller
  managers : List Caller
  deleters : List Caller
  lastWall : LogicalTime
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Proof where
  epoch : Epoch
  token : TokenId
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive WorkAction
  | renew (lease : Nat)
  | release | complete | fail | block
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Operation
  | claim (caller : Caller) (token : TokenId) (lease : Nat)
  | work (caller : Caller) (proof : Proof) (action : WorkAction)
  | expire (expectedEpoch : Epoch)
  | cancel (caller : Caller)
  | deleteRoot (caller : Caller)
  | revoke (caller : Caller) -- trusted authority transition, not an API command
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Accepted
  | acquired (claim : Claim)
  | recovered (claim : Claim)
  | renewed (deadline : LogicalTime)
  | released | completed | failed | blocked | expired | canceled
  | deleted | revoked
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Denied
  | forbidden | invalidLease | taskAssigned | taskClaimed
  | taskWaiting | taskBlocked | taskFinished | claimLost | rootNotFound
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Observation
  | accepted (value : Accepted)
  | denied (reason : Denied)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Success where
  after : State
  value : Accepted
  events : List EventKind
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Result where
  after : State
  observation : Observation
  events : List EventKind
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def valid (s : State) : Prop :=
  match s.claim with
  | none => s.status ≠ .claimed
  | some c => s.status = .claimed ∧ c.epoch = s.epoch ∧ 0 < c.epoch

abbrev decisionTime (s : State) (sample : LogicalTime) :=
  nextClock s.lastWall sample

abbrev leaseValid (lease : Nat) : Prop := 30000 ≤ lease ∧ lease ≤ 3600000
abbrev assignmentAllows (s : State) (caller : Caller) : Prop :=
  s.assigned = none ∨ s.assigned = some caller.actor
abbrev liveAt (s : State) (now : LogicalTime) (caller : Caller) (c : Claim) : Prop :=
  s.status = .claimed ∧ c.epoch = s.epoch ∧ caller ∈ s.workers ∧
  c.actor = caller.actor ∧ now < c.«until»
abbrev matchesProof (c : Claim) (p : Proof) : Prop :=
  p.epoch = c.epoch ∧ p.token = c.token
abbrev canWork (s : State) (now : LogicalTime) (caller : Caller) (p : Proof) (c : Claim) : Prop :=
  liveAt s now caller c ∧ matchesProof c p
abbrev expiredAt (s : State) (now : LogicalTime) (c : Claim) : Prop :=
  s.status = .claimed ∧ c.epoch = s.epoch ∧ c.«until» ≤ now
abbrev actionValid (a : WorkAction) : Prop :=
  match a with
  | .renew lease => leaseValid lease
  | _ => True
instance (a : WorkAction) : Decidable (actionValid a) := by
  cases a <;> unfold actionValid <;> infer_instance
abbrev claimAuthorized (s : State) (caller : Caller) (lease : Nat) : Prop :=
  caller ∈ s.workers ∧ leaseValid lease
abbrev canCancel (s : State) (caller : Caller) : Prop :=
  caller ∈ s.managers ∧ s.status ≠ .completed ∧ s.status ≠ .canceled ∧ s.status ≠ .deleted
abbrev canDelete (s : State) (caller : Caller) : Prop :=
  caller ∈ s.deleters ∧ s.status ≠ .deleted

def renewDeadline (rule : RenewRule) (current now lease : Nat) : Nat :=
  match rule with
  | .reset => now + lease
  | .nonShortening => max current (now + lease)

def newClaim (s : State) (now : Nat) (caller : Caller) (token lease : Nat) : Claim :=
  ⟨caller.actor, s.epoch + 1, token, now + lease⟩

def takeClaim (s : State) (now : Nat) (caller : Caller) (token lease : Nat) (expired : Bool) : Success :=
  let c := newClaim s now caller token lease
  ⟨{ s with status := .claimed, epoch := c.epoch, claim := some c, lastWall := now },
    .acquired c, if expired then [.taskExpired, .taskClaimed] else [.taskClaimed]⟩

def recoverClaim (s : State) (now : Nat) (c : Claim) : Success :=
  ⟨{ s with lastWall := now }, .recovered c, []⟩

def clearClaim (s : State) (now : Nat) (status : TaskStatus) (value : Accepted) (event : EventKind) : Success :=
  ⟨{ s with status, claim := none, lastWall := now }, value, [event]⟩

def workResult (rule : RenewRule) (s : State) (now : Nat) (c : Claim) (action : WorkAction) : Success :=
  match action with
  | .renew lease =>
      let deadline := renewDeadline rule c.«until» now lease
      ⟨{ s with claim := some { c with «until» := deadline }, lastWall := now },
        .renewed deadline, if deadline = c.«until» then [] else [.taskRenewed]⟩
  | .release => clearClaim s now .ready .released .taskReleased
  | .complete => clearClaim s now .completed .completed .taskCompleted
  | .fail => clearClaim s now .failed .failed .taskFailed
  | .block => clearClaim s now .blocked .blocked .taskBlocked

def revokeResult (s : State) (now : Nat) (caller : Caller) : Success :=
  ⟨{ s with workers := s.workers.filter (fun x => decide (x ≠ caller)),
            managers := s.managers.filter (fun x => decide (x ≠ caller)),
            deleters := s.deleters.filter (fun x => decide (x ≠ caller)), lastWall := now }, .revoked, []⟩

/-- Independent relational specification of legal successful observations.
It does not invoke the executable decision procedure below. -/
inductive Good (rule : RenewRule) (s : State) (now : LogicalTime) : Operation → Success → Prop
  | ready {caller token lease} :
      claimAuthorized s caller lease → assignmentAllows s caller →
      s.status = .ready → s.claim = none →
      Good rule s now (.claim caller token lease) (takeClaim s now caller token lease false)
  | reclaimed {caller token lease c} :
      claimAuthorized s caller lease → assignmentAllows s caller →
      s.claim = some c → expiredAt s now c →
      Good rule s now (.claim caller token lease) (takeClaim s now caller token lease true)
  | recovered {caller token lease c} :
      claimAuthorized s caller lease → s.claim = some c →
      liveAt s now caller c → c.token = token →
      Good rule s now (.claim caller token lease) (recoverClaim s now c)
  | work {caller p action c} :
      s.claim = some c → canWork s now caller p c → actionValid action →
      Good rule s now (.work caller p action) (workResult rule s now c action)
  | expire {epoch c} :
      s.claim = some c → expiredAt s now c → epoch = c.epoch →
      Good rule s now (.expire epoch) (clearClaim s now .ready .expired .taskExpired)
  | cancel {caller} :
      canCancel s caller →
      Good rule s now (.cancel caller) (clearClaim s now .canceled .canceled .taskCanceled)
  | delete {caller} :
      canDelete s caller →
      Good rule s now (.deleteRoot caller) (clearClaim s now .deleted .deleted .rootDeleted)
  | revoke {caller} :
      Good rule s now (.revoke caller) (revokeResult s now caller)

/-- Executable decision procedure: finite inspection of one persisted claim slot
and the current authority snapshot. No search over symbolic actors or epochs. -/
def decideGood (rule : RenewRule) (s : State) (now : LogicalTime) (op : Operation) : Option Success :=
  match op with
  | .claim caller token lease =>
      if claimAuthorized s caller lease then
        match s.claim with
        | none =>
            if s.status = .ready ∧ assignmentAllows s caller then
              some (takeClaim s now caller token lease false)
            else none
        | some c =>
            if liveAt s now caller c ∧ c.token = token then some (recoverClaim s now c)
            else if expiredAt s now c ∧ assignmentAllows s caller then
              some (takeClaim s now caller token lease true)
            else none
      else none
  | .work caller p action =>
      match s.claim with
      | none => none
      | some c =>
          if canWork s now caller p c ∧ actionValid action then
            some (workResult rule s now c action)
          else none
  | .expire epoch =>
      match s.claim with
      | none => none
      | some c =>
          if expiredAt s now c ∧ epoch = c.epoch then
            some (clearClaim s now .ready .expired .taskExpired)
          else none
  | .cancel caller =>
      if canCancel s caller then some (clearClaim s now .canceled .canceled .taskCanceled) else none
  | .deleteRoot caller =>
      if canDelete s caller then some (clearClaim s now .deleted .deleted .rootDeleted) else none
  | .revoke caller => some (revokeResult s now caller)

/-- A live and expired claim cannot coincide at a single authoritative time. -/
theorem live_not_expired {s now caller c} (h : liveAt s now caller c) :
    ¬ expiredAt s now c := by
  intro e
  exact Nat.not_lt_of_ge e.2.2 h.2.2.2.2

theorem decideGood_sound {rule s now op r} (h : decideGood rule s now op = some r) :
    Good rule s now op r := by
  cases op with
  | claim caller token lease =>
      simp only [decideGood] at h
      split at h
      next ha =>
        split at h
        next hs =>
          split at h
          next hr =>
            cases h
            exact .ready ha hr.2 hr.1 hs
          next => contradiction
        next c hs =>
          split at h
          next hl =>
            cases h
            exact .recovered ha hs hl.1 hl.2
          next _ =>
            split at h
            next he =>
              cases h
              exact .reclaimed ha he.2 hs he.1
            next => contradiction
      next => contradiction
  | work caller p action =>
      simp only [decideGood] at h
      split at h
      next => contradiction
      next c hs =>
        split at h
        next hw =>
          cases h
          exact .work hs hw.1 hw.2
        next => contradiction
  | expire epoch =>
      simp only [decideGood] at h
      split at h
      next => contradiction
      next c hs =>
        split at h
        next he =>
          cases h
          exact .expire hs he.1 he.2
        next => contradiction
  | cancel caller =>
      simp only [decideGood] at h
      split at h
      next hc =>
        cases h
        exact .cancel hc
      next => contradiction
  | deleteRoot caller =>
      simp only [decideGood] at h
      split at h
      next hd =>
        cases h
        exact .delete hd
      next => contradiction
  | revoke caller =>
      simp only [decideGood] at h
      cases h
      exact .revoke

theorem decideGood_complete {rule s now op r} (h : Good rule s now op r) :
    decideGood rule s now op = some r := by
  cases h with
  | ready ha hz hs hn => simp [decideGood, ha, hz, hs, hn]
  | reclaimed ha hz hc he =>
      rename_i caller token lease c
      have hn : ¬ (liveAt s now caller c ∧ c.token = token) := fun hl => live_not_expired hl.1 he
      simp only [decideGood, if_pos ha, hc, if_neg hn, if_pos (And.intro he hz)]
  | recovered ha hc hl ht => simp only [decideGood, if_pos ha, hc, if_pos (And.intro hl ht)]
  | work hc hw hv => simp only [decideGood, hc, if_pos (And.intro hw hv)]
  | expire hc he hx => simp only [decideGood, hc, if_pos (And.intro he hx)]
  | cancel hc => simp [decideGood, hc]
  | delete hd => simp [decideGood, hd]
  | revoke => rfl

/-- Denial classification in the abstract model. If several guards are false,
this fixes an explicit precedence; hidden objects and detailed C3 denial
mapping belong to F3 and H1/F14 rather than this lease-only specification. -/
def denialReason (s : State) (now : Nat) (op : Operation) : Denied :=
  match op with
  | .claim caller _ lease =>
      if caller ∉ s.workers then .forbidden
      else if s.status = .deleted then .rootNotFound
      else if ¬ leaseValid lease then .invalidLease
      else if s.status = .claimed ∧ s.claim.any (fun c => decide (now < c.«until»)) = true then .taskClaimed
      else if ¬ assignmentAllows s caller then .taskAssigned
      else if s.status = .waiting then .taskWaiting
      else if s.status = .blocked then .taskBlocked
      else .taskFinished
  | .work caller _ action =>
      if caller ∉ s.workers then .forbidden
      else if s.status = .deleted then .rootNotFound
      else if ¬ actionValid action then .invalidLease
      else .claimLost
  | .expire _ => .claimLost
  | .cancel caller =>
      if caller ∉ s.managers then .forbidden
      else if s.status = .deleted then .rootNotFound
      else .taskFinished
  | .deleteRoot caller => if caller ∉ s.deleters then .forbidden else .rootNotFound
  | .revoke _ => .forbidden -- unreachable: trusted revocation is always enabled

/-- Normative, independent observable-denial relation. Cases name the
precedence guards rather than requiring equality to the classifier. --/
def DenialLegal (s : State) (now : Nat) (op : Operation) (reason : Denied) : Prop :=
  match op with
  | .claim caller _ lease =>
      let authorized := caller ∈ s.workers
      let liveRoot := s.status ≠ .deleted
      let validLease := leaseValid lease
      let busy := s.status = .claimed ∧ s.claim.any (fun c => decide (now < c.«until»)) = true
      let assigned := assignmentAllows s caller
      match reason with
      | .forbidden => ¬ authorized
      | .rootNotFound => authorized ∧ ¬ liveRoot
      | .invalidLease => authorized ∧ liveRoot ∧ ¬ validLease
      | .taskClaimed => authorized ∧ liveRoot ∧ validLease ∧ busy
      | .taskAssigned => authorized ∧ liveRoot ∧ validLease ∧ ¬ busy ∧ ¬ assigned
      | .taskWaiting => authorized ∧ liveRoot ∧ validLease ∧ ¬ busy ∧ assigned ∧ s.status = .waiting
      | .taskBlocked => authorized ∧ liveRoot ∧ validLease ∧ ¬ busy ∧ assigned ∧
          s.status ≠ .waiting ∧ s.status = .blocked
      | .taskFinished => authorized ∧ liveRoot ∧ validLease ∧ ¬ busy ∧ assigned ∧
          s.status ≠ .waiting ∧ s.status ≠ .blocked
      | .claimLost => False
  | .work caller _ action =>
      match reason with
      | .forbidden => caller ∉ s.workers
      | .rootNotFound => caller ∈ s.workers ∧ s.status = .deleted
      | .invalidLease => caller ∈ s.workers ∧ s.status ≠ .deleted ∧ ¬ actionValid action
      | .claimLost => caller ∈ s.workers ∧ s.status ≠ .deleted ∧ actionValid action
      | _ => False
  | .expire _ => reason = .claimLost
  | .cancel caller =>
      match reason with
      | .forbidden => caller ∉ s.managers
      | .rootNotFound => caller ∈ s.managers ∧ s.status = .deleted
      | .taskFinished => caller ∈ s.managers ∧ s.status ≠ .deleted
      | _ => False
  | .deleteRoot caller =>
      match reason with
      | .forbidden => caller ∉ s.deleters
      | .rootNotFound => caller ∈ s.deleters
      | _ => False
  | .revoke _ => reason = .forbidden -- no legal rejection because Good always holds

theorem denialReason_sound (s now op) :
    DenialLegal s now op (denialReason s now op) := by
  cases op with
  | claim caller token lease =>
      by_cases ha : caller ∈ s.workers
      · by_cases hd : s.status = .deleted
        · simp [denialReason, DenialLegal, ha, hd]
        · by_cases hv : leaseValid lease
          · by_cases hb : s.status = .claimed ∧ s.claim.any (fun c => decide (now < c.«until»)) = true
            · simp [denialReason, DenialLegal, ha, hd, hv, hb]
              exact hv
            · by_cases hz : assignmentAllows s caller
              · by_cases hw : s.status = .waiting
                · simp only [denialReason, if_neg (not_not_intro ha), if_neg hd,
                      if_neg (not_not_intro hv), if_neg hb, if_neg (not_not_intro hz), if_pos hw]
                  exact ⟨ha, hd, hv, hb, hz, hw⟩
                · by_cases hk : s.status = .blocked
                  · simp only [denialReason, if_neg (not_not_intro ha), if_neg hd,
                        if_neg (not_not_intro hv), if_neg hb, if_neg (not_not_intro hz), if_neg hw, if_pos hk]
                    exact ⟨ha, hd, hv, hb, hz, hw, hk⟩
                  · simp only [denialReason, if_neg (not_not_intro ha), if_neg hd,
                        if_neg (not_not_intro hv), if_neg hb, if_neg (not_not_intro hz), if_neg hw, if_neg hk]
                    exact ⟨ha, hd, hv, hb, hz, hw, hk⟩
              · simp only [denialReason, if_neg (not_not_intro ha), if_neg hd,
                    if_neg (not_not_intro hv), if_neg hb, if_pos hz]
                exact ⟨ha, hd, hv, hb, hz⟩
          · simp [denialReason, DenialLegal, ha, hd, hv]
      · simp [denialReason, DenialLegal, ha]
  | work caller p action =>
      by_cases ha : caller ∈ s.workers
      · by_cases hd : s.status = .deleted
        · simp [denialReason, DenialLegal, ha, hd]
        · by_cases hv : actionValid action <;> simp [denialReason, DenialLegal, ha, hd, hv]
      · simp [denialReason, DenialLegal, ha]
  | expire => rfl
  | cancel caller =>
      by_cases ha : caller ∈ s.managers
      · by_cases hd : s.status = .deleted <;> simp [denialReason, DenialLegal, ha, hd]
      · simp [denialReason, DenialLegal, ha]
  | deleteRoot caller =>
      by_cases ha : caller ∈ s.deleters <;> simp [denialReason, DenialLegal, ha]
  | revoke => rfl

theorem denialReason_complete {s now op reason} (h : DenialLegal s now op reason) :
    reason = denialReason s now op := by
  cases op <;> cases reason <;>
    simp_all [DenialLegal, denialReason]
  all_goals split <;> simp_all


def step (rule : RenewRule) (sample : LogicalTime) (s : State) (op : Operation) : Result :=
  let now := decisionTime s sample
  match decideGood rule s now op with
  | some r => ⟨r.after, .accepted r.value, r.events⟩
  | none => ⟨s, .denied (denialReason s now op), []⟩

/-- Relational specification includes rejected operations and their observations,
with no state mutation or event even when the failure was observable. -/
def Relation (rule : RenewRule) (sample : LogicalTime) (s : State) (op : Operation) (r : Result) : Prop :=
  let now := decisionTime s sample
  (∃ g, Good rule s now op g ∧ r = ⟨g.after, .accepted g.value, g.events⟩) ∨
    ((∀ g, ¬ Good rule s now op g) ∧
      ∃ reason, DenialLegal s now op reason ∧ r = ⟨s, .denied reason, []⟩)

theorem step_sound (rule sample s op) : Relation rule sample s op (step rule sample s op) := by
  simp only [Relation, step]
  split
  next r h => exact Or.inl ⟨r, decideGood_sound h, rfl⟩
  next h =>
    exact Or.inr ⟨fun g hg => by rw [decideGood_complete hg] at h; contradiction,
      denialReason s (decisionTime s sample) op, denialReason_sound _ _ _, rfl⟩

theorem step_complete {rule sample s op r} (h : Relation rule sample s op r) :
    r = step rule sample s op := by
  unfold Relation at h
  rcases h with ⟨g, hg, rfl⟩ | ⟨hn, reason, hd, rfl⟩
  · simp [step, decideGood_complete hg]
  · rw [denialReason_complete hd]
    simp only [step]
    split
    next g hg => exact False.elim (hn g (decideGood_sound hg))
    next => rfl


/-- Effective authority is current, bound to the task's one slot, not a
persisted claim status alone. A stale claim row can remain after its deadline. -/
def effectiveAuthority (s : State) (sample : LogicalTime) (caller : Caller) (p : Proof) : Prop :=
  ∃ c, s.claim = some c ∧ canWork s (decisionTime s sample) caller p c

/-- Two effective authorities for one task at the same decision time cannot
differ in actor or fencing proof. Distinct currently authorized principals
acting as the same actor with the very same opaque proof are intentionally
not claimed to be distinguishable here (C3 is responsible for that binding). -/
theorem exclusive_effective_authority {s sample a b pa pb}
    (ha : effectiveAuthority s sample a pa) (hb : effectiveAuthority s sample b pb) :
    a.actor = b.actor ∧ pa = pb := by
  rcases ha with ⟨ca, hca, hla, hpa⟩
  rcases hb with ⟨cb, hcb, hlb, hpb⟩
  have hc : ca = cb := Option.some.inj (hca.symm.trans hcb)
  subst cb
  have hactor : a.actor = b.actor := hla.2.2.2.1.symm.trans hlb.2.2.2.1
  have hpEpoch : pa.epoch = pb.epoch := hpa.1.trans hpb.1.symm
  have hpToken : pa.token = pb.token := hpa.2.trans hpb.2.symm
  refine ⟨hactor, ?_⟩
  cases pa <;> cases pb <;> simp_all

theorem effective_authority_epoch {s sample caller p} (h : effectiveAuthority s sample caller p) :
    p.epoch = s.epoch := by
  rcases h with ⟨c, _, hl, hp⟩
  exact hp.1.trans hl.2.1

theorem effective_authority_current {s sample caller p} (h : effectiveAuthority s sample caller p) :
    caller ∈ s.workers := by
  rcases h with ⟨_, _, hl, _⟩
  exact hl.2.2.1

/-- At equality (and after) work authority is lost even if cleanup has not
removed the persisted claim row. -/
theorem exact_deadline_no_authority {s sample caller p c}
    (hc : s.claim = some c) (ht : c.«until» ≤ decisionTime s sample) :
    ¬ effectiveAuthority s sample caller p := by
  intro h
  rcases h with ⟨other, ho, hl, _⟩
  have he := Option.some.inj (hc.symm.trans ho)
  subst other
  exact Nat.not_lt_of_ge ht hl.2.2.2.2

-- C4 committed logical clock prevents resurrection on a backward wall sample.
theorem committed_expiry_never_resurrects {s sample caller p c}
    (hc : s.claim = some c) (ht : c.«until» ≤ s.lastWall) :
    ¬ effectiveAuthority s sample caller p :=
  exact_deadline_no_authority hc (Nat.le_trans ht (clock_monotone _ _))

theorem absent_claim_no_authority {s sample caller p} (h : s.claim = none) :
    ¬ effectiveAuthority s sample caller p := by
  rintro ⟨c, hc, _⟩
  simp [h] at hc

theorem deleted_root_no_authority {s sample caller p} (h : s.status = .deleted) :
    ¬ effectiveAuthority s sample caller p := by
  rintro ⟨c, _, hl, _⟩
  have hs : s.status = .claimed := hl.1
  rw [h] at hs
  contradiction

theorem good_valid {rule s now op r} (h : Good rule s now op r) (hv : valid s) :
    valid r.after := by
  cases h with
  | ready => simp [takeClaim, newClaim, valid]
  | reclaimed => simp [takeClaim, newClaim, valid]
  | recovered _ hc _ _ => simpa [recoverClaim, valid] using hv
  | work hc hw ha =>
      rename_i caller p action c
      cases action <;> simp [workResult, clearClaim, valid]
      simp [valid, hc] at hv
      exact hv
  | expire => simp [clearClaim, valid]
  | cancel => simp [clearClaim, valid]
  | delete => simp [clearClaim, valid]
  | revoke => simpa [revokeResult, valid] using hv

theorem good_epoch_monotone {rule s now op r} (h : Good rule s now op r) :
    s.epoch ≤ r.after.epoch := by
  cases h with
  | ready => simp [takeClaim, newClaim]
  | reclaimed => simp [takeClaim, newClaim]
  | recovered => simp [recoverClaim]
  | work hc hw ha =>
      rename_i caller p action c
      cases action <;> simp [workResult, clearClaim]
  | expire => simp [clearClaim]
  | cancel => simp [clearClaim]
  | delete => simp [clearClaim]
  | revoke => simp [revokeResult]

theorem good_clock_eq {rule s now op r} (h : Good rule s now op r) :
    r.after.lastWall = now := by
  cases h with
  | ready => rfl
  | reclaimed => rfl
  | recovered => rfl
  | work hc hw ha =>
      rename_i caller p action c
      cases action <;> rfl
  | expire => rfl
  | cancel => rfl
  | delete => rfl
  | revoke => rfl

theorem step_preserves_valid {rule sample s op} (hs : valid s) : valid (step rule sample s op).after := by
  rcases step_sound rule sample s op with ⟨g, hg, hr⟩ | ⟨_, _, _, hr⟩
  · rw [hr]; exact good_valid hg hs
  · rw [hr]; exact hs

theorem step_epoch_monotone (rule sample s op) : s.epoch ≤ (step rule sample s op).after.epoch := by
  rcases step_sound rule sample s op with ⟨g, hg, hr⟩ | ⟨_, _, _, hr⟩
  · rw [hr]; exact good_epoch_monotone hg
  · rw [hr]; exact Nat.le_refl _

theorem step_clock_monotone (rule sample s op) : s.lastWall ≤ (step rule sample s op).after.lastWall := by
  rcases step_sound rule sample s op with ⟨g, hg, hr⟩ | ⟨_, _, _, hr⟩
  · rw [hr]; exact (good_clock_eq hg).symm ▸ clock_monotone _ _
  · rw [hr]; exact Nat.le_refl _

theorem rejected_no_effect {rule sample s op reason}
    (h : (step rule sample s op).observation = .denied reason) :
    (step rule sample s op).after = s ∧ (step rule sample s op).events = [] := by
  rcases step_sound rule sample s op with ⟨g, _, hr⟩ | ⟨_, _, _, hr⟩
  · rw [hr] at h; contradiction
  · rw [hr]; exact ⟨rfl, rfl⟩

/-- Successful acquisition increments the epoch exactly once, including
same-actor reacquisition; recovery of the same active token is separate. -/
theorem acquisition_fresh_epoch {rule sample s op c}
    (h : (step rule sample s op).observation = .accepted (.acquired c)) :
    c.epoch = s.epoch + 1 ∧ (step rule sample s op).after.epoch = c.epoch := by
  rcases step_sound rule sample s op with ⟨g, hg, hr⟩ | ⟨_, _, _, hr⟩
  · rw [hr] at h ⊢
    cases hg with
    | ready => simp [takeClaim, newClaim] at h ⊢; cases h; simp
    | reclaimed => simp [takeClaim, newClaim] at h ⊢; cases h; simp
    | recovered => simp [recoverClaim] at h
    | work hc hw ha =>
        rename_i caller p action claim
        cases action <;> simp [workResult, clearClaim] at h
    | expire => simp [clearClaim] at h
    | cancel => simp [clearClaim] at h
    | delete => simp [clearClaim] at h
    | revoke => simp [revokeResult] at h
  · rw [hr] at h; contradiction

theorem explicit_reclaim {rule sample s caller token lease c}
    (ha : claimAuthorized s caller lease) (hz : assignmentAllows s caller)
    (hc : s.claim = some c) (he : expiredAt s (decisionTime s sample) c) :
    step rule sample s (.claim caller token lease) =
      let g := takeClaim s (decisionTime s sample) caller token lease true
      ⟨g.after, .accepted g.value, g.events⟩ := by
  have h := decideGood_complete (Good.reclaimed (rule := rule) (now := decisionTime s sample)
    (token := token) ha hz hc he)
  simp [step, h]

/-- At the deadline the exact old proof cannot renew even before cleanup;
with current authority, valid lease input, and extant claimed root the
observable failure is claimLost and no event. -/
theorem expired_renew_rejected {rule sample s caller p lease c}
    (hc : s.claim = some c) (hs : s.status = .claimed)
    (ha : caller ∈ s.workers) (hv : leaseValid lease)
    (ht : c.«until» ≤ decisionTime s sample) :
    step rule sample s (.work caller p (.renew lease)) =
      ⟨s, .denied .claimLost, []⟩ := by
  have hn : ¬ canWork s (decisionTime s sample) caller p c := fun h =>
    Nat.not_lt_of_ge ht h.1.2.2.2.2
  simp [step, decideGood, hc, hn, denialReason, ha, hs, hv]

theorem explicit_expire_once {rule sample s c}
    (hc : s.claim = some c) (he : expiredAt s (decisionTime s sample) c) :
    let r := step rule sample s (.expire c.epoch)
    r.events = [.taskExpired] ∧
      (step rule sample r.after (.expire c.epoch)).events = [] ∧
      (step rule sample r.after (.expire c.epoch)).observation = .denied .claimLost := by
  have h := decideGood_complete (Good.expire (rule := rule) (now := decisionTime s sample) hc he rfl)
  have hr : step rule sample s (.expire c.epoch) =
      let g := clearClaim s (decisionTime s sample) .ready .expired .taskExpired
      ⟨g.after, .accepted g.value, g.events⟩ := by simp [step, h]
  rw [hr]
  simp [step, clearClaim, decideGood, denialReason]

theorem revoked_caller_no_authority (rule sample s caller p laterSample) :
    ¬ effectiveAuthority (step rule sample s (.revoke caller)).after laterSample caller p := by
  intro h
  have hm := effective_authority_current h
  simp [step, decideGood, revokeResult, List.mem_filter] at hm

theorem delete_fences_claim {rule sample s caller}
    (hd : canDelete s caller) (anyCaller : Caller) (p : Proof) (laterSample : LogicalTime) :
    ¬ effectiveAuthority (step rule sample s (.deleteRoot caller)).after laterSample anyCaller p := by
  apply absent_claim_no_authority
  have h := decideGood_complete (Good.delete (rule := rule) (now := decisionTime s sample) hd)
  simp [step, h, clearClaim]

theorem nonshortening_deadline (current now lease : Nat) :
    current ≤ renewDeadline .nonShortening current now lease :=
  Nat.le_max_left _ _

theorem renew_never_changes_generation (rule s now c lease) :
    (workResult rule s now c (.renew lease)).after.epoch = s.epoch ∧
    ∃ updated, (workResult rule s now c (.renew lease)).after.claim = some updated ∧
      updated.epoch = c.epoch ∧ updated.actor = c.actor ∧ updated.token = c.token := by
  simp [workResult]

theorem nonshortening_renewal (s : State) (now : Nat) (c : Claim) (lease : Nat) :
    ∃ updated, (workResult .nonShortening s now c (.renew lease)).after.claim = some updated ∧
      c.«until» ≤ updated.«until» := by
  exact ⟨{ c with «until» := renewDeadline .nonShortening c.«until» now lease }, rfl,
    nonshortening_deadline _ _ _⟩

theorem unchanged_renewal_no_event {rule s now c lease}
    (h : renewDeadline rule c.«until» now lease = c.«until») :
    (workResult rule s now c (.renew lease)).events = [] := by
  simp [workResult, h]

abbrev Command := LogicalTime × Operation

def run (rule : RenewRule) (s : State) : List Command → State
  | [] => s
  | (sample, op) :: rest => run rule (step rule sample s op).after rest

theorem run_preserves_valid (rule s trace) (h : valid s) : valid (run rule s trace) := by
  induction trace generalizing s with
  | nil => exact h
  | cons cmd rest ih =>
      rcases cmd with ⟨sample, op⟩
      exact ih _ (step_preserves_valid h)

theorem run_epoch_monotone (rule s trace) : s.epoch ≤ (run rule s trace).epoch := by
  induction trace generalizing s with
  | nil => exact Nat.le_refl _
  | cons cmd rest ih =>
      rcases cmd with ⟨sample, op⟩
      exact Nat.le_trans (step_epoch_monotone rule sample s op) (ih _)

theorem run_clock_monotone (rule s trace) : s.lastWall ≤ (run rule s trace).lastWall := by
  induction trace generalizing s with
  | nil => exact Nat.le_refl _
  | cons cmd rest ih =>
      rcases cmd with ⟨sample, op⟩
      exact Nat.le_trans (step_clock_monotone rule sample s op) (ih _)

/-- An epoch from the pre-acquisition state can never become effective again
in any length legal sequential history after the next acquisition, even if
the same actor and symbolic token are reused. -/
theorem stale_epoch_fenced_forever {rule sample s op c}
    (h : (step rule sample s op).observation = .accepted (.acquired c))
    (p : Proof) (old : p.epoch ≤ s.epoch) (trace : List Command)
    (laterSample : LogicalTime) (caller : Caller) :
    ¬ effectiveAuthority (run rule (step rule sample s op).after trace) laterSample caller p := by
  intro he
  have hn := acquisition_fresh_epoch h
  have hr := run_epoch_monotone rule (step rule sample s op).after trace
  have hp := effective_authority_epoch he
  have hle : s.epoch + 1 ≤ p.epoch := by
    rw [← hn.1, ← hn.2, hp]
    exact hr
  exact Nat.not_succ_le_self s.epoch (Nat.le_trans hle old)


def initial (workspace : WorkspaceId) (task : TaskId) (workers managers deleters : List Caller) : State :=
  ⟨workspace, task, .ready, 0, none, none, workers, managers, deleters, 0⟩

theorem initial_valid (workspace task workers managers deleters) :
    valid (initial workspace task workers managers deleters) := by
  simp [initial, valid]

theorem ready_claim_enabled {rule sample s caller token lease}
    (ha : claimAuthorized s caller lease) (hz : assignmentAllows s caller)
    (hs : s.status = .ready) (hc : s.claim = none) :
    step rule sample s (.claim caller token lease) =
      let g := takeClaim s (decisionTime s sample) caller token lease false
      ⟨g.after, .accepted g.value, g.events⟩ := by
  have h := decideGood_complete (Good.ready (rule := rule) (now := decisionTime s sample)
      (token := token) ha hz hs hc)
  simp [step, h]

theorem live_same_token_recovery {rule sample s caller token lease c}
    (ha : claimAuthorized s caller lease) (hc : s.claim = some c)
    (hl : liveAt s (decisionTime s sample) caller c) (ht : c.token = token) :
    let r := step rule sample s (.claim caller token lease)
    r.observation = .accepted (.recovered c) ∧ r.after.claim = s.claim ∧
      r.after.epoch = s.epoch ∧ r.events = [] := by
  have h := decideGood_complete (Good.recovered (rule := rule) (now := decisionTime s sample) ha hc hl ht)
  simp [step, h, recoverClaim]

theorem live_competitor_denied {rule sample s caller token lease c}
    (ha : claimAuthorized s caller lease) (hc : s.claim = some c)
    (hs : s.status = .claimed) (ht : decisionTime s sample < c.«until»)
    (different : c.actor ≠ caller.actor ∨ c.token ≠ token) :
    step rule sample s (.claim caller token lease) = ⟨s, .denied .taskClaimed, []⟩ := by
  have hr : ¬ (liveAt s (decisionTime s sample) caller c ∧ c.token = token) := by
    intro h
    rcases different with hact | htok
    · exact hact h.1.2.2.2.1
    · exact htok h.2
  have he : ¬ (expiredAt s (decisionTime s sample) c ∧ assignmentAllows s caller) :=
    fun h => Nat.not_lt_of_ge h.1.2.2 ht
  simp [step, decideGood, ha, hc, hr, he, denialReason, ha.1, ha.2, hs, ht]

theorem stale_expirer_denied {rule sample s old} (hv : valid s) (ho : old < s.epoch) :
    step rule sample s (.expire old) = ⟨s, .denied .claimLost, []⟩ := by
  cases hc : s.claim with
  | none => simp [step, decideGood, hc, denialReason]
  | some c =>
      have he : c.epoch = s.epoch := by
        simp [valid, hc] at hv
        exact hv.2.1
      have hn : ¬ (expiredAt s (decisionTime s sample) c ∧ old = c.epoch) := by
        intro h
        have hbad : old = s.epoch := h.2.trans he
        exact Nat.ne_of_lt ho hbad
      simp [step, decideGood, hc, hn, denialReason]

theorem live_work_enabled {rule sample s caller p action c}
    (hc : s.claim = some c) (hw : canWork s (decisionTime s sample) caller p c)
    (hv : actionValid action) :
    step rule sample s (.work caller p action) =
      let g := workResult rule s (decisionTime s sample) c action
      ⟨g.after, .accepted g.value, g.events⟩ := by
  have h := decideGood_complete (Good.work (rule := rule) (now := decisionTime s sample) hc hw hv)
  simp [step, h]

theorem live_renew_preserves_deadline {sample s caller p lease c}
    (hc : s.claim = some c) (hw : canWork s (decisionTime s sample) caller p c)
    (hv : leaseValid lease) :
    ∃ updated, (step .nonShortening sample s (.work caller p (.renew lease))).after.claim = some updated ∧
      c.«until» ≤ updated.«until» ∧ updated.epoch = c.epoch ∧ updated.token = c.token := by
  rw [live_work_enabled (rule := .nonShortening) (action := .renew lease) hc hw hv]
  exact ⟨{ c with «until» := renewDeadline .nonShortening c.«until» (decisionTime s sample) lease },
    rfl, nonshortening_deadline _ _ _, rfl, rfl⟩

end Plasma.Leases
