import Spec.CurrentLeaseReplay
import Spec.StrictJson

open Plasma.DispositionReplay

/-! Exact known readback, not a causal-history solver. The explicit witness
choice is hypothetical until separately supported by actual capture. -/
def runLine (line : String) : String :=
  let verdict := match Plasma.StrictJson.parse line with
    | .error _ => "invalid_json"
    | .ok j =>
      match Lean.fromJson? (α := Witness) j with
      | .error _ => "unsupported_or_invalid_schema"
      | .ok w =>
        if (Lean.toJson w).compress != j.compress then "noncanonical_schema"
        else if w.version != 3 then "unsupported_version"
        else if w.rule != .nonShortening || w.contractC2Sha256 != Plasma.CurrentLeaseReplay.contractC2
          || w.kind != "sealed-expiry-disposition" then "contract_mismatch"
        else if w.records.length > 4096 then "inconclusive_bound"
        else if w.finalReadback.isNone then "inconclusive_missing_readback"
        else if Plasma.CurrentLeaseReplay.acceptsDisposition w then "accepted"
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
