import Spec.Core

/-! F3, C3 current delegated-agent MCP authorization and selected message reads.
The verifier boundary provides only a symbolic credential identity, never
caller-authored actor/role claims. Current keyed lookups are trusted snapshots
of committed rows under the operation transaction. Neither cryptography,
provider identity linking, service principals nor database isolation is proved.
-/
namespace Plasma.Identity

abbrev UserId := Nat
abbrev CredentialId := Nat
abbrev GrantId := Nat
abbrev TxId := Nat

inductive Role
  | owner | admin | member | viewer
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Scope
  | boardRead | messageWrite | taskRead | taskWork | delegationManage
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

instance : LawfulBEq Scope where
  eq_of_beq := by intro a b h; cases a <;> cases b <;> first | rfl | contradiction
  rfl := by intro a; cases a <;> rfl

inductive CredentialKind
  | boardAccess | browserSession | localCli | providerToken
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Transport
  | mcpHttp | browser | cli | stdio
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Operation
  | messageRead | search | messageCreate | messageEditSelf | taskRead | taskWork
  | grantCreate | actorList
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive Denial
  | authRequired | invalidCredential | expiredCredential | revokedCredential
  | authUnavailable | notFound | forbidden
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Credential where
  id : CredentialId
  actor : ActorId
  grant : GrantId
  workspace : WorkspaceId
  kind : CredentialKind
  audience : String
  scopes : List Scope
  expiresAt : LogicalTime
  revoked : Bool
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Grant where
  id : GrantId
  actor : ActorId
  workspace : WorkspaceId
  owner : UserId
  scopes : List Scope
  channels : Option (List ChannelId)
  expiresAt : LogicalTime
  revoked : Bool
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Agent where
  id : ActorId
  active : Bool
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure User where
  id : UserId
  active : Bool
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Member where
  workspace : WorkspaceId
  user : UserId
  role : Role
  active : Bool
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Chain where
  grant : Grant
  actor : Agent
  owner : User
  member : Member
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Channel where
  workspace : WorkspaceId
  id : ChannelId
  restricted : Bool
  explicitMembers : List UserId
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Resource where
  workspace : WorkspaceId
  channel : ChannelId
  id : MessageId
  owner : ActorId
  text : String
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- All current rows supplied by the committed keyed lookup for this credential.
The optional chain disappears if a current grant/actor/user/member row is absent.
IDs nonetheless checked explicitly. Channels scoped by workspace; unique channel
and message IDs within workspace are assumed by the abstraction from C4. -/
structure Policy where
  available : Bool
  credential : Option Credential
  chain : Option Chain
  channels : List Channel
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- Trusted verifier output; no user-supplied actor/role fields. Expected audience
is configured by the service, not Host/header. Current transaction and time
come from the transaction boundary, not the client. -/
structure Context where
  presented : Option CredentialId
  expectedAudience : String
  transport : Transport
  now : LogicalTime
  tx : TxId
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure Principal where
  credential : Credential
  chain : Chain
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def Binding (q : Context) (c : Credential) : Prop :=
  q.presented = some c.id ∧ q.transport = .mcpHttp ∧
  c.kind = .boardAccess ∧ c.audience = q.expectedAudience

instance (q : Context) (c : Credential) : Decidable (Binding q c) := by
  unfold Binding; infer_instance

def Current (c : Credential) (g : Chain) : Prop :=
  c.revoked = false ∧ g.grant.revoked = false ∧
  c.grant = g.grant.id ∧ c.actor = g.grant.actor ∧ c.actor = g.actor.id ∧
  c.workspace = g.grant.workspace ∧ c.workspace = g.member.workspace ∧
  g.grant.owner = g.owner.id ∧ g.grant.owner = g.member.user ∧
  g.actor.active = true ∧ g.owner.active = true ∧ g.member.active = true

instance (c : Credential) (g : Chain) : Decidable (Current c g) := by
  unfold Current; infer_instance

/-- Independent eligibility predicate for a verified current delegated actor. -/
def Authority (s : Policy) (q : Context) (p : Principal) : Prop :=
  s.available = true ∧ s.credential = some p.credential ∧ s.chain = some p.chain ∧
  Binding q p.credential ∧ Current p.credential p.chain ∧
  q.now < p.credential.expiresAt ∧ q.now < p.chain.grant.expiresAt

inductive Authentication
  | authenticated (principal : Principal)
  | denied (error : Denial)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- Canonical error priority only for this oracle; simultaneous unrelated
authentication failures have no specified C3 ordering guarantee. -/
inductive Authenticate (s : Policy) (q : Context) : Authentication → Prop
  | unavailable : s.available = false → Authenticate s q (.denied .authUnavailable)
  | missing : s.available = true → q.presented = none → Authenticate s q (.denied .authRequired)
  | absent : s.available = true → q.presented ≠ none → s.credential = none →
      Authenticate s q (.denied .invalidCredential)
  | badBinding {c} : s.available = true → q.presented ≠ none → s.credential = some c →
      ¬ Binding q c → Authenticate s q (.denied .invalidCredential)
  | expired {c} : s.available = true → s.credential = some c → Binding q c →
      c.expiresAt ≤ q.now → Authenticate s q (.denied .expiredCredential)
  | noChain {c} : s.available = true → s.credential = some c → Binding q c →
      q.now < c.expiresAt → s.chain = none → Authenticate s q (.denied .revokedCredential)
  | stale {c g} : s.available = true → s.credential = some c → Binding q c →
      q.now < c.expiresAt → s.chain = some g → ¬ Current c g →
      Authenticate s q (.denied .revokedCredential)
  | expiredGrant {c g} : s.available = true → s.credential = some c → Binding q c →
      q.now < c.expiresAt → s.chain = some g → Current c g → g.grant.expiresAt ≤ q.now →
      Authenticate s q (.denied .expiredCredential)
  | valid {p} : Authority s q p → Authenticate s q (.authenticated p)

def authenticate (s : Policy) (q : Context) : Authentication :=
  if !s.available then .denied .authUnavailable else
  if q.presented = none then .denied .authRequired else
  match s.credential with
  | none => .denied .invalidCredential
  | some c =>
    if ¬ Binding q c then .denied .invalidCredential else
    if c.expiresAt ≤ q.now then .denied .expiredCredential else
    match s.chain with
    | none => .denied .revokedCredential
    | some g =>
      if ¬ Current c g then .denied .revokedCredential else
      if g.grant.expiresAt ≤ q.now then .denied .expiredCredential
      else .authenticated ⟨c,g⟩

theorem binding_present {q c} (b : Binding q c) : q.presented ≠ none := by
  intro h; have z := b.1; rw [h] at z; exact Option.noConfusion z

theorem authenticate_sound (s q) : Authenticate s q (authenticate s q) := by
  unfold authenticate
  split
  next h => exact .unavailable (by simpa using h)
  next h =>
    have av : s.available = true := by simpa using h
    split
    next h => exact .missing av h
    next hp =>
      split
      next hc => exact .absent av hp hc
      next c hc =>
        split
        next hb => exact .badBinding av hp hc hb
        next hb =>
          have bind : Binding q c := Decidable.not_not.mp hb
          split
          next he => exact .expired av hc bind he
          next he =>
            have live := Nat.lt_of_not_ge he
            split
            next hg => exact .noChain av hc bind live hg
            next g hg =>
              split
              next hg' => exact .stale av hc bind live hg hg'
              next hg' =>
                have cur : Current c g := Decidable.not_not.mp hg'
                split
                next hx => exact .expiredGrant av hc bind live hg cur hx
                next hx => exact .valid ⟨av,hc,hg,bind,cur,live,Nat.lt_of_not_ge hx⟩

theorem authenticate_complete {s q r} (h : Authenticate s q r) : authenticate s q = r := by
  cases h with
  | unavailable h => simp [authenticate,h]
  | missing a b => simp [authenticate,a,b]
  | absent a b c => simp [authenticate,a,b,c]
  | badBinding a b c d => simp [authenticate,a,b,c,d]
  | expired a c b d => simp [authenticate,a,c,b,binding_present b,d]
  | noChain a c b d e => simp [authenticate,a,c,b,binding_present b,Nat.not_le_of_lt d,e]
  | stale a c b d e f => simp [authenticate,a,c,b,binding_present b,Nat.not_le_of_lt d,e,f]
  | expiredGrant a c b d e f g =>
    simp [authenticate,a,c,b,binding_present b,Nat.not_le_of_lt d,e,f,g]
  | valid h =>
    obtain ⟨a,c,g,b,k,d,e⟩ := h
    simp [authenticate,a,c,g,b,binding_present b,k,Nat.not_le_of_lt d,Nat.not_le_of_lt e]

theorem authenticated_current {s q p} (h : authenticate s q = .authenticated p) :
    Authority s q p := by
  have r := authenticate_sound s q
  rw [h] at r
  cases r
  assumption

def requiredScope : Operation → Scope
  | .messageRead | .search | .actorList => .boardRead
  | .messageCreate | .messageEditSelf => .messageWrite
  | .taskRead => .taskRead
  | .taskWork => .taskWork
  | .grantCreate => .delegationManage

def agentCap : Operation → Bool
  | .grantCreate | .actorList => false
  | _ => true

def roleAllows (r : Role) : Operation → Bool
  | .messageRead | .search | .taskRead | .actorList => true
  | _ => r != .viewer

def ScopeAllowed (p : Principal) (o : Operation) : Prop :=
  agentCap o = true ∧ roleAllows p.chain.member.role o = true ∧
  requiredScope o ∈ p.credential.scopes ∧ requiredScope o ∈ p.chain.grant.scopes
instance (p : Principal) (o : Operation) : Decidable (ScopeAllowed p o) := by
  unfold ScopeAllowed; infer_instance

def ChannelAllowed (p : Principal) (c : Channel) : Prop :=
  c.workspace = p.credential.workspace ∧
  (c.restricted = false ∨ p.chain.owner.id ∈ c.explicitMembers) ∧
  (match p.chain.grant.channels with | none => True | some xs => c.id ∈ xs)

instance (p : Principal) (c : Channel) : Decidable (ChannelAllowed p c) := by
  unfold ChannelAllowed
  split <;> infer_instance

def visibleChannel (s : Policy) (p : Principal) (ws : WorkspaceId) (ch : ChannelId) : Bool :=
  s.channels.any fun c => decide (c.workspace = ws ∧ c.id = ch ∧ ChannelAllowed p c)

def VisibleChannel (s : Policy) (p : Principal) (ws : WorkspaceId) (ch : ChannelId) : Prop :=
  ∃ c ∈ s.channels, c.workspace = ws ∧ c.id = ch ∧ ChannelAllowed p c

theorem visible_iff (s p ws ch) : visibleChannel s p ws ch = true ↔ VisibleChannel s p ws ch := by
  simp [visibleChannel,VisibleChannel,List.any_eq_true]

structure Target where
  workspace : WorkspaceId
  channel : ChannelId
  object : Option MessageId
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- Referential row lookup filters tenant/channel before matching object ID;
a nonexistent resource and one visible only outside this channel both absent.
Task operations here authorize at channel boundary only; lease and object state
are F1/C2 premises, not conferred by this C3 permit. -/
def resolve (rows : List Resource) (t : Target) : Option Resource :=
  rows.find? fun r => decide (r.workspace = t.workspace ∧ r.channel = t.channel ∧ some r.id = t.object)

def needsObject : Operation → Bool
  | .messageRead | .messageEditSelf => true
  | _ => false

def targetExists (rows : List Resource) (o : Operation) (t : Target) : Bool :=
  if needsObject o then (resolve rows t).isSome else true

def selfAllowed (rows : List Resource) (p : Principal) (o : Operation) (t : Target) : Bool :=
  if o = .messageEditSelf then (resolve rows t).any fun r => r.owner == p.credential.actor
  else true

structure Permit where
  tx : TxId
  actor : ActorId
  onBehalfOf : UserId
  credential : CredentialId
  grant : GrantId
  operation : Operation
  target : Target
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def permit (q : Context) (p : Principal) (o : Operation) (t : Target) : Permit :=
  ⟨q.tx,p.credential.actor,p.chain.owner.id,p.credential.id,p.chain.grant.id,o,t⟩

inductive Decision
  | allowed (permit : Permit)
  | denied (error : Denial)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

/-- Independently stated legal authorization results. Explicitly classify
nonexistent/inaccessible target before insufficient visible permissions. -/
inductive Authorize (s : Policy) (rows : List Resource) (q : Context)
    (o : Operation) (t : Target) : Decision → Prop
  | unauth {e} : Authenticate s q (.denied e) → Authorize s rows q o t (.denied e)
  | hidden {p} : Authority s q p →
      ¬ VisibleChannel s p t.workspace t.channel →
      Authorize s rows q o t (.denied .notFound)
  | absent {p} : Authority s q p → VisibleChannel s p t.workspace t.channel →
      targetExists rows o t = false → Authorize s rows q o t (.denied .notFound)
  | insufficient {p} : Authority s q p → VisibleChannel s p t.workspace t.channel →
      targetExists rows o t = true → ¬ ScopeAllowed p o →
      Authorize s rows q o t (.denied .forbidden)
  | otherActor {p} : Authority s q p → VisibleChannel s p t.workspace t.channel →
      targetExists rows o t = true → ScopeAllowed p o → selfAllowed rows p o t = false →
      Authorize s rows q o t (.denied .forbidden)
  | granted {p} : Authority s q p → VisibleChannel s p t.workspace t.channel →
      targetExists rows o t = true → ScopeAllowed p o → selfAllowed rows p o t = true →
      Authorize s rows q o t (.allowed (permit q p o t))

def authorize (s : Policy) (rows : List Resource) (q : Context) (o : Operation) (t : Target) : Decision :=
  match authenticate s q with
  | .denied e => .denied e
  | .authenticated p =>
    if !visibleChannel s p t.workspace t.channel then .denied .notFound else
    if !targetExists rows o t then .denied .notFound else
    if ¬ ScopeAllowed p o then .denied .forbidden else
    if !selfAllowed rows p o t then .denied .forbidden else
    .allowed (permit q p o t)

theorem authorize_sound (s rows q o t) : Authorize s rows q o t (authorize s rows q o t) := by
  unfold authorize
  split
  next e h => exact .unauth (h ▸ authenticate_sound s q)
  next p h =>
    have auth := authenticated_current h
    split
    next v =>
      apply Authorize.hidden auth
      intro hx
      have vv := (visible_iff s p t.workspace t.channel).mpr hx
      simp [vv] at v
    next v =>
      have vis : VisibleChannel s p t.workspace t.channel :=
        (visible_iff s p t.workspace t.channel).mp (by simpa using v)
      split
      next x => exact .absent auth vis (by simpa using x)
      next x =>
        have ex : targetExists rows o t = true := by simpa using x
        split
        next a => exact .insufficient auth vis ex a
        next a =>
          have allowed : ScopeAllowed p o := Decidable.not_not.mp a
          split
          next e => exact .otherActor auth vis ex allowed (by simpa using e)
          next e => exact .granted auth vis ex allowed (by simpa using e)

theorem authorize_complete {s rows q o t r} (h : Authorize s rows q o t r) :
    authorize s rows q o t = r := by
  cases h with
  | unauth h => simp [authorize,authenticate_complete h]
  | hidden a b =>
    simp [authorize,authenticate_complete (.valid a), show visibleChannel s _ t.workspace t.channel = false from by
      cases hb : visibleChannel s _ t.workspace t.channel
      · rfl
      · exact False.elim (b ((visible_iff _ _ _ _).mp hb))]
  | absent a b c => simp [authorize,authenticate_complete (.valid a),(visible_iff _ _ _ _).mpr b,c]
  | insufficient a b c d => simp [authorize,authenticate_complete (.valid a),(visible_iff _ _ _ _).mpr b,c,d]
  | otherActor a b c d e => simp [authorize,authenticate_complete (.valid a),(visible_iff _ _ _ _).mpr b,c,d,e]
  | granted a b c d e => simp [authorize,authenticate_complete (.valid a),(visible_iff _ _ _ _).mpr b,c,d,e]

theorem allowed_requires_current {s rows q o t pt} (h : authorize s rows q o t = .allowed pt) :
    ∃ p, Authority s q p ∧ VisibleChannel s p t.workspace t.channel ∧
    ScopeAllowed p o ∧ selfAllowed rows p o t = true ∧ pt = permit q p o t := by
  have r := authorize_sound s rows q o t
  rw [h] at r
  cases r with
  | granted a b _ d e => exact ⟨_,a,b,d,e,rfl⟩


theorem permitted_same_workspace {s rows q o t pt} (h : authorize s rows q o t = .allowed pt) :
    ∃ p, Authority s q p ∧ t.workspace = p.credential.workspace := by
  obtain ⟨p, ha, ⟨c, _, hw, _, hc⟩, _, _, _⟩ := allowed_requires_current h
  exact ⟨p,ha,hw.symm.trans hc.1⟩

theorem permitted_scope_intersection {s rows q o t pt} (h : authorize s rows q o t = .allowed pt) :
    ∃ p, Authority s q p ∧ requiredScope o ∈ p.credential.scopes ∧
        requiredScope o ∈ p.chain.grant.scopes ∧ agentCap o = true := by
  obtain ⟨p,ha,_,hs,_,_⟩ := allowed_requires_current h
  exact ⟨p,ha,hs.2.2.1,hs.2.2.2,hs.1⟩

theorem permit_bound_to_tx_and_operation {s rows q o t pt}
    (h : authorize s rows q o t = .allowed pt) :
    pt.tx = q.tx ∧ pt.operation = o ∧ pt.target = t := by
  obtain ⟨p,_,_,_,_,hp⟩ := allowed_requires_current h
  simp [hp,permit]

theorem permit_exact_actor_and_delegator {s rows q o t pt}
    (h : authorize s rows q o t = .allowed pt) :
    ∃ p, Authority s q p ∧ pt.actor = p.credential.actor ∧ pt.onBehalfOf = p.chain.grant.owner := by
  obtain ⟨p,ha,_,_,_,hp⟩ := allowed_requires_current h
  obtain ⟨_,_,_,_,_,_,_,ownerEq,_,_,_,_⟩ := ha.2.2.2.2.1
  exact ⟨p,ha,by simp [hp,permit],by simpa [hp,permit] using ownerEq.symm⟩

theorem no_delegated_grant_or_actor_directory {s rows q o t pt}
    (h : authorize s rows q o t = .allowed pt) :
    o ≠ .grantCreate ∧ o ≠ .actorList := by
  obtain ⟨_,_,_,_,cap⟩ := permitted_scope_intersection h
  constructor <;> intro he <;> subst o <;> contradiction

theorem no_stale_at_credential_boundary {s rows q o t pt}
    (h : authorize s rows q o t = .allowed pt) :
    ∃ c, s.credential = some c ∧ q.now < c.expiresAt := by
  obtain ⟨p,ha,_,_,_,_⟩ := allowed_requires_current h
  exact ⟨p.credential,ha.2.1,ha.2.2.2.2.2.1⟩

theorem no_stale_at_grant_boundary {s rows q o t pt}
    (h : authorize s rows q o t = .allowed pt) :
    ∃ g, s.chain = some g ∧ q.now < g.grant.expiresAt := by
  obtain ⟨p,ha,_,_,_,_⟩ := allowed_requires_current h
  exact ⟨p.chain,ha.2.2.1,ha.2.2.2.2.2.2⟩

/-- Revocations are trusted committed admin state changes, not agent commands
or authentication side effects. Subsequent requests must re-resolve rows. -/
def revokeGrant (s : Policy) : Policy :=
  {s with chain := s.chain.map fun g => {g with grant := {g.grant with revoked := true}}}

def revokeCredential (s : Policy) : Policy :=
  {s with credential := s.credential.map fun c => {c with revoked := true}}

def removeMembership (s : Policy) : Policy :=
  {s with chain := s.chain.map fun g => {g with member := {g.member with active := false}}}

def demoteViewer (s : Policy) : Policy :=
  {s with chain := s.chain.map fun g => {g with member := {g.member with role := .viewer}}}

theorem revoked_grant_no_permit (s rows q o t pt) :
    authorize (revokeGrant s) rows q o t ≠ .allowed pt := by
  intro h
  obtain ⟨p,ha,_,_,_,_⟩ := allowed_requires_current h
  have hc := ha.2.2.1
  have active := ha.2.2.2.2.1.2.1
  cases hs : s.chain with
  | none => simp [revokeGrant,hs] at hc
  | some g =>
    simp [revokeGrant,hs] at hc
    rw [← hc] at active
    contradiction

theorem revoked_credential_no_permit (s rows q o t pt) :
    authorize (revokeCredential s) rows q o t ≠ .allowed pt := by
  intro h
  obtain ⟨p,ha,_,_,_,_⟩ := allowed_requires_current h
  have hc := ha.2.1
  have active := ha.2.2.2.2.1.1
  cases hs : s.credential with
  | none => simp [revokeCredential,hs] at hc
  | some c =>
    simp [revokeCredential,hs] at hc
    rw [← hc] at active
    contradiction

theorem removed_delegator_no_permit (s rows q o t pt) :
    authorize (removeMembership s) rows q o t ≠ .allowed pt := by
  intro h
  obtain ⟨p,ha,_,_,_,_⟩ := allowed_requires_current h
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,active⟩ := ha.2.2.2.2.1
  have hc := ha.2.2.1
  cases hs : s.chain with
  | none => simp [removeMembership,hs] at hc
  | some g =>
    simp [removeMembership,hs] at hc
    rw [← hc] at active
    contradiction

theorem demoted_delegator_no_work (s rows q t pt) :
    authorize (demoteViewer s) rows q .taskWork t ≠ .allowed pt := by
  intro h
  obtain ⟨p,ha,_,scope,_,_⟩ := allowed_requires_current h
  have hc := ha.2.2.1
  have allowed := scope.2.1
  cases hs : s.chain with
  | none => simp [demoteViewer,hs] at hc
  | some g =>
    simp [demoteViewer,hs] at hc
    rw [← hc] at allowed
    contradiction

/-- Model an atomic authorization-gated effect marker, not actual domain
mutation or SQL transaction. Caller cannot submit a cached Permit: every
operation invokes authorize on current committed snapshot. -/
structure ActionState where
  policy : Policy
  effects : List Permit
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

structure ActionResult where
  after : ActionState
  decision : Decision
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive ActionStep (s : ActionState) (rows : List Resource) (q : Context)
    (o : Operation) (t : Target) : ActionResult → Prop
  | denied {e} : Authorize s.policy rows q o t (.denied e) →
      ActionStep s rows q o t ⟨s,.denied e⟩
  | allowed {pt} : Authorize s.policy rows q o t (.allowed pt) →
      ActionStep s rows q o t ⟨{s with effects := s.effects ++ [pt]},.allowed pt⟩

def step (s : ActionState) (rows : List Resource) (q : Context) (o : Operation) (t : Target) : ActionResult :=
  match authorize s.policy rows q o t with
  | .denied e => ⟨s,.denied e⟩
  | .allowed pt => ⟨{s with effects := s.effects ++ [pt]},.allowed pt⟩

theorem step_sound (s rows q o t) : ActionStep s rows q o t (step s rows q o t) := by
  unfold step
  split
  next e h => exact .denied (h ▸ authorize_sound _ _ _ _ _)
  next pt h => exact .allowed (h ▸ authorize_sound _ _ _ _ _)

theorem step_complete {s rows q o t r} (h : ActionStep s rows q o t r) :
    step s rows q o t = r := by
  cases h <;> simp [step,authorize_complete ‹Authorize _ _ _ _ _ _›]

theorem denied_preserves_all {s rows q o t e} (h : (step s rows q o t).decision = .denied e) :
    (step s rows q o t).after = s := by
  cases hd : authorize s.policy rows q o t <;> simp [step,hd] at h ⊢

theorem effect_requires_current {s rows q o t pt}
    (h : (step s rows q o t).decision = .allowed pt) :
    ∃ p, Authority s.policy q p ∧ ScopeAllowed p o ∧
      (step s rows q o t).after.effects = s.effects ++ [pt] := by
  cases hd : authorize s.policy rows q o t with
  | denied e => simp [step,hd] at h
  | allowed pt' =>
    simp [step,hd] at h
    subst pt'
    obtain ⟨p,ha,_,hs,_,_⟩ := allowed_requires_current hd
    exact ⟨p,ha,hs,by simp [step,hd]⟩

/-! Selected pure read observations. Identifiers remain symbolic; neither
foreign IDs, hidden row count, private credential/owner information nor
database timing/traffic are returned. The query below is literal text equality,
not a claim about production tokenization/ranking. Pagination offsets are an
abstract equal-public-input parameter, not C6/C8 cursor semantics. -/
structure MessageView where
  id : MessageId
  channel : ChannelId
  text : String
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def view (r : Resource) : MessageView := ⟨r.id,r.channel,r.text⟩

def visibleRow (s : Policy) (p : Principal) (ws : WorkspaceId) (r : Resource) : Bool :=
  r.workspace == ws && visibleChannel s p ws r.channel

def visibleViews (s : Policy) (p : Principal) (ws : WorkspaceId) (rows : List Resource) : List MessageView :=
  (rows.filter (visibleRow s p ws)).map view

inductive ReadQuery
  | get (workspace : WorkspaceId) (channel : ChannelId) (id : MessageId)
  | search (workspace : WorkspaceId) (text : String) (offset limit : Nat)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def queryWorkspace : ReadQuery → WorkspaceId
  | .get ws _ _ | .search ws _ _ _ => ws

structure Page where
  total : Nat
  entries : List MessageView
  nextOffset : Option Nat
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

inductive ReadObservation
  | denied (error : Denial)
  | item (value : MessageView)
  | page (value : Page)
  deriving Repr, DecidableEq, BEq, Lean.ToJson, Lean.FromJson

def findView (views : List MessageView) (ch : ChannelId) (id : MessageId) : Option MessageView :=
  views.find? fun v => v.channel == ch && v.id == id

def page (views : List MessageView) (text : String) (offset limit : Nat) : Page :=
  let matching := views.filter fun v => v.text == text
  let entries := (matching.drop offset).take limit
  ⟨matching.length, entries,
    if limit > 0 && offset + entries.length < matching.length then some (offset + entries.length) else none⟩

/-- Target visibility precedes scope failure for single-item reads, preserving
NOT_FOUND for missing and hidden objects. Search is workspace-scoped; no
visible counts/snippets or cursor information before board:read authorization. -/
def read (s : Policy) (rows : List Resource) (q : Context) (rq : ReadQuery) : ReadObservation :=
  match authenticate s q with
  | .denied e => .denied e
  | .authenticated p =>
    let ws := queryWorkspace rq
    if ws ≠ p.credential.workspace then .denied .notFound else
    let visible := visibleViews s p ws rows
    match rq with
    | .get _ ch id =>
      match findView visible ch id with
      | none => .denied .notFound
      | some v => if ScopeAllowed p .messageRead then .item v else .denied .forbidden
    | .search _ text offset limit =>
      if ScopeAllowed p .search then .page (page visible text offset limit) else .denied .forbidden

def Readable (s : Policy) (q : Context) (rq : ReadQuery) (p : Principal) : Prop :=
  Authority s q p ∧ queryWorkspace rq = p.credential.workspace

inductive ReadRel (s : Policy) (rows : List Resource) (q : Context) : ReadQuery → ReadObservation → Prop
  | auth {rq e} : Authenticate s q (.denied e) → ReadRel s rows q rq (.denied e)
  | foreign {rq p} : Authority s q p → queryWorkspace rq ≠ p.credential.workspace →
      ReadRel s rows q rq (.denied .notFound)
  | absent {p ws ch id} : Readable s q (.get ws ch id) p →
      findView (visibleViews s p ws rows) ch id = none →
      ReadRel s rows q (.get ws ch id) (.denied .notFound)
  | forbiddenGet {p ws ch id v} : Readable s q (.get ws ch id) p →
      findView (visibleViews s p ws rows) ch id = some v → ¬ ScopeAllowed p .messageRead →
      ReadRel s rows q (.get ws ch id) (.denied .forbidden)
  | item {p ws ch id v} : Readable s q (.get ws ch id) p →
      findView (visibleViews s p ws rows) ch id = some v → ScopeAllowed p .messageRead →
      ReadRel s rows q (.get ws ch id) (.item v)
  | forbiddenSearch {p ws text offset limit} : Readable s q (.search ws text offset limit) p →
      ¬ ScopeAllowed p .search → ReadRel s rows q (.search ws text offset limit) (.denied .forbidden)
  | search {p ws text offset limit} : Readable s q (.search ws text offset limit) p →
      ScopeAllowed p .search →
      ReadRel s rows q (.search ws text offset limit) (.page (page (visibleViews s p ws rows) text offset limit))

theorem read_sound (s rows q rq) : ReadRel s rows q rq (read s rows q rq) := by
  cases ha : authenticate s q with
  | denied e =>
    have rel := authenticate_sound s q
    rw [ha] at rel
    simpa [read,ha] using (ReadRel.auth (rows := rows) (rq := rq) rel)
  | authenticated p =>
    have cur := authenticated_current ha
    by_cases hw : queryWorkspace rq = p.credential.workspace
    · cases rq with
      | get ws ch id =>
        simp only [queryWorkspace] at hw
        cases f : findView (visibleViews s p ws rows) ch id with
        | none =>
          have ff := f
          rw [hw] at ff
          simpa [read,ha,queryWorkspace,hw,ff] using
            (ReadRel.absent (s := s) (rows := rows) (q := q) ⟨cur,hw⟩ f)
        | some v =>
          have ff := f
          rw [hw] at ff
          by_cases h : ScopeAllowed p .messageRead
          · simpa [read,ha,queryWorkspace,hw,ff,h] using
              (ReadRel.item (s := s) (rows := rows) (q := q) ⟨cur,hw⟩ f h)
          · simpa [read,ha,queryWorkspace,hw,ff,h] using
              (ReadRel.forbiddenGet (s := s) (rows := rows) (q := q) ⟨cur,hw⟩ f h)
      | search ws text offset limit =>
        simp only [queryWorkspace] at hw
        by_cases h : ScopeAllowed p .search
        · simpa [read,ha,queryWorkspace,hw,h] using
            (ReadRel.search (s := s) (rows := rows) (q := q) (text := text) (offset := offset) (limit := limit) ⟨cur,hw⟩ h)
        · simpa [read,ha,queryWorkspace,hw,h] using
            (ReadRel.forbiddenSearch (s := s) (rows := rows) (q := q) (text := text) (offset := offset) (limit := limit) ⟨cur,hw⟩ h)
    · simpa [read,ha,hw] using (ReadRel.foreign (rows := rows) cur hw)

theorem read_complete {s rows q rq r} (h : ReadRel s rows q rq r) : read s rows q rq = r := by
  cases h with
  | auth h => simp [read,authenticate_complete h]
  | foreign a b => simp [read,authenticate_complete (.valid a),b]
  | absent a f =>
    have hw := a.2
    simp only [queryWorkspace] at hw
    rw [hw] at f
    simp [read,authenticate_complete (.valid a.1),hw,f,queryWorkspace]
  | forbiddenGet a f b =>
    have hw := a.2
    simp only [queryWorkspace] at hw
    rw [hw] at f
    simp [read,authenticate_complete (.valid a.1),hw,f,b,queryWorkspace]
  | item a f b =>
    have hw := a.2
    simp only [queryWorkspace] at hw
    rw [hw] at f
    simp [read,authenticate_complete (.valid a.1),hw,f,b,queryWorkspace]
  | forbiddenSearch a b =>
    have hw := a.2
    simp only [queryWorkspace] at hw
    simp [read,authenticate_complete (.valid a.1),hw,b,queryWorkspace]
  | search a b =>
    have hw := a.2
    simp only [queryWorkspace] at hw
    simp [read,authenticate_complete (.valid a.1),hw,b,queryWorkspace]

/-- Noninterference under identical policy, public request/context, and equal
ordered visible public row projection. Secret contents/count, tenant IDs,
hidden rows/owners and interleaving positions may differ. Equal symbolic IDs
mean we have already applied one common consistent opaque-ID renaming.
No timing, traffic, allocation, cache, storage, error priority beyond this
model, or client side-channel claim. -/
theorem read_noninterference (s : Policy) (q : Context) (rq : ReadQuery)
    (left right : List Resource)
    (low : ∀ p, authenticate s q = .authenticated p →
      visibleViews s p (queryWorkspace rq) left = visibleViews s p (queryWorkspace rq) right) :
    read s left q rq = read s right q rq := by
  unfold read
  split
  next => rfl
  next p h => simp only [low p h]

theorem filter_hidden_nil (xs : List Resource) (f : Resource → Bool)
    (hidden : ∀ x ∈ xs, f x = false) : xs.filter f = [] := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    have hx := hidden x (by simp)
    have hxs : ∀ y ∈ xs, f y = false := fun y hy => hidden y (by simp [hy])
    simp [List.filter_cons,hx,ih hxs]

/-- Stronger concrete example of arbitrary inaccessible rows inserted anywhere;
not merely an assumption of equal output. -/
theorem hidden_insertion_noninterference (s : Policy) (q : Context) (rq : ReadQuery)
    (pre hidden suffix : List Resource)
    (inaccessible : ∀ p, authenticate s q = .authenticated p →
      ∀ r ∈ hidden, visibleRow s p (queryWorkspace rq) r = false) :
    read s (pre ++ hidden ++ suffix) q rq = read s (pre ++ suffix) q rq := by
  apply read_noninterference
  intro p h
  have hnil := filter_hidden_nil hidden (visibleRow s p (queryWorkspace rq)) (inaccessible p h)
  simp [visibleViews,List.filter_append,hnil]

theorem foreign_row_invisible (s : Policy) (p : Principal) (ws : WorkspaceId) (r : Resource)
    (h : r.workspace ≠ ws) : visibleRow s p ws r = false := by
  simp [visibleRow,h]


theorem exact_self_actor {s rows q t pt}
    (h : authorize s rows q .messageEditSelf t = .allowed pt) :
    ∃ r ∈ rows, r.workspace = t.workspace ∧ r.channel = t.channel ∧
        some r.id = t.object ∧ r.owner = pt.actor := by
  obtain ⟨p,_,_,_,self,hp⟩ := allowed_requires_current h
  simp [selfAllowed] at self
  cases hr : resolve rows t with
  | none => simp [hr,Option.any] at self
  | some r =>
    have own : r.owner = p.credential.actor := by simpa [hr,Option.any] using self
    have find := List.find?_some hr
    simp only [decide_eq_true_eq] at find
    exact ⟨r,List.mem_of_find?_eq_some hr,find.1,find.2.1,find.2.2,by simpa [hp,permit] using own⟩

theorem restricted_requires_explicit {p c} (h : ChannelAllowed p c) (restricted : c.restricted = true) :
    p.chain.owner.id ∈ c.explicitMembers := by
  rcases h.2.1 with h | h
  · simp [restricted] at h
  · exact h

theorem empty_allowlist_no_channel {p c} (h : p.chain.grant.channels = some []) :
    ¬ ChannelAllowed p c := by
  intro allowed
  have hc := allowed.2.2
  simp [h] at hc

theorem visible_item_from_authorized_row {s rows q ws ch id v}
    (h : read s rows q (.get ws ch id) = .item v) :
    ∃ p r, Authority s q p ∧ r ∈ rows ∧ r.workspace = ws ∧
      VisibleChannel s p ws r.channel ∧ view r = v ∧ ScopeAllowed p .messageRead := by
  have rel := read_sound s rows q (.get ws ch id)
  rw [h] at rel
  cases rel with
  | item a f allowed =>
    have member := List.mem_of_find?_eq_some f
    simp only [visibleViews,List.mem_map,List.mem_filter] at member
    obtain ⟨r,⟨hr,vis⟩,hv⟩ := member
    simp [visibleRow] at vis
    exact ⟨_,r,a.1,hr,vis.1,(visible_iff _ _ _ _).mp vis.2,hv,allowed⟩

theorem enabled_authorization_progress {s rows q o t p}
    (a : Authority s q p) (v : VisibleChannel s p t.workspace t.channel)
    (e : targetExists rows o t = true) (sc : ScopeAllowed p o)
    (self : selfAllowed rows p o t = true) :
    authorize s rows q o t = .allowed (permit q p o t) :=
  authorize_complete (.granted a v e sc self)

end Plasma.Identity
