import Spec.Messages

/-! Selected real UI transport loss and current-owner keyed reconciliation.
The independent durable observer, never the caller response, supplies the
optional allocation for the uncertain write. Both possible durable outcomes
have the identical client observation. Missing lookup permits only identical
key+content retry in this selected still-authorized serial scope; it is not
general rollback knowledge, and other authority/expiry/races are excluded. -/
namespace Plasma.BrowserUncertain
open Plasma.Messages
structure Pending where
  key : Nat
  text : String
  reviewed : Bool
  deriving Repr, DecidableEq, BEq
structure ClientState where
  durable : Plasma.Messages.State
  pending : Option Pending
  deriving Repr, DecidableEq, BEq
inductive Command
  | loss (key : Nat) (text : String) (allocated : Option Nat)
  | refresh (key : Nat)
  | retry (key : Nat) (text : String) (allocated : Nat)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
inductive Observation
  | unknownCommit
  | found (message : Message)
  | missing
  | written (message : Message)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson
structure Result where
  after : ClientState
  observation : Observation
  deriving Repr, DecidableEq, BEq

def initial (channel actor : Nat) : ClientState := ⟨Plasma.Messages.initial channel actor,none⟩
def snap (s : ClientState) := Plasma.Messages.snapshot s.durable
def eligible (s : ClientState) (key : Nat) (text : String) : Prop :=
  s.pending = none ∧ key > 0 ∧ validText text = true ∧ keyed s.durable key = none
instance (s : ClientState) (key : Nat) (text : String) : Decidable (eligible s key text) := by
  unfold eligible; infer_instance

def step (s : ClientState) : Command → Option Result
  | .loss key text allocated =>
    if eligible s key text then
      match allocated with
      | none => some ⟨{s with pending := some ⟨key,text,false⟩},.unknownCommit⟩
      | some id =>
        if fresh s.durable id = true then
          some ⟨⟨(create s.durable id none text (some key)).after,some ⟨key,text,false⟩⟩,.unknownCommit⟩
        else none
    else none
  | .refresh key =>
    match s.pending with
    | none => none
    | some p =>
      if p.key = key ∧ p.reviewed = false then
        match keyed s.durable key with
        | none => some ⟨{s with pending := some {p with reviewed := true}},.missing⟩
        | some r =>
          match lookup s.durable r.result with
          | none => none
          | some m =>
            if r.actor = s.durable.actor ∧ r.place = rootPlace s.durable ∧
                m.text = p.text ∧ m.actor = s.durable.actor ∧
                m.channel = s.durable.channel ∧ m.deleted = false then
              some ⟨{s with pending := none},.found m⟩
            else none
      else none
  | .retry key text allocated =>
    if s.pending = some ⟨key,text,true⟩ ∧ keyed s.durable key = none ∧ fresh s.durable allocated = true ∧ validText text = true then
      let r := create s.durable allocated none text (some key)
      match r.observation with
      | .written m => some ⟨⟨r.after,none⟩,.written m⟩
      | _ => none
    else none

inductive Legal (s : ClientState) : Command → Result → Prop
  | lossMissing {key text} : eligible s key text →
    Legal s (.loss key text none) ⟨{s with pending := some ⟨key,text,false⟩},.unknownCommit⟩
  | lossCommitted {key text id} : eligible s key text → fresh s.durable id = true →
    Legal s (.loss key text (some id)) ⟨⟨(create s.durable id none text (some key)).after,some ⟨key,text,false⟩⟩,.unknownCommit⟩
  | refreshMissing {key p} : s.pending = some p → p.key = key → p.reviewed = false → keyed s.durable key = none →
    Legal s (.refresh key) ⟨{s with pending := some {p with reviewed := true}},.missing⟩
  | refreshFound {key p r m} : s.pending = some p → p.key = key → p.reviewed = false →
    keyed s.durable key = some r → lookup s.durable r.result = some m →
    r.actor = s.durable.actor → r.place = rootPlace s.durable →
    m.text = p.text → m.actor = s.durable.actor → m.channel = s.durable.channel → m.deleted = false →
    Legal s (.refresh key) ⟨{s with pending := none},.found m⟩
  | retry {key text id m} : s.pending = some ⟨key,text,true⟩ → keyed s.durable key = none →
    fresh s.durable id = true → validText text = true → (create s.durable id none text (some key)).observation = .written m →
    Legal s (.retry key text id) ⟨⟨(create s.durable id none text (some key)).after,none⟩,.written m⟩

theorem loss_is_unknown {s key text allocated result} (h : Legal s (.loss key text allocated) result) :
    result.observation = .unknownCommit := by cases h <;> rfl

theorem retry_requires_review {s key text allocated result} (h : Legal s (.retry key text allocated) result) :
    s.pending = some ⟨key,text,true⟩ := by cases h; assumption

theorem legal_complete {s cmd result} (h : Legal s cmd result) : step s cmd = some result := by
  cases h with
  | lossMissing he => simp [step,he]
  | lossCommitted he hf => simp [step,he,hf]
  | refreshMissing hp hk hv hr => simp [step,hp,hk,hv,hr]
  | refreshFound hp hk hv hr hm hra hpl hmt ha hc hd => simp [step,hp,hk,hv,hr,hm,hra,hpl,hmt,ha,hc,hd]
  | retry hp hk hf ht hm => simp [step,hp,hk,hf,ht,hm]

theorem step_sound {s cmd result} (h : step s cmd = some result) : Legal s cmd result := by
  cases cmd with
  | loss key text allocated =>
    by_cases he : eligible s key text
    · cases allocated with
      | none =>
        simp [step,he] at h
        subst result
        exact .lossMissing he
      | some id =>
        by_cases hf : fresh s.durable id = true
        · simp [step,he,hf] at h
          subst result
          exact .lossCommitted he hf
        · simp [step,he,hf] at h
    · simp [step,he] at h
  | refresh key =>
    simp only [step] at h
    split at h
    · contradiction
    · rename_i p hp
      split at h
      · rename_i hpv
        split at h
        · rename_i hr
          injection h with hres
          subst result
          exact .refreshMissing hp hpv.1 hpv.2 hr
        · rename_i r hr
          split at h
          · contradiction
          · rename_i m hm
            split at h
            · rename_i hs
              injection h with hres
              subst result
              exact .refreshFound hp hpv.1 hpv.2 hr hm hs.1 hs.2.1 hs.2.2.1 hs.2.2.2.1 hs.2.2.2.2.1 hs.2.2.2.2.2
            · contradiction
      · contradiction
  | retry key text allocated =>
    simp only [step] at h
    split at h
    · rename_i hs
      split at h
      · rename_i m hm
        injection h with hr
        subst result
        exact .retry hs.1 hs.2.1 hs.2.2.1 hs.2.2.2 hm
      all_goals contradiction
    · contradiction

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
inductive LegalTrace : ClientState → List Record → ClientState → Prop
  | nil : LegalTrace s [] s
  | cons {r result finish rest} : Legal s r.command result → result.observation = r.observed →
    snap result.after = r.readback → LegalTrace result.after rest finish → LegalTrace s (r::rest) finish
def replay (s : ClientState) : List Record → Option ClientState
  | [] => some s
  | r::rest => match step s r.command with
    | none => none
    | some next => if next.observation = r.observed ∧ snap next.after = r.readback then replay next.after rest else none

theorem replay_sound {s rs finish} (h : replay s rs = some finish) : LegalTrace s rs finish := by
  induction rs generalizing s with
  | nil => simp [replay] at h; subst finish; exact .nil
  | cons r rest ih =>
    simp only [replay] at h
    split at h
    · contradiction
    · rename_i next hstep
      split at h
      · rename_i hs
        exact .cons (step_sound hstep) hs.1 hs.2 (ih h)
      · contradiction

def finish (w : Witness) : Option ClientState :=
  if w.version = 2 ∧ w.contractC2Sha256 = Plasma.Messages.contractC2 ∧ w.contractC8Sha256 = Plasma.Messages.contractC8 ∧
    w.actor > 0 ∧ w.channel > 0 ∧ w.records.length = 5 ∧ snap (initial w.channel w.actor) = w.initialReadback then
    match replay (initial w.channel w.actor) w.records with
    | none => none
    | some s => if s.pending = none ∧ snap s = w.restartReadback then some s else none
  else none

theorem witness_sound {w s} (h : finish w = some s) :
  snap (initial w.channel w.actor) = w.initialReadback ∧ LegalTrace (initial w.channel w.actor) w.records s ∧
  s.pending = none ∧ snap s = w.restartReadback := by
  unfold finish at h
  split at h
  · rename_i hw
    split at h
    · contradiction
    · rename_i f hr
      split at h
      · rename_i hf
        injection h with hsf
        subst s
        exact ⟨hw.2.2.2.2.2.2,replay_sound hr,hf.1,hf.2⟩
      · contradiction
  · contradiction

end Plasma.BrowserUncertain
