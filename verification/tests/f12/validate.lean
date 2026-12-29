import Spec.Trace

open Plasma

/-- Envelope validation only, independent of adapter semantic proof coverage. -/
def validateFile (path : String) : IO Nat := do
  let lines ← IO.FS.lines path
  let mut previous : Option TraceHeader := none
  let mut seen : List String := []
  let mut count : Nat := 0
  for line in lines do
    let j ← match Lean.Json.parse line with
      | .ok j => pure j
      | .error e => throw (IO.userError ("bad JSON: " ++ e))
    let r ← match Lean.fromJson? (α := TraceRecord) j with
      | .ok r => pure r
      | .error e => throw (IO.userError ("bad trace schema: " ++ e))
    count := count + 1
    unless r.valid && r.sequence == count do
      throw (IO.userError "invalid trace envelope or sequence")
    match previous with
    | none => previous := some r.header
    | some h => unless h == r.header do throw (IO.userError "mixed run")
    if r.kind == .invocation then
      if seen.contains r.opId then throw (IO.userError "duplicate invocation")
      seen := r.opId :: seen
    else if r.kind == .response then
      unless seen.contains r.opId do throw (IO.userError "unmatched response")
      seen := seen.filter (· != r.opId)
  unless seen.isEmpty && count > 0 do throw (IO.userError "missing invocation response or empty")
  pure count

def main (args : List String) : IO UInt32 := do
  let mut n : Nat := 0
  for path in args do
    n := n + (← validateFile path)
  IO.println s!"F12: {args.length} traces, {n} records with valid v1 envelopes"
  pure 0
