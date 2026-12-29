import Spec.Delivery

/-! F7: conditional progress of one fixed, already committed F6 log prefix.
The service must actually execute a successful productive operation whenever
work remains (weak fairness over the selected productive class). Stable
policy, positive queue capacity, fixed retention, successful writes/client
persistence and fresh cursor tokens are explicit, not inferred from safety.
No claim about scheduler fairness or persistence in a production server. -/
namespace Plasma.Progress
open Plasma.Delivery

/-- Finite potential: scan costs two units because eligible scan also queues;
checkpoint and client persistence decrease remaining prefix lag. -/
def potential (log : Log) (s : State) : Nat :=
  2 * (log.length - s.scanned) + s.queue.length +
  (log.length - s.issued) + (log.length - s.acknowledged)

/-- Productive operations use F6, not an unconstrained rank-change axiom. A
successful transport acceptance and persistence are environment inputs. -/
inductive Productive (log : Log) (ctx : Current) (s : State) : Command → Prop
  | scan (ready : Ready s ctx) (empty : s.queue = []) (positive : 0 < s.capacity)
      (pending : s.scanned < log.length) : Productive log ctx s (.scan ctx)
  | emit (ready : Ready s ctx) {q rest} (queued : s.queue = q :: rest)
      (visible : eligible ctx.binding ctx.policy q.event = true) :
      Productive log ctx s (.emit ctx true)
  | checkpoint (ready : Ready s ctx) (empty : s.queue = [])
      (scanned : s.scanned = log.length) (pending : s.issued < log.length)
      {token} (fresh : s.minted.contains token = false) :
      Productive log ctx s (.checkpoint ctx token true)
  | persist (ready : Ready s ctx) (issued : s.issued = log.length)
      (pending : s.acknowledged < log.length) {token} (known : s.checkpointToken = some token) :
      Productive log ctx s (.acknowledge token true)

theorem event_exists (log : Log) (p : Nat) (h : p < log.length) :
    ∃ e, eventAt log (p+1) = some e := by
  have h' : (log[p]?).isSome = true := by simpa using h
  cases hh : log[p]? with
  | none => simp [hh] at h'
  | some e => exact ⟨e,by simp [eventAt,hh]⟩

theorem productive_decreases {log ctx s op} (_v : Valid log s)
    (h : Productive log ctx s op) : potential log (step log s op).after < potential log s := by
  cases h with
  | scan ready empty positive pending =>
    obtain ⟨e,he⟩ := event_exists log s.scanned pending
    have subEq : log.length - (s.scanned+1) + 1 = log.length - s.scanned := by
      rw [← Nat.sub_sub]
      exact Nat.sub_add_cancel (Nat.sub_pos_iff_lt.mpr pending)
    cases hel : eligible s.binding s.policy e with
    | true =>
      simp [step,scanOne,ready,pending,he,hel,empty,positive,quiet,potential]
      rw [← subEq]
      rw [Nat.mul_add]
      exact Nat.add_lt_add_left (by decide : 1 < 2 * 1) _
    | false =>
      simp only [step,scanOne,if_pos ready,if_pos pending,he,hel,Bool.false_eq_true,if_false,quiet,potential,empty,List.length_nil,Nat.add_zero,Nat.add_lt_add_iff_right]
      rw [← subEq,Nat.mul_add]
      exact Nat.lt_add_of_pos_right (by decide)
  | emit ready queued visible =>
    simp [step,emitOne,ready,queued,visible,potential]
  | checkpoint ready empty scanned pending fresh =>
    simp at fresh
    simp [step,checkpoint,ready,empty,fresh,potential,scanned]
    have pos : 0 < log.length - s.issued := Nat.sub_pos_iff_lt.mpr pending
    exact pos
  | persist ready issued pending known =>
    simp [step,acknowledge,ready.1,known,quiet,potential,issued]
    have pos : 0 < log.length - s.acknowledged := Nat.sub_pos_iff_lt.mpr pending
    exact pos

theorem productive_valid {log ctx s op} (v : Valid log s)
    (_h : Productive log ctx s op) : Valid log (step log s op).after := step_valid _ _ _ v

theorem productive_preserves_context {log ctx s op} (h : Productive log ctx s op) :
    (step log s op).after.binding = s.binding ∧
    (step log s op).after.policy = s.policy ∧
    (step log s op).after.start = s.start ∧
    (step log s op).after.floor = s.floor := by
  cases h with
  | scan ready empty positive pending =>
    obtain ⟨e,he⟩ := event_exists log s.scanned pending
    cases hel : eligible s.binding s.policy e <;> simp [step,scanOne,ready,pending,he,hel,empty,positive,quiet]
  | emit ready queued visible => simp [step,emitOne,ready,queued,visible]
  | checkpoint ready empty scanned pending fresh =>
    simp at fresh
    simp [step,checkpoint,ready,empty,fresh]
  | persist ready issued pending known => simp [step,acknowledge,ready.1,known,quiet]

/-- Infinite successful-prefix suffix. Stutter means no changed state, not a
hidden successful write or an ignored disconnect. Retention and current auth
are held stable here; failed writes/reconnects require a new suffix. -/
def LegalSchedule (log : Log) (ctx : Current) (states : Nat → State) : Prop :=
  ∀ n, states (n+1) = states n ∨ ∃ op, Productive log ctx (states n) op ∧
    states (n+1) = (step log (states n) op).after

/-- Weak progress fairness: while prefix isn't durably processed, the system
must eventually perform one eligible successful operation. This is stronger
than mere recurring polls: blocked transports and unpersisted cursor tokens
cannot discharge it. No finite deadline is assumed. -/
def Fair (log : Log) (ctx : Current) (states : Nat → State) : Prop :=
  ∀ n, (states n).acknowledged < log.length →
    ∃ m ≥ n, ∃ op, Productive log ctx (states m) op ∧
      states (m+1) = (step log (states m) op).after

theorem schedule_valid {log ctx states} (h : LegalSchedule log ctx states)
    (v : Valid log (states 0)) : ∀ n, Valid log (states n) := by
  intro n
  induction n with
  | zero => exact v
  | succ n ih =>
    rcases h n with e | ⟨op,p,e⟩
    · rw [e]; exact ih
    · rw [e]; exact productive_valid ih p

theorem potential_nonincreasing {log ctx states} (h : LegalSchedule log ctx states)
    (v : Valid log (states 0)) {i j : Nat} (le : i ≤ j) :
    potential log (states j) ≤ potential log (states i) := by
  induction j with
  | zero =>
    have ei : i = 0 := by omega
    rw [ei]
    exact Nat.le_refl _
  | succ j ih =>
    by_cases same : i = j+1
    · rw [same]; exact Nat.le_refl _
    · apply Nat.le_trans _ (ih (by omega))
      rcases h j with e | ⟨op,p,e⟩
      · rw [e]; exact Nat.le_refl _
      · rw [e]; exact Nat.le_of_lt (productive_decreases (schedule_valid h v j) p)

/-- No unconditional liveness theorem: this result necessarily uses Fair.
Strong induction on the natural potential proves eventual persisted prefix. -/
theorem eventually_persisted {log ctx states} (h : LegalSchedule log ctx states)
    (v : Valid log (states 0)) (fair : Fair log ctx states) (n : Nat) :
    ∃ m ≥ n, (states m).acknowledged = log.length := by
  generalize hp : potential log (states n) = rank
  induction rank using Nat.strongRecOn generalizing n with
  | ind rank ih =>
    have valid := schedule_valid h v n
    have bound : (states n).acknowledged ≤ log.length :=
      Nat.le_trans valid.ackIssued (Nat.le_trans valid.issuedScanned valid.scannedHead)
    by_cases done : (states n).acknowledged = log.length
    · exact ⟨n,Nat.le_refl _,done⟩
    · obtain ⟨m,hm,op,p,eq⟩ := fair n (by omega)
      have hn := potential_nonincreasing h v hm
      have hd := productive_decreases (schedule_valid h v m) p
      rw [← eq] at hd
      have lt : potential log (states (m+1)) < rank := by omega
      obtain ⟨last,hlast,hack⟩ := ih _ lt (m+1) rfl
      exact ⟨last,by omega,hack⟩

/-- This covers availability, not fairness: when the F6 state is valid and
stable, the right action is enabled if capacity and token resources exist.
An available fresh symbolic token and a remembered checkpoint token are
explicit service/client assumptions, not guaranteed by Valid alone. -/
theorem productive_enabled {log ctx s} (v : Valid log s) (ready : Ready s ctx)
    (capacity : 0 < s.capacity)
    (supply : ∃ t, s.minted.contains t = false)
    (remembered : ∃ t, s.checkpointToken = some t)
    (pending : s.acknowledged < log.length) : ∃ op, Productive log ctx s op := by
  cases hq : s.queue with
  | cons q rest =>
    have he := (v.queueSound q (by simp [hq])).2.2.2
    exact ⟨.emit _ true,.emit ready hq (by rw [ready.2.2.1,ready.2.2.2.1]; exact he)⟩
  | nil =>
    by_cases hs : s.scanned < log.length
    · exact ⟨.scan ctx,.scan ready hq capacity hs⟩
    · have eqScan : s.scanned = log.length := by have := v.scannedHead; omega
      by_cases hi : s.issued < log.length
      · obtain ⟨t,ht⟩ := supply
        exact ⟨.checkpoint ctx t true,.checkpoint ready hq eqScan hi ht⟩
      · have eqIssue : s.issued = log.length := by have := v.issuedScanned; omega
        obtain ⟨t,ht⟩ := remembered
        exact ⟨.acknowledge t true,.persist ready eqIssue pending ht⟩

theorem schedule_context {log ctx states} (h : LegalSchedule log ctx states) :
    ∀ n, (states n).binding = (states 0).binding ∧
      (states n).policy = (states 0).policy ∧
      (states n).start = (states 0).start ∧
      (states n).floor = (states 0).floor := by
  intro n
  induction n with
  | zero => simp
  | succ n ih =>
    rcases h n with e | ⟨op,p,e⟩
    · rw [e]; exact ih
    · rw [e]
      rcases productive_preserves_context p with ⟨b,pol,st,fl⟩
      rw [b,pol,st,fl]
      exact ih

/-- Actual conditional delivery theorem: client successfully persisted a
checkpoint covering the retained eligible target, so F6 proves it was sent.
Not exactly-once app processing; duplicate transports remain possible. -/
theorem eventually_delivered {log ctx states} (h : LegalSchedule log ctx states)
    (v : Valid log (states 0)) (fair : Fair log ctx states) {pos e}
    (start : (states 0).start < pos) (ceiling : pos ≤ log.length)
    (row : eventAt log pos = some e)
    (visible : eligible (states 0).binding (states 0).policy e = true) :
    ∃ n, pos ∈ (states n).sent ∧ pos ≤ (states n).acknowledged := by
  obtain ⟨n,_,done⟩ := eventually_persisted h v fair 0
  have c := schedule_context h n
  have hstart : (states n).start < pos := by rwa [c.2.2.1]
  have hvis : eligible (states n).binding (states n).policy e = true := by rwa [c.1,c.2.1]
  have ack : pos ≤ (states n).acknowledged := by rwa [done]
  exact ⟨n,acknowledged_no_skip (schedule_valid h v n) hstart ack row hvis,ack⟩

/-- In a bounded-fair suffix with a productive operation every B ticks, the
prefix is persisted within potential windows. The weak theorem above
needs no numeric B. We use discrete ticks, never infer wall-clock time. -/
def BoundedFair (log : Log) (ctx : Current) (states : Nat → State) (window : Nat) : Prop :=
  ∀ n, (states n).acknowledged < log.length →
    ∃ m, n ≤ m ∧ m < n+window ∧ ∃ op, Productive log ctx (states m) op ∧
      states (m+1) = (step log (states m) op).after

theorem bounded_implies_fair {log ctx states window} (h : BoundedFair log ctx states window) :
    Fair log ctx states := by
  intro n hn
  obtain ⟨m,hm,_,op,p,e⟩ := h n hn
  exact ⟨m,hm,op,p,e⟩

theorem bounded_eventually_persisted {log ctx states window}
    (h : LegalSchedule log ctx states) (v : Valid log (states 0))
    (fair : BoundedFair log ctx states window) (n : Nat) :
    ∃ m, n ≤ m ∧ m ≤ n + potential log (states n) * window ∧
      (states m).acknowledged = log.length := by
  generalize hp : potential log (states n) = rank
  induction rank using Nat.strongRecOn generalizing n with
  | ind rank ih =>
    have valid := schedule_valid h v n
    have bound : (states n).acknowledged ≤ log.length :=
      Nat.le_trans valid.ackIssued (Nat.le_trans valid.issuedScanned valid.scannedHead)
    by_cases done : (states n).acknowledged = log.length
    · exact ⟨n,Nat.le_refl _,Nat.le_add_right _ _,done⟩
    · obtain ⟨m,hm,hwin,op,p,eq⟩ := fair n (by omega)
      have hn := potential_nonincreasing h v hm
      have hd := productive_decreases (schedule_valid h v m) p
      rw [← eq] at hd
      have lt : potential log (states (m+1)) < rank := by omega
      obtain ⟨last,hlo,hhi,hack⟩ := ih _ lt (m+1) rfl
      have mul := Nat.mul_le_mul_right window (show potential log (states (m+1)) + 1 ≤ rank by omega)
      rw [Nat.add_mul, Nat.one_mul] at mul
      exact ⟨last,by omega,by omega,hack⟩

end Plasma.Progress
