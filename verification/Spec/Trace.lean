import Spec.Core

/-! Versioned interchange between capture, independent model/oracle and
witness checker. No transport parser or fixture is trusted as the model.
Values are run-local symbolic observations, never raw credentials. -/
namespace Plasma

def traceVersion : Nat := 1

inductive EvidenceLayer
  | syntheticModel | nativeRepository | nativeService | clientCapture
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Backend
  | none | sqlite | postgres
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive RecordKind
  | invocation | response | durableReadback | emittedFrame | barrier
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Knowledge
  | success | denial | unknownCommit | inconclusive
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- Authoritative decision-time interval, never inferred from request time.
When a boundary is straddled, downstream replay must mark it inconclusive. -/
structure DecisionInterval where
  lower : LogicalTime
  upper : LogicalTime
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def DecisionInterval.valid (i : DecisionInterval) : Bool :=
  i.lower ≤ i.upper

def DecisionInterval.strictlyBefore (i : DecisionInterval) (deadline : LogicalTime) : Bool :=
  i.valid && i.upper < deadline

def DecisionInterval.atOrAfter (i : DecisionInterval) (deadline : LogicalTime) : Bool :=
  i.valid && deadline ≤ i.lower

theorem interval_boundary_disjoint (i : DecisionInterval) (deadline : LogicalTime) :
    ¬ (i.strictlyBefore deadline = true ∧ i.atOrAfter deadline = true) := by
  intro h
  have hb := h.1
  have ha := h.2
  simp [DecisionInterval.strictlyBefore, DecisionInterval.valid] at hb
  simp [DecisionInterval.atOrAfter, DecisionInterval.valid] at ha
  have hi : i.lower ≤ i.upper := hb.1
  have hlt : i.upper < deadline := hb.2
  have hge : deadline ≤ i.lower := ha.2
  exact Nat.not_lt_of_ge (Nat.le_trans hge hi) hlt

structure TraceHeader where
  version : Nat
  runId : String
  layer : EvidenceLayer
  backend : Backend
  productSha : Option String
  binarySha256 : Option String
  verificationSha : String
  contractSha256 : List (String × String)
  toolchain : String
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure TraceRecord where
  header : TraceHeader
  sequence : Nat
  kind : RecordKind
  opId : String
  caller : Option Caller
  operation : String
  args : Lean.Json
  observation : Lean.Json
  knowledge : Option Knowledge
  decisionTime : Option DecisionInterval
  /-- Explicit predecessor IDs; not an invented total order across workers. -/
  happensAfter : List String
  deriving Lean.ToJson, Lean.FromJson

def hexDigit (c : Char) : Bool :=
  ('0' ≤ c && c ≤ '9') || ('a' ≤ c && c ≤ 'f')

def canonicalHex (n : Nat) (s : String) : Bool :=
  s.length == n && s.toList.all hexDigit

/-- Basic envelope shape only. F10/F11 validate command, observation schema,
matching invocation/response, causal graph, completeness, and actual evidence. -/
def TraceHeader.valid (h : TraceHeader) : Bool :=
  h.version == traceVersion && !h.runId.isEmpty &&
  canonicalHex 40 h.verificationSha && !h.toolchain.isEmpty &&
  !h.contractSha256.isEmpty &&
  h.contractSha256.all (fun (_, sha) => canonicalHex 64 sha) &&
  match h.layer with
  | .syntheticModel => h.backend == .none && h.productSha.isNone && h.binarySha256.isNone
  | _ => h.backend != .none &&
      (h.productSha.any (canonicalHex 40)) &&
      (h.binarySha256.any (canonicalHex 64))

def TraceRecord.valid (r : TraceRecord) : Bool :=
  r.header.valid && !r.opId.isEmpty && !r.operation.isEmpty &&
  r.decisionTime.all DecisionInterval.valid &&
  match r.kind with
  | .invocation => r.caller.isSome && r.knowledge.isNone
  | .response => r.knowledge.isSome
  | _ => true

end Plasma
