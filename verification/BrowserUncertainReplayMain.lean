import Spec.BrowserUncertain
import Spec.StrictJson
open Plasma.BrowserUncertain

def runLine (line : String) : String :=
  let verdict := match Plasma.StrictJson.parse line with
    | .error _ => "invalid_json"
    | .ok j => match Lean.fromJson? (α := Witness) j with
      | .error _ => "unsupported_or_invalid_schema"
      | .ok w =>
        if (Lean.toJson w).compress != j.compress then "noncanonical_schema"
        else if w.version != 2 then "unsupported_version"
        else if w.contractC2Sha256 != Plasma.Messages.contractC2 || w.contractC8Sha256 != Plasma.Messages.contractC8 then "contract_mismatch"
        else if w.records.length > 5 then "inconclusive_bound"
        else if (finish w).isSome then "accepted" else "rejected"
  (Lean.Json.mkObj [("verdict",Lean.toJson verdict)]).compress

def main : IO UInt32 := do
  let stdin ← IO.getStdin
  let stdout ← IO.getStdout
  for _ in [:4096] do
    let line ← stdin.getLine
    if line.isEmpty then return 0
    if line.length > 4 * 1024 * 1024 then
      stdout.putStrLn "{\"verdict\":\"inconclusive_input_bound\"}"
      return 2
    stdout.putStrLn (runLine line)
  stdout.putStrLn "{\"verdict\":\"inconclusive_record_bound\"}"
  return 2
