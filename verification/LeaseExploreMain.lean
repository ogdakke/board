import Spec.LeaseExplore
open Plasma.LeaseExplore

def main : IO UInt32 := do
  let result := explore 4 initial []
  IO.println (Lean.Json.mkObj [
    ("modelOnly", Lean.toJson true),
    ("rule", Lean.toJson "nonShortening"),
    ("depth", Lean.toJson (4 : Nat)),
    ("alphabet", Lean.toJson alphabet),
    ("stats", Lean.toJson result)]).compress
  return if result.firstFailure.isNone then 0 else 1
