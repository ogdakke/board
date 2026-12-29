import Spec
open Plasma

example : nextClock 130 129 = 130 := by decide
example : (⟨129, 129⟩ : DecisionInterval).strictlyBefore 130 = true := by decide
example : (⟨130, 130⟩ : DecisionInterval).strictlyBefore 130 = false := by decide
example : (⟨130, 130⟩ : DecisionInterval).atOrAfter 130 = true := by decide
example : (⟨129, 130⟩ : DecisionInterval).strictlyBefore 130 = false := by decide
example : (⟨129, 130⟩ : DecisionInterval).atOrAfter 130 = false := by decide
example : (⟨131, 130⟩ : DecisionInterval).valid = false := by decide
example : Claim.publicView ⟨1, 2, 99, 130⟩ = ⟨1, 130⟩ := by decide
