import History.Search

open Lean Plasma.History

structure Input where
  history : History
  choices : Option (List Choice)
  deriving FromJson

def main : IO UInt32 := do
  let input ← IO.getStdin
  let output ← IO.getStdout
  let line ← input.getLine
  let result : Except String Input := (Json.parse line).bind fromJson?
  match result with
  | .error _ =>
    output.putStrLn "{\"verdict\":\"inconclusive\",\"reason\":\"invalid input\"}"
    return 2
  | .ok request =>
    output.putStrLn (toJson (assess request.history request.choices)).compress
    return 0
