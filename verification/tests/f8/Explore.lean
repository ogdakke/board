import Spec.Protocol.Examples
import Lean
open Lean Plasma.Protocol Plasma.Protocol.Examples

-- All required methods independently absent/working/disabled/duplicate,
-- all required permissions and both valid/unauthenticated snapshots. Other
-- methods remain working and allowed. Exact finite exploration; no sampling.
def entriesFor (f : Feature) (regCode : Nat) : Registry :=
  let requested := bundle f
  let rest := registry.filter (fun h => !(requested.contains h.method))
  rest ++ (requested.zipIdx).flatMap (fun (m,i) =>
    match regCode / (4^i) % 4 with
    | 0 => [] | 1 => [⟨m,true⟩] | 2 => [⟨m,false⟩] | _ => [⟨m,true⟩,⟨m,true⟩])

def grantsFor (f : Feature) (mask : Nat) : List Method :=
  let requested := bundle f
  let rest := methods.filter (fun m => !requested.contains m)
  rest ++ ((requested.zipIdx).filter (fun (_,i) => mask / (2^i) % 2 == 1)).map Prod.fst

def featureTag : Feature → String
  | .tools => "tools" | .resources => "resources" | .events => "events" | .skills => "skills"

def main : IO Unit := do
  for f in features do
    let n := (bundle f).length
    for rc in [0:4^n] do
      for mask in [0:2^n] do
        for auth in [false,true] do
          let reg := entriesFor f rc
          let c := {current with authenticated := auth, allowedMethods := grantsFor f mask}
          let obs := discover reg c
          let result := Json.mkObj [("feature",toJson (featureTag f)),("registryCode",toJson rc),
            ("permissionMask",toJson mask),("authenticated",toJson auth),
            ("advertised",toJson (obs.any (fun d => d.advertised.contains f))),
            ("supported",toJson (supported reg c f)),
            ("dispatch",toJson ((bundle f).map (fun m => dispatch reg c m)))]
          IO.println result.compress
