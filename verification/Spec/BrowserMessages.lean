import Spec.Messages

/-! Browser-only refinement of the selected serial message model. The real
UI allocates creation keys for both roots and replies and sends the latest
observed message as `after` on a direct reply. This model never drops the
reply receipt or silently treats it as a root receipt. It deliberately
rejects reply-key reuse (including cross-kind root retries); those cases,
nested replies, unknown commit and concurrent after races need other lanes. -/
namespace Plasma.BrowserMessages
abbrev MState := Plasma.Messages.State
abbrev MCommand := Plasma.Messages.Command
abbrev Observation := Plasma.Messages.Observation
structure State where
  messages : MState
  replyKeys : List Nat
  deriving Repr, DecidableEq, BEq
inductive Command
  | base (command : MCommand)
  | keyedReply (root after key : Nat) (text : String) (allocated : Nat)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
structure Result where
  after : State
  observation : Observation
  deriving Repr, DecidableEq, BEq

def initial (channel actor : Nat) : State := ⟨Plasma.Messages.initial channel actor, []⟩
def reject (s : State) : Result := ⟨s,.invalidWitness⟩
def snapshot (s : State) : Plasma.Messages.Snapshot := Plasma.Messages.snapshot s.messages

def baseAllowed (s : State) : MCommand → Bool
  | .post (some key) _ _ => key > 0 && !s.replyKeys.contains key
  | .post none _ _ => false
  | .reply .. => false
  | .edit .. | .read .. => true

def latest (s : MState) (root : Nat) : Option Nat :=
  ((s.messages.filter fun m => m.id == root || m.root == some root).getLast?).map (·.id)

def step (s : State) : Command → Result
  | .base c => if baseAllowed s c then
      let r := Plasma.Messages.step s.messages c
      ⟨{s with messages := r.after},r.observation⟩
    else reject s
  | .keyedReply root after key text id =>
    match Plasma.Messages.lookup s.messages root with
    | none => reject s
    | some m =>
      if m.root = none ∧ m.deleted = false ∧ m.channel = s.messages.channel ∧
          latest s.messages root = some after ∧ key > 0 ∧
          Plasma.Messages.keyed s.messages key = none ∧
          Plasma.Messages.fresh s.messages id = true ∧ Plasma.Messages.validText text = true then
        let r := Plasma.Messages.create s.messages id (some root) text (some key)
        ⟨⟨r.after,s.replyKeys ++ [key]⟩,r.observation⟩
      else reject s

inductive Legal (s : State) : Command → Result → Prop
  | base {c r} : baseAllowed s c = true → Plasma.Messages.Legal s.messages c r →
      Legal s (.base c) ⟨{s with messages := r.after},r.observation⟩
  | keyedReply {root after key text id m} :
      Plasma.Messages.lookup s.messages root = some m → m.root = none → m.deleted = false →
      m.channel = s.messages.channel → latest s.messages root = some after → key > 0 →
      Plasma.Messages.keyed s.messages key = none → Plasma.Messages.fresh s.messages id = true →
      Plasma.Messages.validText text = true →
      Legal s (.keyedReply root after key text id)
        ⟨⟨(Plasma.Messages.create s.messages id (some root) text (some key)).after,s.replyKeys ++ [key]⟩,
          (Plasma.Messages.create s.messages id (some root) text (some key)).observation⟩

theorem legal_complete {s cmd result} (h : Legal s cmd result) : step s cmd = result := by
  cases h with
  | base hg hb => simp [step,hg,Plasma.Messages.legal_complete hb]
  | keyedReply hl hr hd hc ha hk hkey hf ht => simp [step,hl,hr,hd,hc,ha,hk,hkey,hf,ht]

theorem step_sound {s cmd} (h : (step s cmd).observation ≠ .invalidWitness) : Legal s cmd (step s cmd) := by
  cases cmd with
  | base c =>
    cases hg : baseAllowed s c with
    | false => simp [step,hg,reject] at h
    | true =>
      have hb : (Plasma.Messages.step s.messages c).observation ≠ .invalidWitness := by simpa [step,hg] using h
      simpa [step,hg] using Legal.base (s:=s) hg (Plasma.Messages.step_sound hb)
  | keyedReply root after key text id =>
    cases hl : Plasma.Messages.lookup s.messages root with
    | none => simp [step,hl,reject] at h
    | some m =>
      have guards : m.root = none ∧ m.deleted = false ∧ m.channel = s.messages.channel ∧
          latest s.messages root = some after ∧ key > 0 ∧ Plasma.Messages.keyed s.messages key = none ∧
          Plasma.Messages.fresh s.messages id = true ∧ Plasma.Messages.validText text = true := by
        by_cases g : m.root = none ∧ m.deleted = false ∧ m.channel = s.messages.channel ∧
          latest s.messages root = some after ∧ key > 0 ∧ Plasma.Messages.keyed s.messages key = none ∧
          Plasma.Messages.fresh s.messages id = true ∧ Plasma.Messages.validText text = true
        · exact g
        · simp only [step,hl,if_neg g,reject] at h
          contradiction
      obtain ⟨hr,hd,hc,ha,hk,hkey,hf,ht⟩ := guards
      simpa [step,hl,hr,hd,hc,ha,hk,hkey,hf,ht] using Legal.keyedReply (s:=s) hl hr hd hc ha hk hkey hf ht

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

def finish (w : Witness) : Option State :=
  if w.version == 2 && w.contractC2Sha256 == Plasma.Messages.contractC2 && w.contractC8Sha256 == Plasma.Messages.contractC8 &&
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
