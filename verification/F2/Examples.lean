import Spec.Dependencies

namespace Plasma.Dependencies.Examples

def base : State 3 := ⟨7, fun _ => .ready, fun _ _ => false, fun _ => true, fun _ => true⟩

theorem base_valid : Valid base := by
  constructor
  · exact (acyclicB_correct base.deps).mp (by decide)
  · intro x _
    simp [base, allDone, every, vertices, completed]

def first := step base (.setNeeds 0 [1])
def second := step first.after (.setNeeds 1 [0])
def reverseFirst := step base (.setNeeds 1 [0])
def reverseSecond := step reverseFirst.after (.setNeeds 0 [1])

theorem first_accepted : first.accepted = true ∧ first.after.status 0 = .waiting := by decide
theorem opposing_second_denied : second.accepted = false ∧ second.events 0 = [] := by decide
theorem reverse_first_accepted : reverseFirst.accepted = true := by decide
theorem reverse_second_denied : reverseSecond.accepted = false := by decide

def chain := step first.after (.setNeeds 1 [2])
theorem transitive_cycle_denied : (step chain.after (.setNeeds 2 [0])).accepted = false := by decide
theorem self_cycle_denied : (step base (.setNeeds 0 [0])).accepted = false := by decide
theorem duplicate_denied : (step base (.setNeeds 0 [1,1])).accepted = false := by decide

def completing : State 3 := ⟨7, fun x => if x = 1 then .claimed else if x = 2 then .blocked else .waiting,
  fun x y => decide ((x = 0 ∨ x = 2) ∧ y = 1), fun _ => true, fun _ => true⟩

theorem completing_valid : Valid completing := by
  constructor
  · exact (acyclicB_correct completing.deps).mp (by decide)
  · intro x hx
    revert hx
    refine Fin.cases ?_ (fun y => Fin.cases ?_ (fun z => Fin.cases ?_ (fun i => Fin.elim0 i) z) y) x <;> decide

def finish := step completing (.complete 1 true)
theorem completion_wakes_once :
    finish.accepted = true ∧ finish.after.status 0 = .ready ∧
    finish.events 0 = [.taskReady] ∧ finish.after.status 2 = .blocked ∧ finish.events 2 = [] := by decide

def repeated := step finish.after (.setNeeds 0 [1])
theorem no_duplicate_event :
    repeated.accepted = true ∧ repeated.events 0 = [] ∧ repeated.after.status 0 = .ready := by decide

theorem repeated_completion_denied : (step finish.after (.complete 1 true)).accepted = false := by decide
theorem terminal_edit_rejected : (step finish.after (.setNeeds 1 [])).accepted = false := by decide
theorem unauthorized_completion_denied : (step completing (.complete 1 false)).accepted = false := by decide

def canceled := step completing (.cancel 1)
theorem canceled_does_not_unlock :
    canceled.accepted = true ∧ canceled.after.status 1 = .canceled ∧
    canceled.after.status 0 = .waiting ∧ canceled.events 0 = [] := by decide
theorem canceled_reference_denied : (step canceled.after (.setNeeds 0 [1])).accepted = false := by decide

def hidden : State 3 := {base with readable := fun x => decide (x ≠ 1)}
theorem hidden_reference_denied : (step hidden (.setNeeds 0 [1])).accepted = false := by decide

/-- All 512 labeled directed graphs on three vertices including loops.
Independent bounded oracle: a cycle exists iff a closed walk of length
one, two or three exists on this finite fixture (this enumeration is a
cross-check; the general theorem is independent of this finite bound). -/
def graph3 (bits : Nat) : Graph 3 := fun a b => (bits / (2 ^ (a.val * 3 + b.val))) % 2 == 1

def shortCycle (g : Graph 3) : Bool :=
  (vertices 3).any fun a =>
    g a a || (vertices 3).any fun b =>
      (g a b && g b a) || (vertices 3).any fun c => g a b && g b c && g c a

def mismatch (bits : Nat) : Bool := acyclicB (graph3 bits) == shortCycle (graph3 bits)

#eval ((List.range 512).filter mismatch).length
set_option maxRecDepth 100000 in
set_option maxHeartbeats 0 in
theorem all_three_vertex_graphs_match : ((List.range 512).filter mismatch).length = 0 := by decide

end Plasma.Dependencies.Examples
