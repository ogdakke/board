import History.Check

namespace Plasma.History

/-- All indices and both dispositions are enumerated. Prefixes that violate
the checker are pruned: later operations cannot repair a past observation
or a violated order. Fuel is exactly the number of invocations (≤6). -/
def candidates (h : History) : List Choice :=
  (List.range h.entries.length).flatMap (fun i =>
    [⟨i,.performed⟩, ⟨i,.absent⟩])

structure Scan where
  found : Option (List Choice) := none
  nodes : Nat := 0
  pruned : Nat := 0
  deriving Repr

def scan (h : History) : Nat → Accumulator → List Choice → Scan
  | 0, a, rev =>
    if complete h a && Plasma.LeaseReplay.accepts (witness h a) then
      ⟨some rev.reverse, 1, 0⟩ else ⟨none, 1, 0⟩
  | fuel + 1, a, rev =>
    (candidates h).foldl (fun (t : Scan) c =>
      if t.found.isSome then t else
        match advance h a c with
        | none => {t with pruned := t.pruned + 1}
        | some b =>
          let r := scan h fuel b (c :: rev)
          ⟨r.found, t.nodes + r.nodes, t.pruned + r.pruned⟩) ⟨none,1,0⟩

structure Report where
  verdict : String
  choices : Option (List Choice) := none
  replay : Option Plasma.LeaseReplay.Witness := none
  nodes : Nat := 0
  pruned : Nat := 0
  deriving Repr, Lean.ToJson

def assess (h : History) (supplied : Option (List Choice)) : Report :=
  if !h.supported then {verdict := "inconclusive"}
  else
    let r := match supplied with
    | some choices => {found := some choices : Scan}
    | none => scan h h.entries.length (initialAcc h) []
    match r.found with
    | none => ⟨"rejected_exhaustive",none,none,r.nodes,r.pruned⟩
    | some choices =>
      if checkWitness h choices then
        ⟨"accepted",some choices,
          (traverse h (initialAcc h) choices).map (witness h),r.nodes,r.pruned⟩
      else ⟨if supplied.isSome then "invalid_witness" else "inconclusive",
            none,none,r.nodes,r.pruned⟩

end Plasma.History
