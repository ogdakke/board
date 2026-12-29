import Spec.CurrentLeaseReplay
import Spec.StrictJson

open Plasma.LeaseReplay
open Plasma.CurrentLeaseReplay

/-! One strict canonical JSON witness per line. This is not the F12 capture
parser and does not infer operation times or invent missing observations. -/
def runLine (line : String) : String :=
  let verdict := match Plasma.StrictJson.parse line with
    | .error _ => "invalid_json"
    | .ok j =>
      match Lean.fromJson? (α := Witness) j with
      | .error _ => "unsupported_or_invalid_schema"
      | .ok w =>
        if (Lean.toJson w).compress != j.compress then "noncanonical_schema"
        else if w.version != 3 then "unsupported_version"
        else if w.rule != .nonShortening || w.contractC2Sha256 != contractC2 then "contract_mismatch"
        else if w.steps.length > 4096 then "inconclusive_bound"
        else if Plasma.CurrentLeaseReplay.accepts w then "accepted"
        else "rejected"
  (Lean.Json.mkObj [("verdict", Lean.toJson verdict)]).compress

def main : IO UInt32 := do
  let input ← IO.getStdin
  let out ← IO.getStdout
  for _ in [:4096] do
    let line ← input.getLine
    if line.isEmpty then return 0
    if line.length > 4 * 1024 * 1024 then
      out.putStrLn "{\"verdict\":\"inconclusive_input_bound\"}"
      return 2
    out.putStrLn (runLine line)
  out.putStrLn "{\"verdict\":\"inconclusive_record_bound\"}"
  return 2
