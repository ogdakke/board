import Spec.Core

/-! Selected F4/F14 one-current-owner, one-channel, text-only serial message
roundtrip. C2 (a) message idempotency is modeled by same author and place
(channel plus root/replyTo), not by a request digest: a changed payload at the
same place replays the landed message, while another author or another place
is duplicate_id; task batch keeps its own digest and is outside this model.
Allocation IDs are symbolic observations, not opaque ID ordering.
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
/-- C2 post/reply retry place: channel plus root/replyTo. Text, labels,
attachments and after do not identify a post key retry. -/
structure Place where
  channel : ChannelId
  root : Option MessageId
  replyTo : Option MessageId
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
structure Receipt where
  actor : ActorId
  key : Nat
  place : Place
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
  | replyKeyed (key : Nat) (root : MessageId) (text : String) (allocated : Option MessageId)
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
/-- Creation keys are unique in the workspace operation namespace. A key
recorded for another author or another place is a duplicate, never a second
create or a replay. -/
def keyed (s : State) (key : Nat) : Option Receipt := s.receipts.find? (fun r => r.key == key)
def rootPlace (s : State) : Place := ⟨s.channel,none,none⟩
def replyPlace (s : State) (root : MessageId) : Place := ⟨s.channel,some root,none⟩
def validText (t : String) : Bool :=
  t.toList.any (fun c => !c.isWhitespace) &&
  t.toList.all (fun c => c != '\x00' && c != '@') &&
  (t.toList.map (fun c => if c.toNat > 65535 then 2 else 1)).sum ≤ 10000
def fresh (s : State) (id : MessageId) : Bool := id > 0 && (lookup s id).isNone
def create (s : State) (id : MessageId) (root : Option MessageId) (text : String) (key : Option Nat) : Result :=
  let m : Message := ⟨id,s.channel,s.actor,root,none,text,1,1,false⟩
  let ev : Event := ⟨s.events.length+1,s.actor,s.channel,id,"message.created",root.getD id,root,1,none⟩
  let place : Place := ⟨s.channel,root,none⟩
  let rs : List Receipt := match key with | none => [] | some k => [⟨s.actor,k,place,id⟩]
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
        if ¬ (r.actor = s.actor ∧ r.place = rootPlace s) then reject s .duplicateId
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
  | .replyKeyed key root text allocated =>
    match lookup s root with
    | none => reject s .invalidWitness
    | some m =>
      if ¬ (m.root = none ∧ m.deleted = false ∧ m.channel = s.channel ∧ validText text = true) then reject s .invalidWitness
      else match keyed s key with
        | some r =>
          if ¬ (r.actor = s.actor ∧ r.place = replyPlace s root) then reject s .duplicateId
          else if allocated.isSome then reject s .invalidWitness
          else match lookup s r.result with
            | some landed => if landed.root == some root && landed.actor == s.actor && !landed.deleted then ⟨s,.written landed⟩ else reject s .invalidWitness
            | none => reject s .invalidWitness
        | none => match allocated with
          | some id => if fresh s id then create s id (some root) text (some key) else reject s .invalidWitness
          | none => reject s .invalidWitness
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
  | retryPost {key text r m} : validText text = true → key.bind (keyed s) = some r →
      r.actor = s.actor → r.place = rootPlace s →
      lookup s r.result = some m → m.actor = s.actor → m.deleted = false →
      Legal s (.post key text none) ⟨s,.written m⟩
  | conflictPost {key text r allocated} : validText text = true → key.bind (keyed s) = some r →
      ¬ (r.actor = s.actor ∧ r.place = rootPlace s) →
      Legal s (.post key text allocated) (reject s .duplicateId)
  | directReply {root text id m} : lookup s root = some m → m.root = none → m.deleted = false →
      m.channel = s.channel → fresh s id = true → validText text = true → Legal s (.reply root text (some id)) (create s id (some root) text none)
  | newReplyKeyed {key root text id m} : lookup s root = some m → m.root = none → m.deleted = false →
      m.channel = s.channel → validText text = true → keyed s key = none → fresh s id = true →
      Legal s (.replyKeyed key root text (some id)) (create s id (some root) text (some key))
  | retryReplyKeyed {key root text r landed m} : lookup s root = some m → m.root = none → m.deleted = false →
      m.channel = s.channel → validText text = true → keyed s key = some r →
      r.actor = s.actor → r.place = replyPlace s root →
      lookup s r.result = some landed → landed.root = some root → landed.actor = s.actor → landed.deleted = false →
      Legal s (.replyKeyed key root text none) ⟨s,.written landed⟩
  | conflictReplyKeyed {key root text r allocated m} : lookup s root = some m → m.root = none → m.deleted = false →
      m.channel = s.channel → validText text = true → keyed s key = some r →
      ¬ (r.actor = s.actor ∧ r.place = replyPlace s root) →
      Legal s (.replyKeyed key root text allocated) (reject s .duplicateId)
  | edit {id revision text m} : lookup s id = some m → m.actor = s.actor → m.deleted = false →
      validText text = true → m.revision = revision → m.text ≠ text → Legal s (.edit id revision text) (update s m text)
  | stale {id revision text m} : lookup s id = some m → m.actor = s.actor → m.deleted = false →
      validText text = true → m.revision ≠ revision → Legal s (.edit id revision text) (reject s .revisionConflict)
  | read {id m} : lookup s id = some m → m.root = none → m.deleted = false →
      Legal s (.read id) ⟨s,.thread m (s.messages.filter (fun r => r.root == some id && !r.deleted))⟩

theorem legal_complete {s cmd result} (h : Legal s cmd result) : step s cmd = result := by
  cases h with
  | newPost ht hk hf => simp [step,ht,hk,hf]
  | retryPost ht hk ha hp hl ham hd => simp [step,ht,hk,ha,hp,hl,ham,hd]
  | conflictPost ht hk hne => simp [step,ht,hk,hne]
  | directReply hl hr hd hc hf ht => simp [step,hl,hr,hd,hc,hf,ht]
  | newReplyKeyed hl hr hd hc ht hk hf => simp [step,hl,hr,hd,hc,ht,hk,hf]
  | retryReplyKeyed hl hr hd hc ht hk ha hp hlnd hroot hla hld => simp [step,hl,hr,hd,hc,ht,hk,ha,hp,hlnd,hroot,hla,hld]
  | conflictReplyKeyed hl hr hd hc ht hk hne => simp [step,hl,hr,hd,hc,ht,hk,hne]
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
        by_cases hsame : r.actor = s.actor ∧ r.place = rootPlace s
        · obtain ⟨ha,hp⟩ := hsame
          cases allocated with
          | some id => simp [step,ht,hk,ha,hp,reject] at h
          | none =>
            cases hl : lookup s r.result with
            | none => simp [step,ht,hk,ha,hp,hl,reject] at h
            | some m =>
              by_cases ham : m.actor = s.actor
              · cases hd : m.deleted with
                | true => simp [step,ht,hk,ha,hp,hl,ham,hd,reject] at h
                | false => simpa [step,ht,hk,ha,hp,hl,ham,hd] using (Legal.retryPost (s:=s) ht hk ha hp hl ham hd)
              · simp [step,ht,hk,ha,hp,hl,ham,reject] at h
        · have hconf : ¬ (r.actor = s.actor ∧ r.place = rootPlace s) := hsame
          simpa [step,ht,hk,hconf] using (Legal.conflictPost (s:=s) (allocated:=allocated) ht hk hconf)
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
  | replyKeyed key root text allocated =>
    cases hl : lookup s root with
    | none => simp [step,hl,reject] at h
    | some m =>
      by_cases hg : m.root = none ∧ m.deleted = false ∧ m.channel = s.channel ∧ validText text = true
      · obtain ⟨hr,hd,hc,ht⟩ := hg
        cases hk : keyed s key with
        | none =>
          cases allocated with
          | none => simp [step,hl,hr,hd,hc,ht,hk,reject] at h
          | some id =>
            cases hf : fresh s id with
            | false => simp [step,hl,hr,hd,hc,ht,hk,hf,reject] at h
            | true => simpa [step,hl,hr,hd,hc,ht,hk,hf] using (Legal.newReplyKeyed (s:=s) hl hr hd hc ht hk hf)
        | some r =>
          by_cases hsame : r.actor = s.actor ∧ r.place = replyPlace s root
          · obtain ⟨ha,hp⟩ := hsame
            cases allocated with
            | some id => simp [step,hl,hr,hd,hc,ht,hk,ha,hp,reject] at h
            | none =>
              cases hlnd : lookup s r.result with
              | none => simp [step,hl,hr,hd,hc,ht,hk,ha,hp,hlnd,reject] at h
              | some landed =>
                by_cases hroot : landed.root = some root
                · by_cases hla : landed.actor = s.actor
                  · cases hld : landed.deleted with
                    | true => simp [step,hl,hr,hd,hc,ht,hk,ha,hp,hlnd,hroot,hla,hld,reject] at h
                    | false => simpa [step,hl,hr,hd,hc,ht,hk,ha,hp,hlnd,hroot,hla,hld] using (Legal.retryReplyKeyed (s:=s) hl hr hd hc ht hk ha hp hlnd hroot hla hld)
                  · simp [step,hl,hr,hd,hc,ht,hk,ha,hp,hlnd,hroot,hla,reject] at h
                · simp [step,hl,hr,hd,hc,ht,hk,ha,hp,hlnd,hroot,reject] at h
          · have hconf : ¬ (r.actor = s.actor ∧ r.place = replyPlace s root) := hsame
            simpa [step,hl,hr,hd,hc,ht,hk,hconf] using
              (Legal.conflictReplyKeyed (s:=s) (allocated:=allocated) hl hr hd hc ht hk hconf)
      · have neg : ¬ (m.root = none ∧ m.deleted = false ∧ m.channel = s.channel ∧ validText text = true) := hg
        simp [step,hl,neg,reject] at h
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
    (ha : r.actor = s.actor) (hp : r.place = rootPlace s)
    (hl : lookup s r.result = some m) (ham : m.actor = s.actor) (hd : m.deleted = false) :
    step s (.post key text none) = ⟨s,.written m⟩ := legal_complete (.retryPost ht hk ha hp hl ham hd)

/-- C2 (a): changed payload at the same author/place replays the landed message. -/
theorem changed_text_same_place_replays {s key text r m} (ht : validText text = true)
    (hk : key.bind (keyed s) = some r) (ha : r.actor = s.actor) (hp : r.place = rootPlace s)
    (hl : lookup s r.result = some m) (ham : m.actor = s.actor) (hd : m.deleted = false) :
    step s (.post key text none) = ⟨s,.written m⟩ :=
  legal_complete (.retryPost ht hk ha hp hl ham hd)

/-- C2 (a) negative neighbor: another author using the key gets 409 duplicate_id. -/
theorem other_author_key_conflict {s key text r allocated} (ht : validText text = true)
    (hk : key.bind (keyed s) = some r) (hne : r.actor ≠ s.actor) :
    step s (.post key text allocated) = reject s .duplicateId := by
  have hconf : ¬ (r.actor = s.actor ∧ r.place = rootPlace s) := fun h => hne h.1
  exact legal_complete (.conflictPost ht hk hconf)

/-- C2 (a) negative neighbor: same author in another place gets 409 duplicate_id. -/
theorem other_place_key_conflict {s key text r allocated} (ht : validText text = true)
    (hk : key.bind (keyed s) = some r) (hne : r.place ≠ rootPlace s) :
    step s (.post key text allocated) = reject s .duplicateId := by
  have hconf : ¬ (r.actor = s.actor ∧ r.place = rootPlace s) := fun h => hne h.2
  exact legal_complete (.conflictPost ht hk hconf)

/-- C2 (a) reply retry: same author/root place replays the landed reply for changed text. -/
theorem reply_changed_text_same_place_replays {s key root text r landed m} (ht : validText text = true)
    (hl : lookup s root = some m) (hr : m.root = none) (hd : m.deleted = false) (hc : m.channel = s.channel)
    (hk : keyed s key = some r) (ha : r.actor = s.actor) (hp : r.place = replyPlace s root)
    (hlnd : lookup s r.result = some landed) (hroot : landed.root = some root)
    (hla : landed.actor = s.actor) (hld : landed.deleted = false) :
    step s (.replyKeyed key root text none) = ⟨s,.written landed⟩ :=
  legal_complete (.retryReplyKeyed hl hr hd hc ht hk ha hp hlnd hroot hla hld)

/-- C2 (a) reply negative neighbor: different author or root/place gets duplicate_id. -/
theorem reply_other_place_key_conflict {s key root text r allocated m} (ht : validText text = true)
    (hl : lookup s root = some m) (hr : m.root = none) (hd : m.deleted = false) (hc : m.channel = s.channel)
    (hk : keyed s key = some r) (hne : ¬ (r.actor = s.actor ∧ r.place = replyPlace s root)) :
    step s (.replyKeyed key root text allocated) = reject s .duplicateId := by
  exact legal_complete (.conflictReplyKeyed (s:=s) (allocated:=allocated) hl hr hd hc ht hk hne)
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

def contractC2 : String := "aa60471099508861d4b553c8a3b2e679ee09675824a754c1fc36e923f7466c20"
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
