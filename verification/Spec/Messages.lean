import Spec.Core

/-! Selected F4/F14 one-current-owner, one-channel, text-only serial message
roundtrip. Allocation IDs are symbolic observations, not opaque ID ordering.
Attachments/mentions, concurrency, denied authority, deletion, uncertain commit
and clock-dependent decisions are not certified. Real current C3 authority and
channel/credential ownership are separate capture premises. -/
namespace Plasma.Messages
structure Message where
  id : MessageId
  channel : ChannelId
  actor : ActorId
  root : Option MessageId
  replyTo : Option MessageId
  text : String
  revision : Nat
  version : Nat
  deleted : Bool
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
structure Receipt where
  actor : ActorId
  key : Nat
  text : String
  result : MessageId
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
structure ReceiptView where
  actor : ActorId
  key : Nat
  result : MessageId
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
structure Event where
  seq : Nat
  actor : ActorId
  channel : ChannelId
  subject : MessageId
  kind : String
  root : MessageId
  parent : Option MessageId
  version : Nat
  revision : Option Nat
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
structure State where
  channel : ChannelId
  actor : ActorId
  messages : List Message
  receipts : List Receipt
  events : List Event
  projection : List MessageId
  deriving Repr, DecidableEq, BEq
structure Snapshot where
  messages : List Message
  receipts : List ReceiptView
  events : List Event
  projection : List MessageId
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def snapshot (s : State) : Snapshot :=
  ⟨s.messages,s.receipts.map (fun r => ⟨r.actor,r.key,r.result⟩),s.events,s.projection⟩
def initial (channel actor : Nat) : State := ⟨channel,actor,[],[],[],[]⟩
inductive Command
  | post (key : Option Nat) (text : String) (allocated : Option MessageId)
  | reply (root : MessageId) (text : String) (allocated : Option MessageId)
  | edit (id : MessageId) (revision : Nat) (text : String)
  | read (id : MessageId)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
inductive Observation
  | written (message : Message)
  | thread (root : Message) (replies : List Message)
  | duplicateId | revisionConflict | invalidWitness
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
structure Result where
  after : State
  observation : Observation
  deriving Repr, DecidableEq, BEq

def reject (s : State) (obs : Observation) : Result := ⟨s,obs⟩
def lookup (s : State) (id : MessageId) : Option Message := s.messages.find? (fun m => m.id == id)
def keyed (s : State) (key : Nat) : Option Receipt := s.receipts.find? (fun r => r.actor == s.actor && r.key == key)
def validText (t : String) : Bool :=
  t.toList.any (fun c => !c.isWhitespace) &&
  t.toList.all (fun c => c != '\x00' && c != '@') &&
  (t.toList.map (fun c => if c.toNat > 65535 then 2 else 1)).sum ≤ 10000
def fresh (s : State) (id : MessageId) : Bool := id > 0 && (lookup s id).isNone
def create (s : State) (id : MessageId) (root : Option MessageId) (text : String) (key : Option Nat) : Result :=
  let m : Message := ⟨id,s.channel,s.actor,root,none,text,1,1,false⟩
  let ev : Event := ⟨s.events.length+1,s.actor,s.channel,id,"message.created",root.getD id,root,1,none⟩
  let rs : List Receipt := match key with | none => [] | some k => [⟨s.actor,k,text,id⟩]
  let after := {s with messages := s.messages ++ [m], receipts := s.receipts ++ rs,
                       events := s.events ++ [ev], projection := s.projection ++ [id]}
  ⟨after,.written m⟩
def update (s : State) (m : Message) (text : String) : Result :=
  let next := {m with text, revision := m.revision+1, version := m.version+1}
  let ev : Event := ⟨s.events.length+1,s.actor,s.channel,m.id,"message.updated",m.root.getD m.id,none,next.version,some next.revision⟩
  ⟨{s with messages := s.messages.map (fun row => if row.id == m.id then next else row), events := s.events ++ [ev]},.written next⟩
def step (s : State) : Command → Result
  | .post key text allocated =>
    if !(validText text) then reject s .invalidWitness
    else match key.bind (keyed s) with
      | some r =>
        if r.text != text then reject s .duplicateId
        else if allocated.isSome then reject s .invalidWitness
        else match lookup s r.result with
          | some m => if m.actor == s.actor && !m.deleted then ⟨s,.written m⟩ else reject s .invalidWitness
          | none => reject s .invalidWitness
      | none => match allocated with
        | some id => if fresh s id then create s id none text key else reject s .invalidWitness
        | none => reject s .invalidWitness
  | .reply root text allocated =>
    match lookup s root, allocated with
    | some m,some id =>
      if m.root.isNone && !m.deleted && m.channel == s.channel && fresh s id && validText text then create s id (some root) text none
      else reject s .invalidWitness
    | _,_ => reject s .invalidWitness
  | .edit id revision text =>
    match lookup s id with
    | some m => if m.actor != s.actor || m.deleted || !validText text then reject s .invalidWitness
                else if m.revision != revision then reject s .revisionConflict
                else if m.text == text then reject s .invalidWitness else update s m text
    | none => reject s .invalidWitness
  | .read id =>
    match lookup s id with
    | some m => if m.root.isNone && !m.deleted then ⟨s,.thread m (s.messages.filter (fun r => r.root == some id && !r.deleted))⟩
                else reject s .invalidWitness
    | none => reject s .invalidWitness

/-- Independent transition guards, deliberately no rule for invalidWitness. -/
inductive Legal (s : State) : Command → Result → Prop
  | newPost {key text id} : validText text = true → key.bind (keyed s) = none → fresh s id = true →
      Legal s (.post key text (some id)) (create s id none text key)
  | retry {key text r m} : validText text = true → key.bind (keyed s) = some r → r.text = text →
      lookup s r.result = some m → m.actor = s.actor → m.deleted = false → Legal s (.post key text none) ⟨s,.written m⟩
  | conflict {key text r allocated} : validText text = true → key.bind (keyed s) = some r → r.text ≠ text →
      Legal s (.post key text allocated) (reject s .duplicateId)
  | directReply {root text id m} : lookup s root = some m → m.root = none → m.deleted = false →
      m.channel = s.channel → fresh s id = true → validText text = true → Legal s (.reply root text (some id)) (create s id (some root) text none)
  | edit {id revision text m} : lookup s id = some m → m.actor = s.actor → m.deleted = false →
      validText text = true → m.revision = revision → m.text ≠ text → Legal s (.edit id revision text) (update s m text)
  | stale {id revision text m} : lookup s id = some m → m.actor = s.actor → m.deleted = false →
      validText text = true → m.revision ≠ revision → Legal s (.edit id revision text) (reject s .revisionConflict)
  | read {id m} : lookup s id = some m → m.root = none → m.deleted = false →
      Legal s (.read id) ⟨s,.thread m (s.messages.filter (fun r => r.root == some id && !r.deleted))⟩

theorem legal_complete {s cmd result} (h : Legal s cmd result) : step s cmd = result := by
  cases h with
  | newPost ht hk hf => simp [step,ht,hk,hf]
  | retry ht hk he hl ha hd => simp [step,ht,hk,he,hl,ha,hd]
  | conflict ht hk he => simp [step,ht,hk,he]
  | directReply hl hr hd hc hf ht => simp [step,hl,hr,hd,hc,hf,ht]
  | edit hl ha hd ht hr changed => simp [step,hl,ha,hd,ht,hr,changed]
  | stale hl ha hd ht hr => simp [step,hl,ha,hd,ht,hr]
  | read hl hr hd => simp [step,hl,hr,hd]

theorem step_sound {s cmd} (h : (step s cmd).observation ≠ .invalidWitness) : Legal s cmd (step s cmd) := by
  cases cmd with
  | post key text allocated =>
    cases ht : validText text with
    | false => simp [step,ht,reject] at h
    | true =>
      cases hk : key.bind (keyed s) with
      | none =>
        cases allocated with
        | none => simp [step,ht,hk,reject] at h
        | some id =>
          cases hf : fresh s id with
          | false => simp [step,ht,hk,hf,reject] at h
          | true => simpa [step,ht,hk,hf] using (Legal.newPost (s:=s) ht hk hf)
      | some r =>
        by_cases he : r.text = text
        · cases allocated with
          | some id => simp [step,ht,hk,he,reject] at h
          | none =>
            cases hl : lookup s r.result with
            | none => simp [step,ht,hk,he,hl,reject] at h
            | some m =>
              by_cases ha : m.actor = s.actor
              · cases hd : m.deleted with
                | true => simp [step,ht,hk,he,hl,ha,hd,reject] at h
                | false => simpa [step,ht,hk,he,hl,ha,hd] using (Legal.retry (s:=s) ht hk he hl ha hd)
              · simp [step,ht,hk,he,hl,ha,reject] at h
        · simpa [step,ht,hk,he] using (Legal.conflict (s:=s) (allocated:=allocated) ht hk he)
  | reply root text allocated =>
    cases hl : lookup s root with
    | none => cases allocated <;> simp [step,hl,reject] at h
    | some m =>
      cases allocated with
      | none => simp [step,hl,reject] at h
      | some id =>
        have guards : m.root = none ∧ m.deleted = false ∧ m.channel = s.channel ∧ fresh s id = true ∧ validText text = true := by
          by_cases gg : m.root = none ∧ m.deleted = false ∧ m.channel = s.channel ∧ fresh s id = true ∧ validText text = true
          · exact gg
          · have neg : ¬ ((((m.root = none ∧ m.deleted = false) ∧ m.channel = s.channel) ∧ fresh s id = true) ∧ validText text = true) := by simpa [and_assoc] using gg
            simp [step,hl,neg,reject] at h
        obtain ⟨hr,hd,hc,hf,ht⟩ := guards
        simpa [step,hl,hr,hd,hc,hf,ht] using (Legal.directReply (s:=s) hl hr hd hc hf ht)
  | edit id revision text =>
    cases hl : lookup s id with
    | none => simp [step,hl,reject] at h
    | some m =>
      have guards : m.actor = s.actor ∧ m.deleted = false ∧ validText text = true := by
        by_cases ha : m.actor = s.actor
        · cases hd : m.deleted with
          | true => simp [step,hl,ha,hd,reject] at h
          | false =>
            cases ht : validText text with
            | false => simp [step,hl,ha,hd,ht,reject] at h
            | true => exact ⟨ha,rfl,rfl⟩
        · simp [step,hl,ha,reject] at h
      obtain ⟨ha,hd,ht⟩ := guards
      by_cases hr : m.revision = revision
      · by_cases eq : m.text = text
        · simp [step,hl,ha,hd,ht,hr,eq,reject] at h
        · simpa [step,hl,ha,hd,ht,hr,eq] using (Legal.edit (s:=s) hl ha hd ht hr eq)
      · simpa [step,hl,ha,hd,ht,hr] using (Legal.stale (s:=s) hl ha hd ht hr)
  | read id =>
    cases hl : lookup s id with
    | none => simp [step,hl,reject] at h
    | some m =>
      have guards : m.root = none ∧ m.deleted = false := by
        by_cases gg : m.root = none ∧ m.deleted = false
        · exact gg
        · simp [step,hl,gg,reject] at h
      obtain ⟨hr,hd⟩ := guards
      simpa [step,hl,hr,hd] using (Legal.read (s:=s) hl hr hd)

theorem denied_unchanged {s cmd result} (h : Legal s cmd result)
    (denied : result.observation = .duplicateId ∨ result.observation = .revisionConflict) : result.after = s := by
  cases h <;> simp_all [create,update,reject]

theorem retry_unchanged {s key text r m} (ht : validText text = true) (hk : key.bind (keyed s) = some r)
    (he : r.text = text) (hl : lookup s r.result = some m) (ha : m.actor = s.actor) (hd : m.deleted = false) :
    step s (.post key text none) = ⟨s,.written m⟩ := legal_complete (.retry ht hk he hl ha hd)
structure Record where
  command : Command
  observed : Observation
  readback : Snapshot
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
structure Witness where
  version : Nat
  contractC2Sha256 : String
  contractC8Sha256 : String
  actor : ActorId
  channel : ChannelId
  initialReadback : Snapshot
  records : List Record
  restartReadback : Snapshot
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
inductive LegalTrace : State → List Record → State → Prop
  | nil : LegalTrace s [] s
  | cons {r result finish rest} : Legal s r.command result → result.observation = r.observed → snapshot result.after = r.readback → LegalTrace result.after rest finish → LegalTrace s (r::rest) finish

def replay (s : State) : List Record → Option State
  | [] => some s
  | r :: rest =>
    let next := step s r.command
    if decide (next.observation ≠ .invalidWitness) && decide (next.observation = r.observed) && decide (snapshot next.after = r.readback) then replay next.after rest else none

theorem replay_sound {s rs finish} (h : replay s rs = some finish) : LegalTrace s rs finish := by
  induction rs generalizing s with
  | nil => simp [replay] at h; subst finish; exact .nil
  | cons r rest ih =>
    simp only [replay] at h
    split at h
    · rename_i guard
      simp at guard
      exact .cons (step_sound guard.1.1) guard.1.2 guard.2 (ih h)
    · contradiction

def contractC2 : String := "3e388898132c93a4783dbb8a988f11ab0390567c54b8ff38cb17cfc0810a006a"
def contractC8 : String := "e436a8a06ed6bcc3aa9956717b1cb4d42468b8cfcfa95236ec1416071c9c0f26"
def finish (w : Witness) : Option State :=
  if w.version == 1 && w.contractC2Sha256 == contractC2 && w.contractC8Sha256 == contractC8 &&
      w.actor > 0 && w.channel > 0 && !w.records.isEmpty && w.records.length ≤ 64 &&
      decide (snapshot (initial w.channel w.actor) = w.initialReadback) then
    match replay (initial w.channel w.actor) w.records with
    | some s => if snapshot s = w.restartReadback then some s else none
    | none => none
  else none

theorem witness_sound {w s} (h : finish w = some s) :
    snapshot (initial w.channel w.actor) = w.initialReadback ∧ LegalTrace (initial w.channel w.actor) w.records s ∧ snapshot s = w.restartReadback := by
  unfold finish at h
  split at h
  · rename_i guard
    simp only [Bool.and_eq_true,decide_eq_true_eq] at guard
    cases hr : replay (initial w.channel w.actor) w.records with
    | none => simp [hr] at h
    | some actual =>
      simp only [hr] at h
      split at h
      · rename_i hs
        cases h
        exact ⟨guard.2,replay_sound hr,hs⟩
      · contradiction
  · contradiction
end Plasma.Messages
