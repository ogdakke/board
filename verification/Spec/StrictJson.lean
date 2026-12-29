import Lean.Data.Json.Parser

/-! Witness-only JSON decoder. Lean's standard object parser overwrites earlier
duplicate fields; a record with two contradictory contract/version fields
must not become an accepted witness. Reuse Lean's token-level parser for
strings and whitespace but explicitly reject duplicate decoded keys at every
object. Witness schemas contain only nonnegative integer numbers; constrain
decimal literal size/depth and reject numeric exponents/fractions rather than
normalizing alternate representations. This executable parser is part of the
observation boundary, not a kernel theorem about JSON. -/
namespace Plasma.StrictJson
open Lean Std.Internal.Parsec Std.Internal.Parsec.String

private def expect (c : Char) : Parser Unit :=
  Json.Parser.lookahead (fun a => a = c) (String.singleton c) *> skip *> ws

private def stringValue : Parser String := do
  Json.Parser.lookahead (fun c => c = '"') "quoted string"
  skip
  let s ← Json.Parser.str
  ws
  return s

private def digit (c : Char) : Bool := '0' ≤ c && c ≤ '9'

private partial def digits (acc count : Nat) : Parser Nat := do
  if ← isEof then return acc
  let c ← peek!
  if digit c then
    if count ≥ 128 then fail "integer literal bound"
    skip
    digits (acc * 10 + (c.val - '0'.val).toNat) (count+1)
  else return acc

private def numberValue : Parser Json := do
  let c ← peek!
  if !digit c then fail "expected nonnegative integer"
  skip
  let n ← if c = '0' then pure 0 else digits (c.val - '0'.val).toNat 1
  ws
  return Json.num (JsonNumber.fromNat n)

mutual
  private partial def value (depth : Nat) : Parser Json := do
    if depth > 128 then fail "JSON nesting bound"
    let c ← peek!
    if c = '{' then
      expect '{'
      if (← peek!) = '}' then
        expect '}'
        return Json.obj RBNode.leaf
      else return Json.obj (← objectFields (depth+1) RBNode.leaf)
    else if c = '[' then
      expect '['
      if (← peek!) = ']' then
        expect ']'
        return Json.arr #[]
      else return Json.arr (← arrayValues (depth+1) #[])
    else if c = '"' then return Json.str (← stringValue)
    else if c = 't' then skipString "true"; ws; return Json.bool true
    else if c = 'f' then skipString "false"; ws; return Json.bool false
    else if c = 'n' then skipString "null"; ws; return Json.null
    else numberValue

  private partial def objectFields (depth : Nat)
      (fields : RBNode String (fun _ => Json)) : Parser (RBNode String (fun _ => Json)) := do
    let key ← stringValue
    if (fields.find compare key).isSome then fail "duplicate object key"
    expect ':'
    let item ← value depth
    let fields := fields.insert compare key item
    let c ← peek!
    if c = '}' then expect '}'; return fields
    else if c = ',' then expect ','; objectFields depth fields
    else fail "expected object delimiter"

  private partial def arrayValues (depth : Nat) (items : Array Json) : Parser (Array Json) := do
    let item ← value depth
    let items := items.push item
    let c ← peek!
    if c = ']' then expect ']'; return items
    else if c = ',' then expect ','; arrayValues depth items
    else fail "expected array delimiter"
end

/-- Order-insensitive objects survive, but ambiguous duplicate keys do not. -/
def parse (s : String) : Except String Json :=
  Parser.run (do ws; let x ← value 0; eof; return x) s

end Plasma.StrictJson
