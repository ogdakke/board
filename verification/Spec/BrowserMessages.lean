import Spec.Messages

/-! Browser-only refinement of the selected serial message model. The real
UI allocates creation keys for both roots and replies and sends the latest
observed message as `after` on a direct reply. C2 (a) recognizes retries by
the same author and place (channel plus root/replyTo), so a reused key at the
same place replays the landed message even when text/after changed, while a
key recorded for another author or another place is duplicate_id. Nested
replies, concurrent after races and unknown commit are modeled elsewhere. -/
namespace Plasma.BrowserMessages
abbrev MState := Plasma.Messages.State
abbrev MCommand := Plasma.Messages.Command
abbrev Observation := Plasma.Messages.Observation
structure State where
  messages : MState
  deriving Repr, DecidableEq, BEq
inductive Command
  | base (command : MCommand)
  | keyedReply (root after key : Nat) (text : String) (allocated : Option Nat)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
structure Result where
  after : State
  observation : Observation
  deriving Repr, DecidableEq, BEq

def initial (channel actor : Nat) : State := ⟨Plasma.Messages.initial channel actor⟩
def reject (s : State) : Result := ⟨s,.invalidWitness⟩
def rejectDup (s : State) : Result := ⟨s,.duplicateId⟩
def snapshot (s : State) : Plasma.Messages.Snapshot := Plasma.Messages.snapshot s.messages

def baseAllowed (_s : State) : MCommand → Bool
  | .post (some key) _ _ => key > 0
  | .post none _ _ => false
  | .reply .. => false
  | .replyKeyed .. => false
  | .edit .. | .read .. => true

def latest (s : MState) (root : Nat) : Option Nat :=
  ((s.messages.filter fun m => m.id == root || m.root == some root).getLast?).map (·.id)

def step (s : State) : Command → Result
  | .base c => if baseAllowed s c then
      let r := Plasma.Messages.step s.messages c
      ⟨⟨r.after⟩,r.observation⟩
    else reject s
  | .keyedReply root after key text allocated =>
    match Plasma.Messages.lookup s.messages root with
    | none => reject s
    | some m =>
      if ¬ (m.root = none ∧ m.deleted = false ∧ m.channel = s.messages.channel ∧
          key > 0 ∧ Plasma.Messages.validText text = true) then reject s
      else match Plasma.Messages.keyed s.messages key with
        | some r =>
          if ¬ (r.actor = s.messages.actor ∧ r.place = Plasma.Messages.replyPlace s.messages root) then rejectDup s
          else match allocated with
            | some _ => reject s
            | none =>
              match Plasma.Messages.lookup s.messages r.result with
              | some landed =>
                if landed.root = some root ∧ landed.actor = s.messages.actor ∧ landed.deleted = false then
                  ⟨s,.written landed⟩
                else reject s
              | none => reject s
        | none =>
          match allocated with
          | some id =>
            if latest s.messages root = some after ∧ Plasma.Messages.fresh s.messages id = true then
              let r := Plasma.Messages.create s.messages id (some root) text (some key)
              ⟨⟨r.after⟩,r.observation⟩
            else reject s
          | none => reject s

inductive Legal (s : State) : Command → Result → Prop
  | base {c r} : baseAllowed s c = true → Plasma.Messages.Legal s.messages c r →
      Legal s (.base c) ⟨⟨r.after⟩,r.observation⟩
  | newKeyedReply {root after key text id m} :
      Plasma.Messages.lookup s.messages root = some m → m.root = none → m.deleted = false →
      m.channel = s.messages.channel → key > 0 → Plasma.Messages.validText text = true →
      Plasma.Messages.keyed s.messages key = none → latest s.messages root = some after →
      Plasma.Messages.fresh s.messages id = true →
      Legal s (.keyedReply root after key text (some id))
        ⟨⟨(Plasma.Messages.create s.messages id (some root) text (some key)).after⟩,
          (Plasma.Messages.create s.messages id (some root) text (some key)).observation⟩
  | retryKeyedReply {root after key text r landed m} :
      Plasma.Messages.lookup s.messages root = some m → m.root = none → m.deleted = false →
      m.channel = s.messages.channel → key > 0 → Plasma.Messages.validText text = true →
      Plasma.Messages.keyed s.messages key = some r →
      r.actor = s.messages.actor → r.place = Plasma.Messages.replyPlace s.messages root →
      Plasma.Messages.lookup s.messages r.result = some landed →
      landed.root = some root → landed.actor = s.messages.actor → landed.deleted = false →
      Legal s (.keyedReply root after key text none) ⟨s,.written landed⟩
  | conflictKeyedReply {root after key text r allocated m} :
      Plasma.Messages.lookup s.messages root = some m → m.root = none → m.deleted = false →
      m.channel = s.messages.channel → key > 0 → Plasma.Messages.validText text = true →
      Plasma.Messages.keyed s.messages key = some r →
      ¬ (r.actor = s.messages.actor ∧ r.place = Plasma.Messages.replyPlace s.messages root) →
      Legal s (.keyedReply root after key text allocated) (rejectDup s)

theorem legal_complete {s cmd result} (h : Legal s cmd result) : step s cmd = result := by
  cases h with
  | base hg hb => simp [step,hg,Plasma.Messages.legal_complete hb]
  | newKeyedReply hl hr hd hc hk ht hkey ha hf =>
      simp [step,hl,hr,hd,hc,hk,ht,hkey,ha,hf]
  | retryKeyedReply hl hr hd hc hk ht hkey ha hp hlnd hroot hla hld =>
      simp [step,hl,hr,hd,hc,hk,ht,hkey,ha,hp,hlnd,hroot,hla,hld]
  | conflictKeyedReply hl hr hd hc hk ht hkey hne =>
      simp [step,hl,hr,hd,hc,hk,ht,hkey,hne,rejectDup]

theorem step_sound {s cmd} (h : (step s cmd).observation ≠ .invalidWitness) : Legal s cmd (step s cmd) := by
  cases cmd with
  | base c =>
    cases hg : baseAllowed s c with
    | false => simp [step,hg,reject] at h
    | true =>
      have hb : (Plasma.Messages.step s.messages c).observation ≠ .invalidWitness := by simpa [step,hg] using h
      simpa [step,hg] using Legal.base (s:=s) hg (Plasma.Messages.step_sound hb)
  | keyedReply root after key text allocated =>
    cases hl : Plasma.Messages.lookup s.messages root with
    | none => simp [step,hl,reject] at h
    | some m =>
      by_cases hg : m.root = none ∧ m.deleted = false ∧ m.channel = s.messages.channel ∧
          key > 0 ∧ Plasma.Messages.validText text = true
      · obtain ⟨hr,hd,hc,hk,ht⟩ := hg
        cases hkey : Plasma.Messages.keyed s.messages key with
        | none =>
          cases allocated with
          | none => simp [step,hl,hr,hd,hc,hk,ht,hkey,reject] at h
          | some id =>
            by_cases ha : latest s.messages root = some after ∧ Plasma.Messages.fresh s.messages id = true
            · obtain ⟨haf,hf⟩ := ha
              simpa [step,hl,hr,hd,hc,hk,ht,hkey,haf,hf] using
                (Legal.newKeyedReply (s:=s) hl hr hd hc hk ht hkey haf hf)
            · have hna : ¬ (latest s.messages root = some after ∧ Plasma.Messages.fresh s.messages id = true) := ha
              simp [step,hl,hr,hd,hc,hk,ht,hkey,hna,reject] at h
        | some r =>
          by_cases hsame : r.actor = s.messages.actor ∧ r.place = Plasma.Messages.replyPlace s.messages root
          · obtain ⟨har,hpr⟩ := hsame
            cases allocated with
            | some _ => simp [step,hl,hr,hd,hc,hk,ht,hkey,har,hpr,reject] at h
            | none =>
              cases hlnd : Plasma.Messages.lookup s.messages r.result with
              | none => simp [step,hl,hr,hd,hc,hk,ht,hkey,har,hpr,hlnd,reject] at h
              | some landed =>
                by_cases hroot : landed.root = some root
                · by_cases hla : landed.actor = s.messages.actor
                  · cases hld : landed.deleted with
                    | true => simp [step,hl,hr,hd,hc,hk,ht,hkey,har,hpr,hlnd,hroot,hla,hld,reject] at h
                    | false => simpa [step,hl,hr,hd,hc,hk,ht,hkey,har,hpr,hlnd,hroot,hla,hld] using
                        (Legal.retryKeyedReply (s:=s) hl hr hd hc hk ht hkey har hpr hlnd hroot hla hld)
                  · simp [step,hl,hr,hd,hc,hk,ht,hkey,har,hpr,hlnd,hroot,hla,reject] at h
                · simp [step,hl,hr,hd,hc,hk,ht,hkey,har,hpr,hlnd,hroot,reject] at h
          · have hconf : ¬ (r.actor = s.messages.actor ∧ r.place = Plasma.Messages.replyPlace s.messages root) := hsame
            simpa [step,hl,hr,hd,hc,hk,ht,hkey,hconf,rejectDup] using
              (Legal.conflictKeyedReply (s:=s) (allocated:=allocated) hl hr hd hc hk ht hkey hconf)
      · have neg : ¬ (m.root = none ∧ m.deleted = false ∧ m.channel = s.messages.channel ∧
            key > 0 ∧ Plasma.Messages.validText text = true) := hg
        simp [step,hl,neg,reject] at h

structure Record where
  command : Command
  observed : Observation
  readback : Plasma.Messages.Snapshot
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
structure Witness where
  version : Nat
  contractC2Sha256 : String
  contractC8Sha256 : String
  actor : Nat
  channel : Nat
  initialReadback : Plasma.Messages.Snapshot
  records : List Record
  restartReadback : Plasma.Messages.Snapshot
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
  if w.version == 2 && w.contractC2Sha256 == contractC2 && w.contractC8Sha256 == contractC8 &&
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
end Plasma.BrowserMessages
