import Spec.Identity.Replay

/-! Independent synthetic expected results: no use of authorize/read/step to
construct expected observations. The same records drive proof examples and
the strict executable oracle. -/
namespace Plasma.Identity.Fixtures
open Plasma Plasma.Identity Plasma.Identity.Replay

def scopes : List Scope := [.boardRead,.messageWrite,.taskRead,.taskWork,.delegationManage]
def credential : Credential := ⟨7,21,80,1,.boardAccess,"https://plasma.invalid/mcp",scopes,100,false⟩
def grant : Grant := ⟨80,21,1,10,scopes,none,120,false⟩
def chain : Chain := ⟨grant,⟨21,true⟩,⟨10,true⟩,⟨1,10,.owner,true⟩⟩
def channels : List Channel :=
  [⟨1,1,false,[]⟩, ⟨1,2,true,[]⟩, ⟨1,3,true,[10]⟩, ⟨2,1,false,[10]⟩]
def policy : Policy := ⟨true,some credential,some chain,channels⟩
def ctx : Context := ⟨some 7,"https://plasma.invalid/mcp",.mcpHttp,99,1⟩
def target : Target := ⟨1,1,some 50⟩
def rows : List Resource :=
  [⟨2,1,50,21,"match"⟩,⟨1,2,51,21,"match"⟩,⟨1,1,50,21,"match"⟩,
   ⟨1,1,52,10,"match"⟩,⟨1,3,53,22,"match"⟩,⟨1,1,54,21,"other"⟩]
def state (p : Policy := policy) : State := ⟨⟨p,[]⟩,rows⟩
def initial := state policy

def expectedPermit (q : Context) (op : Operation) (t : Target) : Permit :=
  ⟨q.tx,21,10,7,80,op,t⟩

def goodAction (s : State) (q : Context) (op : Operation) (t : Target) : Record :=
  let pt := expectedPermit q op t
  ⟨.apply q op t,⟨{s with action := {s.action with effects := s.action.effects ++ [pt]}},.decision (.allowed pt)⟩⟩

def deniedAction (s : State) (q : Context) (op : Operation) (t : Target) (e : Denial) : Record :=
  ⟨.apply q op t,⟨s,.decision (.denied e)⟩⟩
def readRecord (s : State) (q : Context) (rq : ReadQuery) (obs : ReadObservation) : Record :=
  ⟨.read q rq,⟨s,.query obs⟩⟩

def witness (s : State) (rs : List Record) : Witness :=
  ⟨1,contractC3,s,rs,(rs.getLast?.map (·.outcome.after)).getD s⟩

def single (s : State) (r : Record) : Witness := witness s [r]
def deny (p : Policy) (q : Context) (o : Operation) (t : Target) (e : Denial) : Witness :=
  single (state p) (deniedAction (state p) q o t e)

def good := goodAction initial ctx .messageEditSelf target
def goodRead := readRecord initial ctx (.get 1 1 50) (.item ⟨50,1,"match"⟩)
def goodSearch := readRecord initial ctx (.search 1 "match" 1 1) (.page ⟨3,[⟨52,1,"match"⟩],some 2⟩)
def zeroPage := readRecord initial ctx (.search 1 "match" 1 0) (.page ⟨3,[],none⟩)
def afterGranted := good.outcome.after
def afterRevoke : State := {afterGranted with action := {afterGranted.action with policy := {policy with chain := some {chain with grant := {grant with revoked := true}}}}}
def grantRevocation : Record := ⟨.revokeGrant,⟨afterRevoke,.trustedPolicyCommit⟩⟩
def replayAfterRevoke := deniedAction afterRevoke {ctx with tx := 2} .messageEditSelf target .revokedCredential
def revokedTrace := witness initial [good,grantRevocation,replayAfterRevoke]

def afterRemove : State := {afterGranted with action := {afterGranted.action with policy := {policy with chain := some {chain with member := {chain.member with active := false}}}}}
def removal : Record := ⟨.removeMembership,⟨afterRemove,.trustedPolicyCommit⟩⟩
def removedRead := readRecord afterRemove {ctx with tx := 2} (.search 1 "match" 0 1) (.denied .revokedCredential)

def afterDemote : State := {afterGranted with action := {afterGranted.action with policy := {policy with chain := some {chain with member := {chain.member with role := .viewer}}}}}
def demotion : Record := ⟨.demoteViewer,⟨afterDemote,.trustedPolicyCommit⟩⟩
def deniedWork := deniedAction afterDemote {ctx with tx := 2} .taskWork ⟨1,1,none⟩ .forbidden
def permittedRead := readRecord afterDemote {ctx with tx := 2} (.get 1 1 50) (.item ⟨50,1,"match"⟩)

def oldGrantOnly : Policy := {policy with chain := some {chain with grant := {grant with scopes := [.boardRead]}}}
def oldCredentialOnly : Policy := {policy with credential := some {credential with scopes := [.boardRead]}}

/-- Same visible rows/ordering; vary inaccessible payload, ID, count and
foreign/hidden row positions. This is a fixed adversarial pair, independent
of generic hidden-insertion theorem above. -/
def alteredHidden : List Resource :=
  [⟨1,2,900,11,"different hidden text"⟩,⟨1,1,50,21,"match"⟩,
   ⟨2,1,999,21,"match"⟩,⟨1,1,52,10,"match"⟩,
   ⟨2,1,998,21,"other"⟩,⟨1,3,53,22,"match"⟩,⟨1,1,54,21,"other"⟩]

def cases : List (String × String × Witness) :=
  [("exact delegated self edit","accepted",single initial good),
   ("delegated task-work authorization (C2 separate)","accepted",single initial (goodAction initial ctx .taskWork ⟨1,1,none⟩)),
   ("exact channel message read","accepted",single initial goodRead),
   ("visible rows count and page after filtering","accepted",single initial goodSearch),
   ("zero page capacity","accepted",single initial zeroPage),
   ("same visible page after hidden-world changes","accepted",
      let altered := {initial with resources := alteredHidden}
      single altered (readRecord altered ctx (.search 1 "match" 1 1) (.page ⟨3,[⟨52,1,"match"⟩],some 2⟩))),
   ("foreign workspace not-found same object ID","accepted",deny policy ctx .messageRead ⟨2,1,some 50⟩ .notFound),
   ("hidden restricted channel even owner","accepted",deny policy ctx .messageRead ⟨1,2,some 51⟩ .notFound),
   ("nonexistent ID same not-found","accepted",deny policy ctx .messageRead ⟨1,1,some 999⟩ .notFound),
   ("empty grant allowlist","accepted",deny {policy with chain := some {chain with grant := {grant with channels := some []}}} ctx .messageRead target .notFound),
   ("allowlist excludes visible channel","accepted",deny {policy with chain := some {chain with grant := {grant with channels := some [3]}}} ctx .messageRead target .notFound),
   ("explicit restricted membership and allowlist","accepted",
      let p := {policy with chain := some {chain with grant := {grant with channels := some [3]}}}
      single (state p) (readRecord (state p) ctx (.get 1 3 53) (.item ⟨53,3,"match"⟩))),
   ("grant scope intersection","accepted",deny oldGrantOnly ctx .messageEditSelf target .forbidden),
   ("credential scope intersection","accepted",deny oldCredentialOnly ctx .messageEditSelf target .forbidden),
   ("on-behalf-of is not actor self","accepted",deny policy ctx .messageEditSelf ⟨1,1,some 52⟩ .forbidden),
   ("agent cap no further grants","accepted",deny policy ctx .grantCreate ⟨1,1,none⟩ .forbidden),
   ("human-only directory","accepted",deny policy ctx .actorList ⟨1,1,none⟩ .forbidden),
   ("credential exact expiry","accepted",deny policy {ctx with now := 100} .messageEditSelf target .expiredCredential),
   ("grant exact expiry","accepted",deny {policy with chain := some {chain with grant := {grant with expiresAt := 99}}} ctx .messageEditSelf target .expiredCredential),
   ("wrong audience substring","accepted",deny policy {ctx with expectedAudience := "https://plasma.invalid"} .messageEditSelf target .invalidCredential),
   ("browser bearer rejected","accepted",deny {policy with credential := some {credential with kind := .browserSession}} ctx .messageEditSelf target .invalidCredential),
   ("provider token rejected","accepted",deny {policy with credential := some {credential with kind := .providerToken}} ctx .messageEditSelf target .invalidCredential),
   ("unknown verifier handle","accepted",deny policy {ctx with presented := some 8} .messageEditSelf target .invalidCredential),
   ("missing credential","accepted",deny policy {ctx with presented := none} .messageEditSelf target .authRequired),
   ("unavailable verifier fail closed","accepted",deny {policy with available := false} ctx .messageEditSelf target .authUnavailable),
   ("mismatched grant actor","accepted",deny {policy with chain := some {chain with actor := ⟨22,true⟩}} ctx .messageEditSelf target .revokedCredential),
   ("inactive user","accepted",deny {policy with chain := some {chain with owner := ⟨10,false⟩}} ctx .messageEditSelf target .revokedCredential),
   ("foreign membership","accepted",deny {policy with chain := some {chain with member := {chain.member with workspace := 2}}} ctx .messageEditSelf target .revokedCredential),
   ("revoked credential","accepted",deny {policy with credential := some {credential with revoked := true}} ctx .messageEditSelf target .revokedCredential),
   ("old verified context after grant revocation","accepted",revokedTrace),
   ("old verified context after membership removal","accepted",witness initial [good,removal,removedRead]),
   ("role demotion fences work but permits read","accepted",witness initial [good,demotion,deniedWork,permittedRead]),
   ("forged visible result for hidden object","rejected",single initial (readRecord initial ctx (.get 1 2 51) (.item ⟨51,2,"match"⟩))),
   ("hidden rows inflate total/page","rejected",single initial (readRecord initial ctx (.search 1 "match" 1 1) (.page ⟨5,[⟨51,2,"match"⟩],some 2⟩))),
   ("privilege union forged permit","rejected",single (state oldGrantOnly) (goodAction (state oldGrantOnly) ctx .messageEditSelf target)),
   ("wrong actor attribution","rejected",single initial ⟨good.command,{good.outcome with observed := .decision (.allowed {expectedPermit ctx .messageEditSelf target with actor := 10})}⟩),
   ("stale revoked grant forged permit","rejected",witness initial [good,grantRevocation,goodAction afterRevoke {ctx with tx := 2} .messageEditSelf target]),
   ("denial with forged durable effect","rejected",single initial ⟨.apply ctx .grantCreate ⟨1,1,none⟩,⟨afterGranted,.decision (.denied .forbidden)⟩⟩),
   ("missing authorization progression","rejected",single initial (deniedAction initial ctx .messageEditSelf target .forbidden)),
   ("expired credential forged success","rejected",single initial (goodAction initial {ctx with now := 100} .messageEditSelf target)),
   ("wrong contract","contract_mismatch",{single initial good with contractC3Sha256 := "wrong"}),
   ("wrong version","unsupported_version",{single initial good with version := 2})]

theorem reachable_self_edit : accepts (single initial good) = true := by decide
theorem reachable_filtered_read : accepts (single initial goodSearch) = true := by decide
theorem reachable_revocation_retry : accepts revokedTrace = true := by decide
theorem stale_grant_negative :
    accepts (witness initial [good,grantRevocation,goodAction afterRevoke {ctx with tx := 2} .messageEditSelf target]) = false := by decide
theorem foreign_hidden_same_error :
    read policy rows ctx (.get 2 1 50) = read policy rows ctx (.get 1 2 51) := by decide
theorem unreachable_hidden_page :
    accepts (single initial (readRecord initial ctx (.search 1 "match" 1 1) (.page ⟨5,[⟨51,2,"match"⟩],some 2⟩))) = false := by decide

theorem paired_noninterference_get :
    read policy rows ctx (.get 1 1 50) = read policy alteredHidden ctx (.get 1 1 50) := by decide
theorem paired_noninterference_search :
    read policy rows ctx (.search 1 "match" 1 1) = read policy alteredHidden ctx (.search 1 "match" 1 1) := by decide

end Plasma.Identity.Fixtures

def main : IO Unit := do
  for (name,expected,w) in Plasma.Identity.Fixtures.cases do
    IO.println (Lean.Json.mkObj [("name", Lean.toJson name),("expected", Lean.toJson expected),
      ("witness", Lean.toJson w)]).compress
