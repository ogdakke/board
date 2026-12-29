import Spec.Core

/-! F6: bounded ordered replay under a fixed authoritative log snapshot.
F5 supplies append/commit ordering; this model does not assert an SQL
implementation or cross-snapshot freshness. Positions, retention floor, raw
scan counts and policy are private model state. Wire frames contain only
public event payload or a symbolic opaque token. Current authentication,
normalized filters, stable scope epochs, token authenticity and transport
acceptance are explicit trusted inputs. -/
namespace Plasma.Delivery

structure Filter where
  kinds : Option (List Nat)
  channel : Option ChannelId
  subject : Option (Nat × Nat)
  deriving Repr, DecidableEq, BEq

structure BindCore where
  namespaceId : Nat
  version : Nat
  workspace : WorkspaceId
  principal : PrincipalId
  scopeId : Nat
  filter : Filter
  deriving Repr, DecidableEq, BEq

structure Binding where
  core : BindCore
  epoch : Epoch
  deriving Repr, DecidableEq, BEq

structure Policy where
  workspaceRead : Bool
  visibleChannels : List ChannelId
  registeredKinds : List Nat
  deriving Repr, DecidableEq, BEq

structure Current where
  authenticated : Bool
  binding : Binding
  policy : Policy
  deriving Repr, DecidableEq, BEq

structure Event where
  id : Nat
  workspace : WorkspaceId
  channel : Option ChannelId
  recipient : Option PrincipalId
  actor : ActorId
  kind : Nat
  subjectType : Nat
  subjectId : Nat
  version : Nat
  deriving Repr, DecidableEq, BEq

structure PublicEvent where
  id : Nat
  workspace : WorkspaceId
  channel : Option ChannelId
  actor : ActorId
  kind : Nat
  subjectType : Nat
  subjectId : Nat
  version : Nat
  deriving Repr, DecidableEq, BEq

def publicEvent (e : Event) : PublicEvent :=
  ⟨e.id,e.workspace,e.channel,e.actor,e.kind,e.subjectType,e.subjectId,e.version⟩

theorem private_recipient_not_public (e : Event) (p : Option PrincipalId) :
    publicEvent {e with recipient := p} = publicEvent e := rfl

private def optionalMatch [DecidableEq α] (want : Option α) (observed : α) : Bool :=
  match want with | none => true | some x => decide (x = observed)

def filterMatches (f : Filter) (e : Event) : Bool :=
  (match f.kinds with | none => true | some ks => ks.contains e.kind) &&
  (match f.channel with | none => true | some c => decide (e.channel = some c)) &&
  optionalMatch f.subject (e.subjectType,e.subjectId)

def eligible (b : Binding) (p : Policy) (e : Event) : Bool :=
  p.workspaceRead && decide (e.workspace = b.core.workspace) &&
  p.registeredKinds.contains e.kind &&
  (match e.channel with | none => true | some c => p.visibleChannels.contains c) &&
  optionalMatch e.recipient b.core.principal && filterMatches b.core.filter e

theorem eligible_workspace {b p e} (h : eligible b p e = true) :
    e.workspace = b.core.workspace := by
  simp only [eligible, Bool.and_eq_true, decide_eq_true_eq] at h
  exact h.1.1.1.1.2

theorem eligible_recipient {b p e} (h : eligible b p e = true) :
    e.recipient = none ∨ e.recipient = some b.core.principal := by
  simp only [eligible, Bool.and_eq_true] at h
  have hm := h.1.2
  cases hr : e.recipient with
  | none => exact .inl rfl
  | some i =>
      simp [optionalMatch, hr] at hm
      exact .inr (congrArg some hm)

structure Cursor where
  token : TokenId
  authentic : Bool -- trusted AEAD/durable lookup validation
  binding : Binding
  position : LogPosition
  expiresAt : LogicalTime
  deriving Repr, DecidableEq, BEq

inductive Reject
  | cursorInvalid | cursorExpired | permissionDenied | scopeChanged | disconnected | integrity
  deriving Repr, DecidableEq, BEq

/-- Cursor start is exclusive. Equal floor valid; ahead of authoritative
head invalid. Current authorization checked before any data access. -/
def validateCursor (ctx : Current) (c : Cursor) (floor head now : Nat) : Option Reject :=
  if ctx.authenticated = false ∨ ctx.policy.workspaceRead = false then some .permissionDenied
  else if c.authentic = false ∨ c.binding.core ≠ ctx.binding.core ∨ c.position > head then some .cursorInvalid
  else if c.binding.epoch ≠ ctx.binding.epoch then some .scopeChanged
  else if c.position < floor ∨ c.expiresAt ≤ now then some .cursorExpired
  else none

structure Queued where
  pos : LogPosition
  event : Event
  deriving Repr, DecidableEq, BEq

abbrev Log := List Event

def eventAt (log : Log) (p : Nat) : Option Event :=
  if p = 0 then none else log[p-1]?

structure State where
  binding : Binding
  policy : Policy
  floor : Nat
  start : Nat
  scanned : Nat
  issued : Nat
  acknowledged : Nat
  checkpointToken : Option TokenId
  ackToken : Option TokenId
  minted : List TokenId
  queue : List Queued
  sent : List Nat -- ghost history, not an actual wire field or server ack
  online : Bool
  capacity : Nat
  deriving Repr, DecidableEq, BEq

inductive Frame
  | event (value : PublicEvent)
  | checkpoint (opaqueToken : TokenId)
  | heartbeat
  | terminated (reason : Reject)
  deriving Repr, DecidableEq, BEq

structure Result where
  after : State
  frame : Option Frame
  deriving Repr, DecidableEq, BEq

def Ready (s : State) (ctx : Current) : Prop :=
  s.online = true ∧ ctx.authenticated = true ∧
  ctx.binding = s.binding ∧ ctx.policy = s.policy ∧
  ctx.policy.workspaceRead = true ∧ s.floor ≤ s.acknowledged

instance (s : State) (ctx : Current) : Decidable (Ready s ctx) := by
  unfold Ready
  infer_instance

def failure (s : State) (ctx : Current) : Reject :=
  if s.online = false then .disconnected
  else if ctx.authenticated = false ∨ ctx.policy.workspaceRead = false then .permissionDenied
  else if ctx.binding ≠ s.binding ∨ ctx.policy ≠ s.policy then .scopeChanged
  else .cursorExpired

/-- A lost connection or failed current-policy check discards buffered events,
and resets unprocessed scan and checkpoint to the last client persisted
cursor. Previously accepted transport events may repeat; the ghost records
they were transported, not application processing. -/
def closed (s : State) : State :=
  {s with scanned := s.acknowledged, issued := s.acknowledged,
          checkpointToken := s.ackToken, queue := [], online := false}

def stop (s : State) (reason : Reject) : Result :=
  ⟨closed s,some (.terminated reason)⟩

def quiet (s : State) : Result := ⟨s,none⟩

def init (ctx : Current) (c : Cursor) (floor capacity : Nat) : State :=
  ⟨ctx.binding,ctx.policy,floor,c.position,c.position,c.position,c.position,
   some c.token,some c.token,[c.token],[],[],true,capacity⟩

def openSession (log : Log) (ctx : Current) (c : Cursor) (floor now capacity : Nat) :
    Except Reject State :=
  match validateCursor ctx c floor log.length now with
  | some reason => .error reason
  | none => if floor ≤ log.length then .ok (init ctx c floor capacity) else .error .integrity

/-- One raw row per scan step; no raw progress frame. If queue full and next
row eligible, don't consume that row. Filtered rows can advance scan alone. -/
def scanOne (log : Log) (s : State) (ctx : Current) : Result :=
  if Ready s ctx then
    if s.scanned < log.length then
      match eventAt log (s.scanned+1) with
      | none => stop s .integrity
      | some e =>
        if eligible s.binding s.policy e then
          if s.queue.length < s.capacity then
            quiet {s with scanned := s.scanned+1, queue := s.queue ++ [⟨s.scanned+1,e⟩]}
          else quiet s
        else quiet {s with scanned := s.scanned+1}
    else quiet s
  else stop s (failure s ctx)

/-- Independent local scan transition guards. State changes are specified
as record equations; no reference to scanOne. -/
inductive ScanLegal (log : Log) (s : State) (ctx : Current) : Result → Prop
  | closed : ¬ Ready s ctx → ScanLegal log s ctx (stop s (failure s ctx))
  | fence : Ready s ctx → log.length ≤ s.scanned → ScanLegal log s ctx (quiet s)
  | corrupt : Ready s ctx → s.scanned < log.length → eventAt log (s.scanned+1) = none →
      ScanLegal log s ctx (stop s .integrity)
  | filtered {e} : Ready s ctx → s.scanned < log.length → eventAt log (s.scanned+1) = some e →
      eligible s.binding s.policy e = false →
      ScanLegal log s ctx (quiet {s with scanned := s.scanned+1})
  | full {e} : Ready s ctx → s.scanned < log.length → eventAt log (s.scanned+1) = some e →
      eligible s.binding s.policy e = true → s.capacity ≤ s.queue.length →
      ScanLegal log s ctx (quiet s)
  | queued {e} : Ready s ctx → s.scanned < log.length → eventAt log (s.scanned+1) = some e →
      eligible s.binding s.policy e = true → s.queue.length < s.capacity →
      ScanLegal log s ctx (quiet {s with scanned := s.scanned+1, queue := s.queue ++ [⟨s.scanned+1,e⟩]})

theorem scan_sound (log s ctx) : ScanLegal log s ctx (scanOne log s ctx) := by
  unfold scanOne
  split
  next hr =>
    split
    next ht =>
      split
      next h => exact .corrupt hr ht h
      next e he =>
        split
        next hel =>
          split
          next hcap => exact .queued hr ht he hel hcap
          next hcap => exact .full hr ht he hel (by omega)
        next hel => exact .filtered hr ht he (Bool.eq_false_iff.mpr hel)
    next ht => exact .fence hr (by omega)
  next hr => exact .closed hr

theorem scan_complete {log s ctx r} (h : ScanLegal log s ctx r) :
    r = scanOne log s ctx := by
  cases h with
  | closed h => simp [scanOne,h]
  | fence ha hb => simp [scanOne,ha,Nat.not_lt.mpr hb]
  | corrupt ha hb hc => simp [scanOne,ha,hb,hc]
  | filtered ha hb hc hd => simp [scanOne,ha,hb,hc,hd]
  | full ha hb hc hd he => simp [scanOne,ha,hb,hc,hd,Nat.not_lt.mpr he]
  | queued ha hb hc hd he => simp [scanOne,ha,hb,hc,hd,he]

/-- Final current-policy check immediately before transport accepts the
oldest queued event. A failed write is not a sent ghost event. -/
def emitOne (s : State) (ctx : Current) (transportAccepted : Bool) : Result :=
  if Ready s ctx then
    match s.queue with
    | [] => quiet s
    | q :: rest =>
      if eligible ctx.binding ctx.policy q.event then
        if transportAccepted then
          ⟨{s with queue := rest, sent := s.sent ++ [q.pos]},some (.event (publicEvent q.event))⟩
        else stop s .disconnected
      else stop s .scopeChanged
  else stop s (failure s ctx)

def checkpoint (s : State) (ctx : Current) (token : TokenId) (transportAccepted : Bool) : Result :=
  if Ready s ctx then
    if s.queue.isEmpty && !s.minted.contains token then
      if transportAccepted then
        ⟨{s with issued := s.scanned, checkpointToken := some token, minted := s.minted ++ [token]},
         some (.checkpoint token)⟩
      else stop s .disconnected
    else quiet s
  else stop s (failure s ctx)

/-- Client persistence, not a server acknowledgment API. It can only persist
the latest issued token after processing preceding frames. Old valid opaque
cursors are accepted by opening a new session independently. -/
def acknowledge (s : State) (token : TokenId) (fullyProcessed : Bool) : Result :=
  if s.online && fullyProcessed && s.checkpointToken == some token then
    quiet {s with acknowledged := s.issued, ackToken := some token}
  else quiet s

def heartbeat (s : State) (ctx : Current) (transportAccepted : Bool) : Result :=
  if Ready s ctx then
    if transportAccepted then ⟨s,some .heartbeat⟩ else stop s .disconnected
  else stop s (failure s ctx)

def prune (log : Log) (s : State) (newFloor : Nat) : Result :=
  if s.floor ≤ newFloor ∧ newFloor ≤ log.length then
    if s.acknowledged < newFloor then stop {s with floor := newFloor} .cursorExpired
    else quiet {s with floor := newFloor}
  else quiet s

def resume (log : Log) (s : State) (ctx : Current) (c : Cursor) (now : Nat) : Result :=
  if s.online then quiet s
  else
    match validateCursor ctx c s.floor log.length now with
    | some reason => stop s reason
    | none =>
      if c.binding = s.binding ∧ ctx.policy = s.policy ∧ c.position = s.acknowledged ∧
        s.ackToken = some c.token then
        quiet {closed s with online := true}
      else stop s .cursorInvalid

def scanPage (log : Log) (s : State) (ctx : Current) : Nat → State
  | 0 => s
  | n+1 => scanPage log (scanOne log s ctx).after ctx n

/-! Safety invariant. All eligible examined events are either still queued or
accepted into transport order (ghost sent). A queued position is strictly
after the last issued checkpoint. Thus the client-persisted cursor cannot
cross an eligible unsent row, even across disconnect and replay. -/
def Covered (log : Log) (s : State) : Prop :=
  ∀ pos e, s.start < pos → pos ≤ s.scanned → eventAt log pos = some e →
    eligible s.binding s.policy e = true →
    pos ∈ s.sent ∨ ∃ q ∈ s.queue, q.pos = pos

def QueueSound (log : Log) (s : State) : Prop :=
  ∀ q ∈ s.queue, s.issued < q.pos ∧ q.pos ≤ s.scanned ∧
    eventAt log q.pos = some q.event ∧ eligible s.binding s.policy q.event = true

structure Valid (log : Log) (s : State) : Prop where
  baseAck : s.start ≤ s.acknowledged
  ackIssued : s.acknowledged ≤ s.issued
  issuedScanned : s.issued ≤ s.scanned
  scannedHead : s.scanned ≤ log.length
  floorHead : s.floor ≤ log.length
  boundedQueue : s.queue.length ≤ s.capacity
  coverage : Covered log s
  queueSound : QueueSound log s

theorem acknowledged_no_skip {log s} (h : Valid log s) {pos e}
    (hs : s.start < pos) (hp : pos ≤ s.acknowledged) (he : eventAt log pos = some e)
    (hel : eligible s.binding s.policy e = true) : pos ∈ s.sent := by
  have hc := h.coverage pos e hs (Nat.le_trans hp (Nat.le_trans h.ackIssued h.issuedScanned)) he hel
  rcases hc with hsent | ⟨q,hq,hpos⟩
  · exact hsent
  · have hq' := (h.queueSound q hq).1
    rw [hpos] at hq'
    have ha := h.ackIssued
    omega

theorem checkpoint_no_skip {log s} (h : Valid log s) {pos e}
    (hs : s.start < pos) (hp : pos ≤ s.issued) (he : eventAt log pos = some e)
    (hel : eligible s.binding s.policy e = true) : pos ∈ s.sent := by
  rcases h.coverage pos e hs (Nat.le_trans hp h.issuedScanned) he hel with hsent | ⟨q,hq,hpos⟩
  · exact hsent
  · have hq' := (h.queueSound q hq).1
    rw [hpos] at hq'
    have ha := h.ackIssued
    omega

theorem init_valid (log : Log) (ctx : Current) (c : Cursor) (floor capacity : Nat)
    (hf : floor ≤ log.length) (hc : c.position ≤ log.length) :
    Valid log (init ctx c floor capacity) := by
  constructor <;> simp [init, Covered, QueueSound, hf, hc]
  intro pos e hlt hle
  omega

theorem closed_valid {log s} (h : Valid log s) : Valid log (closed s) := by
  refine ⟨h.baseAck, by simp [closed], by simp [closed], ?_, h.floorHead, by simp [closed],
    ?_, by simp [QueueSound,closed]⟩
  · exact Nat.le_trans h.ackIssued (Nat.le_trans h.issuedScanned h.scannedHead)
  · intro pos e hs hp he hel
    exact .inl (acknowledged_no_skip h hs hp he hel)

theorem stop_valid {log s} (h : Valid log s) (reason : Reject) :
    Valid log (stop s reason).after := closed_valid h

theorem scan_filtered_valid {log s e} (h : Valid log s) (hs : s.scanned < log.length)
    (he : eventAt log (s.scanned+1) = some e) (hf : eligible s.binding s.policy e = false) :
    Valid log {s with scanned := s.scanned+1} := by
  have hi := h.issuedScanned
  refine ⟨h.baseAck,h.ackIssued,by dsimp; omega,by dsimp; omega,h.floorHead,h.boundedQueue,?_,?_⟩
  · intro pos v hstart hp hv hel
    change pos ≤ s.scanned+1 at hp
    by_cases hold : pos ≤ s.scanned
    · exact h.coverage pos v hstart hold hv hel
    · have hpos : pos = s.scanned+1 := by omega
      rw [hpos,he] at hv
      have eq := Option.some.inj hv
      subst v
      change eligible s.binding s.policy e = true at hel
      simp [hf] at hel
  · intro q hq
    have hh := h.queueSound q hq
    exact ⟨hh.1,by exact Nat.le_trans hh.2.1 (Nat.le_succ _),hh.2.2.1,hh.2.2.2⟩

theorem scan_queued_valid {log s e} (h : Valid log s) (hs : s.scanned < log.length)
    (he : eventAt log (s.scanned+1) = some e) (hel : eligible s.binding s.policy e = true)
    (hc : s.queue.length < s.capacity) :
    Valid log {s with scanned := s.scanned+1, queue := s.queue ++ [⟨s.scanned+1,e⟩]} := by
  have hi := h.issuedScanned
  refine ⟨h.baseAck,h.ackIssued,by dsimp; omega,by dsimp; omega,h.floorHead,?_,?_,?_⟩
  · simp
    omega
  · intro pos v hstart hp hv hvvis
    change pos ≤ s.scanned+1 at hp
    by_cases hold : pos ≤ s.scanned
    · rcases h.coverage pos v hstart hold hv hvvis with hsent | ⟨q,hq,hpos⟩
      · exact .inl hsent
      · exact .inr ⟨q,by simp [hq],hpos⟩
    · have hpos : pos = s.scanned+1 := by omega
      exact .inr ⟨⟨s.scanned+1,e⟩,by simp,hpos.symm⟩
  · intro q hq
    change q ∈ s.queue ++ [⟨s.scanned+1,e⟩] at hq
    rcases List.mem_append.mp hq with hq | hq
    · have hh := h.queueSound q hq
      exact ⟨hh.1,by exact Nat.le_trans hh.2.1 (Nat.le_succ _),hh.2.2.1,hh.2.2.2⟩
    · simp at hq
      subst q
      exact ⟨by dsimp; omega,by simp,he,hel⟩

theorem scan_valid {log s ctx} (h : Valid log s) : Valid log (scanOne log s ctx).after := by
  unfold scanOne
  split
  next _ =>
    split
    next ht =>
      split
      next _ => exact stop_valid h _
      next e he =>
        split
        next hel =>
          split
          next hc => exact scan_queued_valid h ht he hel hc
          next => exact h
        next hel => exact scan_filtered_valid h ht he (Bool.eq_false_iff.mpr hel)
    next => exact h
  next => exact stop_valid h _

theorem scan_page_valid {log s ctx} (h : Valid log s) (fuel : Nat) :
    Valid log (scanPage log s ctx fuel) := by
  induction fuel generalizing s with
  | zero => exact h
  | succ n ih => exact ih (scan_valid h)

theorem scan_legal_no_wire {log s ctx r} (h : ScanLegal log s ctx r) :
    r.frame = none ∨ ∃ reason, r.frame = some (.terminated reason) := by
  cases h with
  | closed => exact .inr ⟨_,rfl⟩
  | corrupt => exact .inr ⟨_,rfl⟩
  | fence => exact .inl rfl
  | filtered => exact .inl rfl
  | full => exact .inl rfl
  | queued => exact .inl rfl

theorem scan_no_wire {log s ctx} (p : (scanOne log s ctx).frame.isSome = true) :
    ∃ reason, (scanOne log s ctx).frame = some (.terminated reason) := by
  rcases scan_legal_no_wire (scan_sound log s ctx) with h | h
  · rw [h] at p
    contradiction
  · exact h

theorem emit_queued_valid {log s q rest} (h : Valid log s) (hq : s.queue = q::rest) :
    Valid log {s with queue:=rest, sent:=s.sent ++ [q.pos]} := by
  refine ⟨h.baseAck,h.ackIssued,h.issuedScanned,h.scannedHead,h.floorHead,?_,?_,?_⟩
  · have hb := h.boundedQueue
    rw [hq] at hb
    simp at hb
    dsimp
    omega
  · intro pos v hs hp he hel
    rcases h.coverage pos v hs hp he hel with hsent | ⟨a,ha,haPos⟩
    · exact .inl (by simp [hsent])
    · rw [hq] at ha
      rcases List.mem_cons.mp ha with ha | ha
      · subst a
        exact .inl (by simp [← haPos])
      · exact .inr ⟨a,ha,haPos⟩
  · intro a ha
    apply h.queueSound a
    rw [hq]
    exact List.mem_cons_of_mem q ha

theorem emit_valid {log s ctx accepted} (h : Valid log s) :
    Valid log (emitOne s ctx accepted).after := by
  unfold emitOne
  split
  next _ =>
    split
    next => exact h
    next q rest hq =>
      split
      next _ =>
        split
        next _ => exact emit_queued_valid h hq
        next _ => exact stop_valid h _
      next _ => exact stop_valid h _
  next _ => exact stop_valid h _

theorem emit_current_authorized {s ctx accepted e}
    (h : (emitOne s ctx accepted).frame = some (.event e)) :
    Ready s ctx ∧ accepted = true ∧ ∃ q rest, s.queue = q::rest ∧
      eligible ctx.binding ctx.policy q.event = true ∧ publicEvent q.event = e := by
  unfold emitOne at h
  split at h
  next hr =>
    split at h
    next => simp [quiet] at h
    next q rest hq =>
      split at h
      next hel =>
        split at h
        next ha =>
          simp only [Option.some.injEq, Frame.event.injEq] at h
          exact ⟨hr,ha,q,rest,hq,hel,h⟩
        next => simp [stop] at h
      next => simp [stop] at h
  next => simp [stop] at h

theorem checkpoint_valid {log s ctx token accepted} (h : Valid log s) :
    Valid log (checkpoint s ctx token accepted).after := by
  unfold checkpoint
  split
  next hr =>
    split
    next he =>
      split
      next _ =>
        have hempty : s.queue = [] := by
          have h' := he
          rw [Bool.and_eq_true] at h'
          simpa using h'.1
        refine ⟨h.baseAck, Nat.le_trans h.ackIssued h.issuedScanned,Nat.le_refl _,h.scannedHead,h.floorHead,h.boundedQueue,h.coverage,?_⟩
        simp [QueueSound,hempty]
      next => exact stop_valid h _
    next => exact h
  next => exact stop_valid h _

theorem checkpoint_requires_drained {s ctx token accepted}
    (h : (checkpoint s ctx token accepted).frame = some (.checkpoint token)) :
    Ready s ctx ∧ s.queue = [] ∧ accepted = true ∧
      (checkpoint s ctx token accepted).after.issued = s.scanned := by
  unfold checkpoint at h ⊢
  split at h
  next hr =>
    split at h
    next he =>
      split at h
      next ha =>
        have hempty : s.queue = [] := by
          have h' := he
          rw [Bool.and_eq_true] at h'
          simpa using h'.1
        refine ⟨hr,hempty,ha,?_⟩
        rw [if_pos hr,if_pos he,if_pos ha]
      next => simp [stop] at h
    next => simp [quiet] at h
  next => simp [stop] at h

theorem ack_valid {log s token processed} (h : Valid log s) :
    Valid log (acknowledge s token processed).after := by
  unfold acknowledge
  split
  next _ =>
    exact ⟨Nat.le_trans h.baseAck h.ackIssued,Nat.le_refl _,h.issuedScanned,h.scannedHead,h.floorHead,h.boundedQueue,h.coverage,h.queueSound⟩
  next _ => exact h

theorem ack_monotone {log s token processed} (h : Valid log s) :
    s.acknowledged ≤ (acknowledge s token processed).after.acknowledged := by
  unfold acknowledge
  split
  next => exact h.ackIssued
  next => exact Nat.le_refl _

theorem no_ack_unsent_token {s token processed} (ht : s.checkpointToken ≠ some token) :
    acknowledge s token processed = quiet s := by
  unfold acknowledge
  split
  next h =>
    simp only [Bool.and_eq_true, beq_iff_eq] at h
    exact False.elim (ht h.2)
  next => rfl

theorem heartbeat_valid {log s ctx accepted} (h : Valid log s) :
    Valid log (heartbeat s ctx accepted).after := by
  unfold heartbeat
  split <;> try exact stop_valid h _
  split <;> first | exact h | exact stop_valid h _

theorem heartbeat_no_advance {s ctx accepted} (h : (heartbeat s ctx accepted).frame = some .heartbeat) :
    (heartbeat s ctx accepted).after = s := by
  unfold heartbeat at h ⊢
  split at h
  next hr =>
    split at h
    next ha => simp [hr,ha]
    next => simp [stop] at h
  next => simp [stop] at h

theorem prune_valid {log s floor} (h : Valid log s) : Valid log (prune log s floor).after := by
  unfold prune
  split
  next hf =>
    have hv : Valid log {s with floor := floor} :=
      ⟨h.baseAck,h.ackIssued,h.issuedScanned,h.scannedHead,hf.2,h.boundedQueue,h.coverage,h.queueSound⟩
    split
    next => exact stop_valid hv _
    next => exact hv
  next => exact h

theorem prune_overtake_explicit {log s floor}
    (hm : s.floor ≤ floor) (hh : floor ≤ log.length) (ho : s.acknowledged < floor) :
    (prune log s floor).frame = some (.terminated .cursorExpired) ∧
    !(prune log s floor).after.online = true ∧
    (prune log s floor).after.acknowledged = s.acknowledged := by
  simp [prune,hm,hh,ho,stop,closed]

theorem resume_valid {log s ctx c now} (h : Valid log s) :
    Valid log (resume log s ctx c now).after := by
  unfold resume
  split
  next => exact h
  next =>
    split
    next reason => exact stop_valid h _
    next =>
      split
      next =>
        have hc := closed_valid h
        exact ⟨hc.baseAck,hc.ackIssued,hc.issuedScanned,hc.scannedHead,hc.floorHead,hc.boundedQueue,hc.coverage,hc.queueSound⟩
      next => exact stop_valid h _

inductive Command
  | scan (current : Current)
  | emit (current : Current) (accepted : Bool)
  | checkpoint (current : Current) (token : TokenId) (accepted : Bool)
  | acknowledge (token : TokenId) (processed : Bool)
  | heartbeat (current : Current) (accepted : Bool)
  | prune (floor : Nat)
  | disconnect
  | resume (current : Current) (cursor : Cursor) (now : Nat)
  deriving Repr, DecidableEq, BEq

def step (log : Log) (s : State) : Command → Result
  | .scan ctx => scanOne log s ctx
  | .emit ctx accepted => emitOne s ctx accepted
  | .checkpoint ctx token accepted => checkpoint s ctx token accepted
  | .acknowledge token processed => acknowledge s token processed
  | .heartbeat ctx accepted => heartbeat s ctx accepted
  | .prune floor => prune log s floor
  | .disconnect => stop s .disconnected
  | .resume ctx c now => resume log s ctx c now

theorem step_valid (log : Log) (s : State) (op : Command) (h : Valid log s) :
    Valid log (step log s op).after := by
  cases op with
  | scan => exact scan_valid h
  | emit => exact emit_valid h
  | checkpoint => exact checkpoint_valid h
  | acknowledge => exact ack_valid h
  | heartbeat => exact heartbeat_valid h
  | prune => exact prune_valid h
  | disconnect => exact stop_valid h _
  | resume => exact resume_valid h

def run (log : Log) (s : State) : List Command → State
  | [] => s
  | op :: rest => run log (step log s op).after rest

theorem run_valid (log : Log) (s : State) (ops : List Command) (h : Valid log s) :
    Valid log (run log s ops) := by
  induction ops generalizing s with
  | nil => exact h
  | cons op rest ih => exact ih _ (step_valid log s op h)

theorem trace_acknowledged_no_skip {log s ops pos e} (h : Valid log s)
    (hs : (run log s ops).start < pos) (hp : pos ≤ (run log s ops).acknowledged)
    (he : eventAt log pos = some e)
    (hel : eligible (run log s ops).binding (run log s ops).policy e = true) :
    pos ∈ (run log s ops).sent :=
  acknowledged_no_skip (run_valid log s ops h) hs hp he hel


/-- Independent emission guard relation. Only accepted writes after final
authorization can produce a payload frame; failure branches discard queue. -/
inductive EmitLegal (s : State) (ctx : Current) (accepted : Bool) : Result → Prop
  | closed : ¬ Ready s ctx → EmitLegal s ctx accepted (stop s (failure s ctx))
  | idle : Ready s ctx → s.queue = [] → EmitLegal s ctx accepted (quiet s)
  | policyLost {q rest} : Ready s ctx → s.queue = q::rest →
      eligible ctx.binding ctx.policy q.event = false → EmitLegal s ctx accepted (stop s .scopeChanged)
  | writeFailed {q rest} : Ready s ctx → s.queue = q::rest →
      eligible ctx.binding ctx.policy q.event = true → accepted = false →
      EmitLegal s ctx accepted (stop s .disconnected)
  | emitted {q rest} : Ready s ctx → s.queue = q::rest →
      eligible ctx.binding ctx.policy q.event = true → accepted = true →
      EmitLegal s ctx accepted
        ⟨{s with queue := rest, sent := s.sent ++ [q.pos]},some (.event (publicEvent q.event))⟩

theorem emit_sound (s ctx accepted) : EmitLegal s ctx accepted (emitOne s ctx accepted) := by
  unfold emitOne
  split
  next hr =>
    split
    next hq => exact .idle hr hq
    next q rest hq =>
      split
      next hel =>
        split
        next ha => exact .emitted hr hq hel ha
        next ha => exact .writeFailed hr hq hel (Bool.eq_false_iff.mpr ha)
      next hel => exact .policyLost hr hq (Bool.eq_false_iff.mpr hel)
  next hr => exact .closed hr

theorem emit_complete {s ctx accepted r} (h : EmitLegal s ctx accepted r) :
    r = emitOne s ctx accepted := by
  cases h <;> simp [emitOne, *]

theorem revoked_drops_buffer {s ctx accepted} (hr : ¬ Ready s ctx) :
    (emitOne s ctx accepted).after.queue = [] ∧
    !(emitOne s ctx accepted).after.online = true ∧
    (emitOne s ctx accepted).after.acknowledged = s.acknowledged ∧
    (emitOne s ctx accepted).frame = some (.terminated (failure s ctx)) := by
  simp [emitOne,hr,stop,closed]

def QueueOrdered (s : State) : Prop :=
  s.queue.Pairwise (fun a b => a.pos < b.pos)

theorem ordered_append {log s e} (h : Valid log s) (ho : QueueOrdered s) :
    QueueOrdered {s with queue := s.queue ++ [⟨s.scanned+1,e⟩]} := by
  unfold QueueOrdered at *
  simp only [List.pairwise_append]
  refine ⟨ho,by simp,?_⟩
  intro a ha b hb
  simp at hb
  subst b
  exact Nat.lt_succ_of_le (h.queueSound a ha).2.1

theorem scan_ordered {log s ctx} (h : Valid log s) (ho : QueueOrdered s) :
    QueueOrdered (scanOne log s ctx).after := by
  unfold scanOne
  split
  next _ =>
    split
    next _ =>
      split
      next _ => simp [stop,closed,QueueOrdered]
      next e he =>
        split
        next _ =>
          split
          next _ => exact ordered_append h ho
          next _ => exact ho
        next _ => exact ho
    next _ => exact ho
  next _ => simp [stop,closed,QueueOrdered]

theorem emit_ordered {s ctx accepted} (ho : QueueOrdered s) :
    QueueOrdered (emitOne s ctx accepted).after := by
  unfold emitOne
  split
  next _ =>
    split
    next _ => exact ho
    next q rest hq =>
      split
      next _ =>
        split
        next _ =>
          unfold QueueOrdered at ho ⊢
          rw [hq] at ho
          exact (List.pairwise_cons.mp ho).2
        next _ => simp [stop,closed,QueueOrdered]
      next _ => simp [stop,closed,QueueOrdered]
  next _ => simp [stop,closed,QueueOrdered]

theorem step_ordered {log s op} (h : Valid log s) (ho : QueueOrdered s) :
    QueueOrdered (step log s op).after := by
  cases op with
  | scan ctx => exact scan_ordered h ho
  | emit ctx accepted => exact emit_ordered ho
  | checkpoint ctx token accepted =>
      simp only [step,checkpoint]
      split
      next _ =>
        split
        next _ =>
          split
          next => exact ho
          next => simp [stop,closed,QueueOrdered]
        next => exact ho
      next => simp [stop,closed,QueueOrdered]
  | acknowledge token processed =>
      simp only [step,acknowledge]
      split <;> exact ho
  | heartbeat ctx accepted =>
      simp only [step,heartbeat]
      split
      next =>
        split
        next => exact ho
        next => simp [stop,closed,QueueOrdered]
      next => simp [stop,closed,QueueOrdered]
  | prune floor =>
      simp only [step,prune]
      split
      next =>
        split
        next => simp [stop,closed,QueueOrdered]
        next => exact ho
      next => exact ho
  | disconnect => simp [step,stop,closed,QueueOrdered]
  | resume ctx c now =>
      simp only [step,resume]
      split
      next => exact ho
      next =>
        split
        next => simp [stop,closed,QueueOrdered]
        next =>
          split
          next => simp [quiet,closed,QueueOrdered]
          next => simp [stop,closed,QueueOrdered]

theorem trace_ordered {log s ops} (h : Valid log s) (ho : QueueOrdered s) :
    QueueOrdered (run log s ops) := by
  induction ops generalizing s with
  | nil => exact ho
  | cons op rest ih => exact ih (step_valid log s op h) (step_ordered h ho)

/-- A delivered frame comes from the first queue member. On ordered states
its position is below every remaining buffered event, strictly within a
connection; reconnect can deliberately replay a former position. -/
theorem first_before_rest {s q rest} (ho : QueueOrdered s) (hq : s.queue = q::rest) :
    ∀ x ∈ rest, q.pos < x.pos := by
  unfold QueueOrdered at ho
  rw [hq] at ho
  exact (List.pairwise_cons.mp ho).1



theorem cursor_floor_equal_valid (ctx : Current) (c : Cursor) (floor head now : Nat)
    (auth : ctx.authenticated = true) (work : ctx.policy.workspaceRead = true)
    (crypto : c.authentic = true) (same : c.binding = ctx.binding)
    (pos : c.position = floor) (headOk : floor ≤ head) (alive : now < c.expiresAt) :
    validateCursor ctx c floor head now = none := by
  simp [validateCursor,auth,work,crypto,same,pos,Nat.not_lt.mpr headOk,Nat.not_le.mpr alive]

theorem cursor_floor_overtaken (ctx : Current) (c : Cursor) (floor head now : Nat)
    (auth : ctx.authenticated = true) (work : ctx.policy.workspaceRead = true)
    (crypto : c.authentic = true) (same : c.binding = ctx.binding)
    (older : c.position < floor) (headOk : c.position ≤ head) :
    validateCursor ctx c floor head now = some .cursorExpired := by
  simp [validateCursor,auth,work,crypto,same,Nat.not_lt.mpr headOk,older]

theorem unauthorized_cursor_denied (ctx c floor head now) (auth : ctx.authenticated = false) :
    validateCursor ctx c floor head now = some .permissionDenied := by
  simp [validateCursor,auth]

theorem cursor_validation_sound {ctx c floor head now}
    (h : validateCursor ctx c floor head now = none) :
    ctx.authenticated = true ∧ ctx.policy.workspaceRead = true ∧ c.authentic = true ∧
    c.binding = ctx.binding ∧ floor ≤ c.position ∧ c.position ≤ head ∧ now < c.expiresAt := by
  unfold validateCursor at h
  split at h
  next => contradiction
  next ha =>
    split at h
    next => contradiction
    next hb =>
      split at h
      next => contradiction
      next hc =>
        split at h
        next => contradiction
        next hd =>
          have ha' := not_or.mp ha
          have hb' := not_or.mp hb
          have hb'' := not_or.mp hb'.2
          have hd' := not_or.mp hd
          have auth : ctx.authenticated = true := by cases hval : ctx.authenticated <;> simp_all
          have work : ctx.policy.workspaceRead = true := by cases hval : ctx.policy.workspaceRead <;> simp_all
          have crypto : c.authentic = true := by cases hval : c.authentic <;> simp_all
          have hbind : c.binding.core = ctx.binding.core := Decidable.not_not.mp hb''.1
          have hep : c.binding.epoch = ctx.binding.epoch := Decidable.not_not.mp hc
          have hsame : c.binding = ctx.binding := by
            cases h1 : c.binding
            cases h2 : ctx.binding
            simp [h1,h2] at hbind hep ⊢
            exact ⟨hbind,hep⟩
          exact ⟨auth,work,crypto,hsame,Nat.le_of_not_gt hd'.1,Nat.le_of_not_gt hb''.2,Nat.lt_of_not_ge hd'.2⟩

theorem opened_valid {log ctx c floor now capacity s}
    (h : openSession log ctx c floor now capacity = .ok s) :
    Valid log s ∧ QueueOrdered s := by
  unfold openSession at h
  split at h
  next => contradiction
  next hv =>
    split at h
    next hf =>
      simp only [Except.ok.injEq] at h
      subst s
      exact ⟨init_valid log ctx c floor capacity hf (cursor_validation_sound hv).2.2.2.2.2.1,by simp [init,QueueOrdered]⟩
    next => contradiction

theorem full_queue_blocks_visible {log s ctx e}
    (hr : Ready s ctx) (hn : s.scanned < log.length)
    (he : eventAt log (s.scanned+1) = some e) (hv : eligible s.binding s.policy e = true)
    (hc : s.capacity ≤ s.queue.length) :
    scanOne log s ctx = quiet s := by
  simp [scanOne,hr,hn,he,hv,Nat.not_lt.mpr hc]

theorem queued_blocks_checkpoint {s ctx token accepted q rest}
    (hr : Ready s ctx) (hq : s.queue = q::rest) :
    checkpoint s ctx token accepted = quiet s := by
  simp [checkpoint,hr,hq]

theorem disconnect_retains_ack (s : State) :
    (closed s).scanned = s.acknowledged ∧ (closed s).issued = s.acknowledged ∧
    (closed s).acknowledged = s.acknowledged ∧ (closed s).queue = [] ∧
    (closed s).ackToken = s.ackToken := by
  simp [closed]

end Plasma.Delivery
