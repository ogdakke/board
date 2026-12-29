import Spec.LeaseReplay
import Spec.Leases.SealedExpiry

/-! Independent exact comparator over the separately versioned amended
known-commit transition, not an implementation trace normalizer. -/
open Lean Plasma Plasma.Leases Plasma.LeaseReplay
structure AmendmentCase where
  name : String
  newOracleExpected : String
  witness : Witness
  deriving FromJson

def replayAmended (rule : RenewRule) (s : State) : List ObservedStep → Option State
  | [] => some s
  | first :: rest =>
    let computed := SealedExpiry.knownStep rule first.sample s first.operation
    if computed = first.observed then replayAmended rule computed.after rest else none

def assess (w : Witness) : String :=
  if w.version != 1 || w.rule != .nonShortening || w.contractC2Sha256 != "fd27cd38d604e4a3d22774c2a5e38cda45868d58b404db93765f206245fe3232"
  then "contract_mismatch"
  else if w.steps.length > 4096 || !validInitial w.initial then "unsupported"
  else if replayAmended w.rule w.initial w.steps = some w.final then "accepted" else "rejected"

def main (args : List String) : IO UInt32 := do
  let some file := args.head? | return 2
  let input ← IO.FS.readFile file
  let mut count := 0
  let mut failures := 0
  for line in input.splitOn "\n" do
    if line.isEmpty then continue
    match (Json.parse line).bind (fromJson? : Json → Except String AmendmentCase) with
    | .error e => IO.println s!"invalid: {e}"; failures := failures+1
    | .ok c =>
      let result := assess c.witness
      count := count+1
      if result != c.newOracleExpected then failures := failures+1
      IO.println s!"{c.name} expected={c.newOracleExpected} observed={result}"
  IO.println s!"passed={count-failures} total={count}"
  return if failures == 0 then 0 else 1
