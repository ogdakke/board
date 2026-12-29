import Spec.Core

/-! F9 selected C5/C2 immutable attachment lifecycle. One tracked canonical key
slot plus durable globally reserved key inventory (other slots abstracted).
Provider bytes/provenance and current C3 authority are trusted observations,
not inferred from caller input, provider user metadata, or SHA alone.
No provider or DB isolation implementation is proved. -/
namespace Plasma.Blobs

abbrev Key := Nat
abbrev AttachmentId := Nat
abbrev Digest := Nat
abbrev LeaseId := Nat

structure Info where
  size : Nat
  sha256 : Digest
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Intent where
  id : AttachmentId
  key : Key
  workspace : WorkspaceId
  channel : ChannelId
  uploader : ActorId
  expires : LogicalTime
  limit : Nat
  expected : Option Info
  name : String
  media : String
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Verified where
  intent : Intent
  info : Info
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Parent where
  id : MessageId
  workspace : WorkspaceId
  channel : ChannelId
  live : Bool
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- Abstract physical origin; an equal-sized/equal-digest foreign occupant
is NOT this reservation's owned object. Fresh-key/conditional-create and
trusted reconciliation evidence are C5 premises, not hash equality. -/
inductive Physical
  | absent | owned (info : Info) | foreign (info : Info)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Slot
  | empty
  | pending (intent : Intent)
  | putUnknown (intent : Intent)
  | verifiedPending (verified : Verified)
  | staged (verified : Verified)
  | attached (verified : Verified) (parent : Parent)
  | orphan (verified : Verified) (graceUntil : LogicalTime)
  | deleteUnknown (verified : Verified) (graceUntil : LogicalTime)
  | abandoned (intent : Intent)
  | deleted (intent : Intent)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def Slot.intent : Slot → Option Intent
  | .empty => none
  | .pending i | .putUnknown i | .abandoned i | .deleted i => some i
  | .verifiedPending v | .staged v | .attached v _ | .orphan v _ | .deleteUnknown v _ => some v.intent

structure Lease where
  id : LeaseId
  expiresAt : LogicalTime
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure LinkEvent where
  attachment : AttachmentId
  workspace : WorkspaceId
  parent : MessageId
  linked : Bool
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure State where
  trackedKey : Key
  reserved : List Key
  slot : Slot
  physical : Physical
  now : LogicalTime
  grace : Nat
  leases : List Lease
  retiredReadIds : List LeaseId
  backupActive : Bool
  events : List LinkEvent
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- Current trusted C3 snapshot, not wire permission flags. C3 and C4 must
actually validate and serialize authorization at each call/commit. -/
structure Context where
  actor : ActorId
  workspace : WorkspaceId
  channel : ChannelId
  upload : Bool
  read : Bool
  messageWrite : Bool
  messageRead : Bool
  messageDelete : Bool
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def ScopeMatches (c : Context) (i : Intent) : Prop :=
  c.workspace = i.workspace ∧ c.channel = i.channel
instance (c : Context) (i : Intent) : Decidable (ScopeMatches c i) := by
  unfold ScopeMatches; infer_instance

def UploadAllowed (c : Context) (i : Intent) : Prop :=
  ScopeMatches c i ∧ c.actor = i.uploader ∧ c.upload = true
instance (c : Context) (i : Intent) : Decidable (UploadAllowed c i) := by
  unfold UploadAllowed; infer_instance

def ParentMatches (i : Intent) (p : Parent) : Prop :=
  i.workspace = p.workspace ∧ i.channel = p.channel ∧ p.live = true
instance (i : Intent) (p : Parent) : Decidable (ParentMatches i p) := by
  unfold ParentMatches; infer_instance

def InfoMatches (v : Verified) : Prop := v.intent.expected = some v.info ∧ v.info.size ≤ v.intent.limit
instance (v : Verified) : Decidable (InfoMatches v) := by
  unfold InfoMatches; infer_instance

def Owned (s : State) (v : Verified) : Prop :=
  InfoMatches v ∧ s.physical = .owned v.info
instance (s : State) (v : Verified) : Decidable (Owned s v) := by
  unfold Owned; infer_instance

def slotSound (s : State) : Prop :=
  match s.slot with
  | .verifiedPending v | .staged v | .orphan v _ => Owned s v
  | .attached v p => Owned s v ∧ ParentMatches v.intent p
  | .deleteUnknown v _ => InfoMatches v ∧ (s.physical = .owned v.info ∨ s.physical = .absent)
  | _ => True

def reservedSound (s : State) : Prop :=
  match s.slot.intent with
  | none => True
  | some i => i.key = s.trackedKey ∧ s.trackedKey ∈ s.reserved

def Valid (s : State) : Prop := slotSound s ∧ reservedSound s

def initial (k : Key) (alreadyReserved : List Key) (physical : Physical) (now grace : Nat) : State :=
  ⟨k,alreadyReserved,.empty,physical,now,grace,[],[],false,[]⟩

theorem initial_valid (k rs physical now grace) : Valid (initial k rs physical now grace) := by
  simp [Valid,initial,slotSound,reservedSound,Slot.intent]

/-- Known success/failure and transport-ambiguous provider physical branches.
A conditional create collision never changes the existing bytes. -/
inductive PutChoice
  | committed | knownUnwritten | knownCollision | unknownStored | unknownAbsent | unknownCollision
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive SqlChoice
  | committed | rolledBack | unknownCommitted | unknownRolledBack
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive DeleteChoice
  | committed | unknownRemoved | unknownRetained
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- Full digest comparison and ownership provenance are separate facts.
Ownership is NOT supplied by ETag, metadata or caller. In real unknown cases
where provenance cannot be proved this flag must be false; leave pending. -/
structure Verification where
  info : Info
  fullHash : Bool
  ownedEvidence : Bool
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure PublicAttachment where
  id : AttachmentId
  name : String
  media : String
  size : Nat
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def publicView (v : Verified) : PublicAttachment :=
  ⟨v.intent.id,v.intent.name,v.intent.media,v.info.size⟩

inductive Reply
  | ok | denied | notFound | unavailable | collision | unknownCommit
  | view (value : PublicAttachment)
  | opened (value : PublicAttachment) (lease : LeaseId)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Outcome where
  after : State
  reply : Reply
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- All mutating provider commands are for the existing reservation/key.
No raw-key download API or retry with a replacement key. Trusted command
inputs specify observations/candidate physical dispositions of a single
operation; they are not public API request fields. -/
inductive Command
  | allocate (ctx : Context) (intent : Intent)
  | rememberExpected (info : Info)     -- trusted recovered durable staging bytes
  | put (info : Info) (choice : PutChoice)
  | reconcile (proof : Verification)
  | finalize (ctx : Context) (choice : SqlChoice)
  | link (ctx : Context) (parent : Parent) (choice : SqlChoice)
  | unlink (ctx : Context) (choice : SqlChoice)
  | orphanPending                       -- internal exact pending CAS, verified only
  | expireStage
  | abandonUnknown                       -- reservation retained, no provider delete
  | openRead (ctx : Context) (id : AttachmentId) (lease : Lease)
  | closeRead (lease : LeaseId)
  | advance (sample : LogicalTime)
  | beginBackup | endBackup
  | collect (choice : DeleteChoice)
  | reconcileDelete
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def PutAllowed (s : State) (i : Intent) (info : Info) (c : PutChoice) : Prop :=
  info.size ≤ i.limit ∧ s.now < i.expires ∧
  match c with
  | .committed => s.physical = .absent ∧ InfoMatches ⟨i,info⟩
  | .knownUnwritten | .unknownAbsent => s.physical = .absent
  | .unknownStored => s.physical = .absent ∧ (i.expected = none ∨ i.expected = some info)
  | .knownCollision | .unknownCollision => match s.physical with
    | .foreign _ => True
    | _ => False

instance (s : State) (i : Intent) (info : Info) (c : PutChoice) : Decidable (PutAllowed s i info c) := by
  cases s with
  | mk tk rs sl physical now grace ls retired backup ev =>
    cases c <;> cases physical <;> unfold PutAllowed <;> infer_instance

def ReconciliationAllowed (s : State) (i : Intent) (proof : Verification) : Prop :=
  proof.fullHash = true ∧ proof.ownedEvidence = true ∧ Owned s ⟨i,proof.info⟩
instance (s : State) (i : Intent) (p : Verification) : Decidable (ReconciliationAllowed s i p) := by
  unfold ReconciliationAllowed; infer_instance

def ReadAllowed (s : State) (c : Context) (id : AttachmentId) (v : Verified) : Prop :=
  ScopeMatches c v.intent ∧ c.read = true ∧ id = v.intent.id ∧ Owned s v
instance (s : State) (c : Context) (id : AttachmentId) (v : Verified) : Decidable (ReadAllowed s c id v) := by
  unfold ReadAllowed; infer_instance

def LeaseAvailable (s : State) (l : Lease) : Prop :=
  s.now < l.expiresAt ∧ !(s.leases.any fun x => x.id == l.id) = true ∧ l.id ∉ s.retiredReadIds
instance (s : State) (l : Lease) : Decidable (LeaseAvailable s l) := by
  unfold LeaseAvailable; infer_instance

def NoLiveRead (s : State) : Prop := s.leases.all (fun l => l.expiresAt ≤ s.now) = true
instance (s : State) : Decidable (NoLiveRead s) := by
  unfold NoLiveRead; infer_instance

def GcBarrier (s : State) (graceUntil : LogicalTime) : Prop :=
  NoLiveRead s ∧ s.backupActive = false ∧ graceUntil ≤ s.now
instance (s : State) (g : LogicalTime) : Decidable (GcBarrier s g) := by
  unfold GcBarrier; infer_instance

/-- Declarative command preconditions. Deliberate conservative subset:
known owned data may orphan; unknown/collision never enters deletion queue
without actual owned-byte proof. Revoked upload can be internally orphaned
without a newly authorized caller, but only exact verifiedPending stage. -/
def Allowed (s : State) : Command → Prop
  | .allocate c i =>
    s.slot = .empty ∧ i.key = s.trackedKey ∧ i.key ∉ s.reserved ∧
      UploadAllowed c i ∧ s.now < i.expires ∧ 0 < i.limit
  | .rememberExpected info => match s.slot with
    | .putUnknown i => i.expected = none ∧ info.size ≤ i.limit
    | _ => False
  | .put info choice => match s.slot with
    | .pending i => PutAllowed s i info choice
    | _ => False
  | .reconcile proof => match s.slot with
    | .putUnknown i => ReconciliationAllowed s i proof
    | _ => False
  | .finalize c _ => match s.slot with
    | .verifiedPending v => Owned s v ∧ UploadAllowed c v.intent ∧ s.now < v.intent.expires
    | _ => False
  | .link c p _ => match s.slot with
    | .staged v => Owned s v ∧ UploadAllowed c v.intent ∧ c.messageWrite = true ∧
        ParentMatches v.intent p ∧ s.now < v.intent.expires
    | _ => False
  | .unlink c _ => match s.slot with
    | .attached v p => Owned s v ∧ ScopeMatches c v.intent ∧ c.messageDelete = true ∧ ParentMatches v.intent p
    | _ => False
  | .orphanPending => match s.slot with
    | .verifiedPending v => Owned s v
    | _ => False
  | .expireStage => match s.slot with
    | .staged v => Owned s v ∧ v.intent.expires ≤ s.now
    | _ => False
  | .abandonUnknown => match s.slot with
    | .putUnknown i | .pending i => i.expires + s.grace ≤ s.now
    | _ => False
  | .openRead c id l => match s.slot with
    | .staged v => ReadAllowed s c id v ∧ c.actor = v.intent.uploader ∧
          s.now < v.intent.expires ∧ LeaseAvailable s l
    | .attached v p => ReadAllowed s c id v ∧ c.messageRead = true ∧ ParentMatches v.intent p ∧ LeaseAvailable s l
    | _ => False
  | .closeRead _ => True
  | .advance sample => s.now ≤ sample
  | .beginBackup => s.backupActive = false
  | .endBackup => s.backupActive = true
  | .collect _ => match s.slot with
    | .orphan v g => Owned s v ∧ GcBarrier s g
    | _ => False
  | .reconcileDelete => match s.slot with
    | .deleteUnknown v g => InfoMatches v ∧ GcBarrier s g ∧
          (s.physical = .absent ∨ s.physical = .owned v.info)
    | _ => False

instance (s : State) (c : Command) : Decidable (Allowed s c) := by
  cases s with
  | mk tk rs slot physical now grace ls retired backup ev =>
    cases c <;> cases slot <;> unfold Allowed <;> infer_instance

def sqlResult (before after : State) (successReply : Reply) : SqlChoice → Outcome
  | .committed => ⟨after,successReply⟩
  | .rolledBack => ⟨before,.unavailable⟩
  | .unknownCommitted => ⟨after,.unknownCommit⟩
  | .unknownRolledBack => ⟨before,.unknownCommit⟩

def replaceSlot (s : State) (slot : Slot) (reply : Reply := .ok) : Outcome :=
  ⟨{s with slot := slot},reply⟩

def linkEvent (v : Verified) (p : Parent) (linked : Bool) : LinkEvent :=
  ⟨v.intent.id,v.intent.workspace,p.id,linked⟩

/-- Effect specified independently of acceptance checks. Inapplicable slot
patterns are not legal transitions; fallback produces an unchanged denial.
Unknown SQL choices retain both possible durable states without claiming that
the transport reply determines which occurred. -/
def effect (s : State) : Command → Outcome
  | .allocate _ i => ⟨{s with slot := .pending i, reserved := i.key :: s.reserved},.ok⟩
  | .rememberExpected info => match s.slot with
    | .putUnknown i => replaceSlot s (.putUnknown {i with expected := some info})
    | _ => ⟨s,.denied⟩
  | .put info choice => match s.slot with
    | .pending i =>
      match choice with
      | .committed => ⟨{s with slot := .verifiedPending ⟨i,info⟩,physical := .owned info},.ok⟩
      | .knownUnwritten => replaceSlot s (.abandoned i) .unavailable
      | .knownCollision => replaceSlot s (.abandoned i) .collision
      | .unknownStored => ⟨{s with slot := .putUnknown i,physical := .owned info},.unknownCommit⟩
      | .unknownAbsent | .unknownCollision => replaceSlot s (.putUnknown i) .unknownCommit
    | _ => ⟨s,.denied⟩
  | .reconcile proof => match s.slot with
    | .putUnknown i => replaceSlot s (.verifiedPending ⟨i,proof.info⟩)
    | _ => ⟨s,.denied⟩
  | .finalize _ choice => match s.slot with
    | .verifiedPending v => sqlResult s {s with slot := .staged v} (.view (publicView v)) choice
    | _ => ⟨s,.denied⟩
  | .link _ p choice => match s.slot with
    | .staged v => sqlResult s {s with slot := .attached v p,events := s.events ++ [linkEvent v p true]} .ok choice
    | _ => ⟨s,.denied⟩
  | .unlink _ choice => match s.slot with
    | .attached v p => sqlResult s {s with slot := .orphan v (s.now+s.grace),events := s.events ++ [linkEvent v p false]} .ok choice
    | _ => ⟨s,.denied⟩
  | .orphanPending => match s.slot with
    | .verifiedPending v => replaceSlot s (.orphan v (s.now+s.grace))
    | _ => ⟨s,.denied⟩
  | .expireStage => match s.slot with
    | .staged v => replaceSlot s (.orphan v (s.now+s.grace))
    | _ => ⟨s,.denied⟩
  | .abandonUnknown => match s.slot with
    | .pending i | .putUnknown i => replaceSlot s (.abandoned i)
    | _ => ⟨s,.denied⟩
  | .openRead _ _ l => match s.slot with
    | .staged v | .attached v _ =>
      ⟨{s with leases := l :: s.leases},.opened (publicView v) l.id⟩
    | _ => ⟨s,.notFound⟩
  | .closeRead id => ⟨{s with leases := s.leases.filter (fun l => l.id != id), retiredReadIds := id :: s.retiredReadIds},.ok⟩
  | .advance sample => ⟨{s with now := sample},.ok⟩
  | .beginBackup => ⟨{s with backupActive := true},.ok⟩
  | .endBackup => ⟨{s with backupActive := false},.ok⟩
  | .collect choice => match s.slot with
    | .orphan v g => match choice with
      | .committed => ⟨{s with slot := .deleted v.intent, physical := .absent},.ok⟩
      | .unknownRemoved => ⟨{s with slot := .deleteUnknown v g,physical := .absent},.unknownCommit⟩
      | .unknownRetained => replaceSlot s (.deleteUnknown v g) .unknownCommit
    | _ => ⟨s,.denied⟩
  | .reconcileDelete => match s.slot with
    | .deleteUnknown v g => if s.physical = .absent then replaceSlot s (.deleted v.intent)
        else replaceSlot s (.orphan v g)
    | _ => ⟨s,.denied⟩

def denial (s : State) : Command → Outcome
  | .openRead .. => ⟨s,.notFound⟩
  | _ => ⟨s,.denied⟩

inductive Legal (s : State) (c : Command) : Outcome → Prop
  | permitted : Allowed s c → Legal s c (effect s c)
  | rejected : ¬ Allowed s c → Legal s c (denial s c)

def step (s : State) (c : Command) : Outcome :=
  if Allowed s c then effect s c else denial s c

theorem step_sound (s c) : Legal s c (step s c) := by
  unfold step; split
  next h => exact .permitted h
  next h => exact .rejected h

theorem step_complete {s c out} (h : Legal s c out) : step s c = out := by
  cases h with
  | permitted h => simp [step,h]
  | rejected h => simp [step,h]

theorem denied_no_effect (s c) (h : ¬ Allowed s c) : (step s c).after = s := by
  cases c <;> simp [step,h,denial]

/-- Validity preservation is separate from step soundness: actual trusted
successful ownership evidence is required for every visible/collectible state. -/
theorem effect_preserves_valid {s c} (valid : Valid s) (h : Allowed s c) : Valid (effect s c).after := by
  cases c
  all_goals try (cases ‹SqlChoice›)
  all_goals try (cases ‹PutChoice›)
  all_goals try (cases ‹DeleteChoice›)
  all_goals cases hs : s.slot
  all_goals simp_all [Allowed,effect,Valid,slotSound,reservedSound,Slot.intent,replaceSlot,Owned,InfoMatches,
      PutAllowed,ReconciliationAllowed,sqlResult,ParentMatches]
  all_goals by_cases hp : s.physical = .absent <;> simp_all [slotSound,reservedSound,Slot.intent,replaceSlot,Owned,InfoMatches]

theorem step_preserves_valid {s c} (h : Valid s) : Valid (step s c).after := by
  by_cases a : Allowed s c
  · simpa [step,a] using effect_preserves_valid h a
  · simpa [denied_no_effect s c a] using h


theorem attached_has_verified_owned_bytes {s v p} (h : Valid s) (slot : s.slot = .attached v p) :
    Owned s v ∧ ParentMatches v.intent p := by
  simpa [slotSound,slot] using h.1

theorem staged_has_verified_owned_bytes {s v} (h : Valid s) (slot : s.slot = .staged v) :
    Owned s v := by
  simpa [slotSound,slot] using h.1

theorem attached_after_step_verified {s c v p} (h : Valid s)
    (after : (step s c).after.slot = .attached v p) :
    Owned (step s c).after v ∧ ParentMatches v.intent p :=
  attached_has_verified_owned_bytes (step_preserves_valid h) after

theorem current_link_scope {s c p choice} (h : Allowed s (.link c p choice)) :
    ∃ v, s.slot = .staged v ∧ Owned s v ∧ UploadAllowed c v.intent ∧
        c.messageWrite = true ∧ ParentMatches v.intent p ∧ s.now < v.intent.expires := by
  cases hs : s.slot <;> simp [Allowed,hs] at h
  rename_i v
  exact ⟨v,rfl,h⟩

theorem no_reassignment_of_attached {s v p c p' choice} (hs : s.slot = .attached v p) :
    (step s (.link c p' choice)).after = s := by
  apply denied_no_effect
  simp [Allowed,hs]

theorem no_foreign_link {s v c p choice} (hs : s.slot = .staged v)
    (foreign : c.workspace ≠ v.intent.workspace ∨ p.workspace ≠ v.intent.workspace) :
    (step s (.link c p choice)).after = s := by
  apply denied_no_effect
  intro allowed
  simp only [Allowed,hs] at allowed
  rcases foreign with h | h
  · exact h allowed.2.1.1.1
  · exact h allowed.2.2.2.1.1.symm

theorem only_uploader_can_link {s v c p choice} (hs : s.slot = .staged v)
    (notOwner : c.actor ≠ v.intent.uploader) :
    (step s (.link c p choice)).after = s := by
  apply denied_no_effect
  intro allowed
  simp only [Allowed,hs] at allowed
  exact notOwner allowed.2.1.2.1

/-- Visibility theorem for a newly opened lease. A verified staged upload is
explicitly readable by only its current owner (C2), unlike pending/orphan.
Attached objects additionally require current parent read permission. -/
theorem open_requires_current_authority {s c id l out lease}
    (h : (step s (.openRead c id l)).reply = .opened out lease) :
    ∃ v, ReadAllowed s c id v ∧ LeaseAvailable s l ∧
      (s.slot = .staged v ∧ c.actor = v.intent.uploader ∧ s.now < v.intent.expires ∨
       ∃ p, s.slot = .attached v p ∧ c.messageRead = true ∧ ParentMatches v.intent p) := by
  by_cases a : Allowed s (.openRead c id l)
  · cases hs : s.slot <;> simp [Allowed,hs] at a
    · rename_i v
      exact ⟨v,a.1,a.2.2.2,Or.inl ⟨rfl,a.2.1,a.2.2.1⟩⟩
    · rename_i v p
      exact ⟨v,a.1,a.2.2.2,Or.inr ⟨p,rfl,a.2.1,a.2.2.1⟩⟩
  · simp [step,a,denial] at h

theorem unready_inaccessible {s c id l}
    (hidden : (∀ v, s.slot ≠ .staged v) ∧ (∀ v p, s.slot ≠ .attached v p)) :
    step s (.openRead c id l) = ⟨s,.notFound⟩ := by
  have a : ¬ Allowed s (.openRead c id l) := by
    intro h
    cases hs : s.slot <;> simp [Allowed,hs] at h
    · exact hidden.1 _ hs
    · exact hidden.2 _ _ hs
  simp [step,a,denial]

theorem staged_not_owner_hidden {s v c id l} (hs : s.slot = .staged v)
    (other : c.actor ≠ v.intent.uploader) : step s (.openRead c id l) = ⟨s,.notFound⟩ := by
  simp [step,Allowed,hs,other,denial]

theorem attached_foreign_hidden {s v p c id l} (hs : s.slot = .attached v p)
    (foreign : c.workspace ≠ v.intent.workspace) : step s (.openRead c id l) = ⟨s,.notFound⟩ := by
  simp [step,Allowed,hs,ReadAllowed,ScopeMatches,foreign,denial]

theorem no_early_gc {s v g choice} (hs : s.slot = .orphan v g)
    (blocked : s.backupActive = true ∨ ¬ NoLiveRead s ∨ s.now < g) :
    (step s (.collect choice)).after = s := by
  apply denied_no_effect
  intro a
  simp only [Allowed,hs] at a
  rcases blocked with b | b | b
  · exact Bool.noConfusion (b.symm.trans a.2.2.1)
  · exact b a.2.1
  · exact Nat.not_le_of_lt b a.2.2.2

theorem collect_requires_owned_orphan_and_barrier {s choice}
    (h : Allowed s (.collect choice)) :
    ∃ v g, s.slot = .orphan v g ∧ Owned s v ∧ NoLiveRead s ∧
      s.backupActive = false ∧ g ≤ s.now := by
  cases hs : s.slot <;> simp [Allowed,hs] at h
  rename_i v g
  exact ⟨v,g,rfl,h.1,h.2.1,h.2.2.1,h.2.2.2⟩

theorem attached_cannot_collect {s v p choice} (hs : s.slot = .attached v p) :
    (step s (.collect choice)).after = s := by
  apply denied_no_effect; simp [Allowed,hs]

theorem unknown_put_no_blind_retry {s i info choice c i'} (hs : s.slot = .putUnknown i) :
    (step s (.put info choice)).after = s ∧ (step s (.allocate c i')).after = s := by
  constructor <;> apply denied_no_effect <;> simp [Allowed,hs]

theorem unknown_put_no_blind_delete {s i choice} (hs : s.slot = .putUnknown i) :
    (step s (.collect choice)).after = s ∧ (step s .orphanPending).after = s := by
  constructor <;> apply denied_no_effect <;> simp [Allowed,hs]

theorem reconcile_needs_full_owned_expected {s i proof} (hs : s.slot = .putUnknown i)
    (h : Allowed s (.reconcile proof)) :
    proof.fullHash = true ∧ proof.ownedEvidence = true ∧
      i.expected = some proof.info ∧ s.physical = .owned proof.info := by
  simp only [Allowed,hs,ReconciliationAllowed,Owned,InfoMatches] at h
  exact ⟨h.1,h.2.1,h.2.2.1.1,h.2.2.2⟩

theorem metadata_only_cannot_reconcile {s i proof} (hs : s.slot = .putUnknown i)
    (notFull : proof.fullHash = false) : (step s (.reconcile proof)).after = s := by
  apply denied_no_effect; simp [Allowed,hs,ReconciliationAllowed,notFull]

theorem missing_expected_cannot_reconcile {s i proof} (hs : s.slot = .putUnknown i)
    (missing : i.expected = none) : (step s (.reconcile proof)).after = s := by
  apply denied_no_effect; simp [Allowed,hs,ReconciliationAllowed,Owned,InfoMatches,missing]

theorem same_digest_foreign_not_owned {s i info proof} (hs : s.slot = .putUnknown i)
    (foreign : s.physical = .foreign info) : (step s (.reconcile proof)).after = s := by
  apply denied_no_effect; simp [Allowed,hs,ReconciliationAllowed,Owned,foreign]

theorem already_reserved_never_reallocated {s c i} (h : i.key ∈ s.reserved) :
    (step s (.allocate c i)).after = s := by
  apply denied_no_effect; simp [Allowed,h]

structure Identity where
  id : AttachmentId
  key : Key
  workspace : WorkspaceId
  channel : ChannelId
  uploader : ActorId
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def identity (slot : Slot) : Option Identity :=
  slot.intent.map fun i => ⟨i.id,i.key,i.workspace,i.channel,i.uploader⟩

theorem identity_no_reassignment {s cmd k} (h : identity s.slot = some k) :
    identity (step s cmd).after.slot = some k := by
  by_cases a : Allowed s cmd
  · rw [step,if_pos a]
    cases cmd
    all_goals try (cases ‹SqlChoice›)
    all_goals try (cases ‹PutChoice›)
    all_goals try (cases ‹DeleteChoice›)
    all_goals cases hs : s.slot
    all_goals simp_all [Allowed,effect,identity,Slot.intent,replaceSlot,sqlResult]
    all_goals by_cases hp : s.physical=.absent <;> simp_all [identity,Slot.intent]
  · rw [denied_no_effect s cmd a]; exact h

theorem foreign_bytes_never_changed {s cmd info} (foreign : s.physical = .foreign info) :
    (step s cmd).after.physical = .foreign info := by
  by_cases a : Allowed s cmd
  · rw [step,if_pos a]
    cases cmd
    all_goals try (cases ‹SqlChoice›)
    all_goals try (cases ‹PutChoice›)
    all_goals try (cases ‹DeleteChoice›)
    all_goals cases hs : s.slot
    all_goals simp_all [Allowed,effect,PutAllowed,replaceSlot,sqlResult,Owned,ReconciliationAllowed]
  · rw [denied_no_effect s cmd a]; exact foreign

theorem reserved_keys_retained {s cmd key} (h : key ∈ s.reserved) :
    key ∈ (step s cmd).after.reserved := by
  by_cases a : Allowed s cmd
  · rw [step,if_pos a]
    cases cmd
    all_goals try (cases ‹SqlChoice›)
    all_goals try (cases ‹PutChoice›)
    all_goals try (cases ‹DeleteChoice›)
    all_goals cases hs : s.slot
    all_goals simp_all [Allowed,effect,replaceSlot,sqlResult]
    all_goals by_cases hp : s.physical=.absent <;> simp_all
  · rw [denied_no_effect s cmd a]; exact h

theorem link_commit_atomic {s v p c} (hs : s.slot = .staged v)
    (h : Allowed s (.link c p .committed)) :
    (step s (.link c p .committed)).after.slot = .attached v p ∧
    (step s (.link c p .committed)).after.events = s.events ++ [linkEvent v p true] := by
  simp [step,h,effect,hs,sqlResult]

theorem unlink_commit_atomic {s v p c} (hs : s.slot = .attached v p)
    (h : Allowed s (.unlink c .committed)) :
    (step s (.unlink c .committed)).after.slot = .orphan v (s.now+s.grace) ∧
    (step s (.unlink c .committed)).after.events = s.events ++ [linkEvent v p false] := by
  simp [step,h,effect,hs,sqlResult]

theorem unknown_link_disposition_same_reply {s v p c} (hs : s.slot = .staged v)
    (h : Allowed s (.link c p .committed)) :
    (step s (.link c p .unknownCommitted)).reply = .unknownCommit ∧
    (step s (.link c p .unknownRolledBack)).reply = .unknownCommit ∧
    (step s (.link c p .unknownCommitted)).after.slot = .attached v p ∧
    (step s (.link c p .unknownRolledBack)).after = s := by
  have hc : Allowed s (.link c p .unknownCommitted) := h
  have hr : Allowed s (.link c p .unknownRolledBack) := h
  simp [step,hc,hr,effect,hs,sqlResult]

/-- Already-issued reader capability is not a public URL and no fresh opens
are authorized by it. This abstract capability survives until exact lease
expiry or explicit close; cannot prove network stream cancellation or erase
bytes already received. GC must wait for these leases and backup barrier. -/
def LiveLease (s : State) (id : LeaseId) : Prop :=
  ∃ l ∈ s.leases, l.id = id ∧ s.now < l.expiresAt

theorem live_lease_blocks_gc {s id v g choice} (hs : s.slot = .orphan v g)
    (live : LiveLease s id) : (step s (.collect choice)).after = s := by
  apply no_early_gc hs
  right; left
  intro no
  obtain ⟨l,mem,_,later⟩ := live
  have h := (List.all_eq_true.mp no) l mem
  exact Nat.not_le_of_lt later (of_decide_eq_true h)

theorem enabled_finalize_progress {s v c} (hs : s.slot = .verifiedPending v)
    (h : Allowed s (.finalize c .committed)) :
    (step s (.finalize c .committed)).reply = .view (publicView v) := by
  simp [step,h,effect,hs,sqlResult]


theorem cleanup_cannot_abort_staged_after_unknown_sql {s v}
    (hs : s.slot = .staged v) : (step s .orphanPending).after = s := by
  apply denied_no_effect; simp [Allowed,hs]

theorem physical_removal_requires_gc {s c info} (owned : s.physical = .owned info)
    (removed : (step s c).after.physical = .absent) :
    ∃ choice, c = .collect choice ∧ Allowed s c := by
  by_cases a : Allowed s c
  · rw [step,if_pos a] at removed
    cases c
    all_goals try (cases ‹SqlChoice›)
    all_goals try (cases ‹PutChoice›)
    all_goals try (cases ‹DeleteChoice›)
    all_goals cases hs : s.slot
    all_goals simp_all [Allowed,effect,PutAllowed,replaceSlot,sqlResult,Owned,InfoMatches,
      ReconciliationAllowed,GcBarrier]
    all_goals by_cases hp : s.physical=.absent <;> simp_all
  · rw [denied_no_effect s c a,owned] at removed
    contradiction

theorem closed_reader_cannot_continue (s id) : ¬ LiveLease (step s (.closeRead id)).after id := by
  intro alive
  obtain ⟨l,mem,eq,_⟩ := alive
  simp [step,Allowed,effect,List.mem_filter] at mem
  exact mem.2 eq

theorem previously_opened_capability_expires {s id}
    (h : ∀ l ∈ s.leases, l.id = id → l.expiresAt ≤ s.now) : ¬ LiveLease s id := by
  intro live
  obtain ⟨l,mem,eq,later⟩ := live
  exact Nat.not_le_of_lt later (h l mem eq)

theorem retired_read_id_cannot_reopen {s c id l} (h : l.id ∈ s.retiredReadIds) :
    step s (.openRead c id l) = ⟨s,.notFound⟩ := by
  cases hs : s.slot <;> simp [step,Allowed,hs,LeaseAvailable,h,denial]

theorem retired_read_ids_retained {s cmd id} (h : id ∈ s.retiredReadIds) :
    id ∈ (step s cmd).after.retiredReadIds := by
  by_cases a : Allowed s cmd
  · rw [step,if_pos a]
    cases cmd
    all_goals try (cases ‹SqlChoice›)
    all_goals try (cases ‹PutChoice›)
    all_goals try (cases ‹DeleteChoice›)
    all_goals cases hs : s.slot
    all_goals simp_all [Allowed,effect,replaceSlot,sqlResult]
    all_goals by_cases hp : s.physical=.absent <;> simp_all
  · rw [denied_no_effect s cmd a]; exact h

end Plasma.Blobs
