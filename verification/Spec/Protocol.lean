import Spec.Core

/-! F8: C6 server capability discovery and immutable skill catalog model.
Registry handler availability, verified current principal, symlink/path
resolution observations and real SHA-256 measurement are trusted inputs.
The model compares exact bytes and observed digests; it does not implement
cryptography, YAML parsing, filesystem or MCP transport. -/
namespace Plasma.Protocol

inductive Method
  | discover | ping | toolsList | toolsCall | resourcesList | templatesList | resourcesRead
  | eventsList | eventsPoll | eventsStream | skillsList | skillsGet
  deriving Repr, DecidableEq

inductive Feature | tools | resources | events | skills
  deriving Repr, DecidableEq, BEq

def bundle : Feature → List Method
  | .tools => [.toolsList,.toolsCall]
  | .resources => [.resourcesList,.templatesList,.resourcesRead]
  | .events => [.eventsList,.eventsPoll,.eventsStream]
  | .skills => [.skillsList,.skillsGet,.resourcesRead]

def features : List Feature := [.tools,.resources,.events,.skills]

structure Handler where
  method : Method
  working : Bool
  deriving Repr, DecidableEq, BEq
abbrev Registry := List Handler

structure Current where
  authenticated : Bool
  principal : PrincipalId
  epoch : Epoch
  allowedMethods : List Method
  allowedUris : List String
  deriving Repr, DecidableEq, BEq

def methodEntries (r : Registry) (m : Method) : List Handler :=
  r.filter (fun h => h.method == m)

/-- Exactly one working handler for the exact method. Duplicates fail closed;
partial/disabled registry entries never satisfy a required feature. -/
def ready (r : Registry) (m : Method) : Bool :=
  match methodEntries r m with
  | [h] => h.working
  | _ => false

def permitted (c : Current) (m : Method) : Bool :=
  c.authenticated && c.allowedMethods.contains m

def supported (r : Registry) (c : Current) (f : Feature) : Bool :=
  (bundle f).all (fun m => ready r m && permitted c m)

/-- Independent advertised-feature specification, not a call to supported. -/
def Complete (r : Registry) (c : Current) (f : Feature) : Prop :=
  ∀ m ∈ bundle f, ∃ h, methodEntries r m = [h] ∧ h.working = true ∧
    c.authenticated = true ∧ m ∈ c.allowedMethods

theorem ready_correct (r : Registry) (m : Method) : ready r m = true ↔
    ∃ h, methodEntries r m = [h] ∧ h.working = true := by
  unfold ready
  cases e : methodEntries r m with
  | nil => simp
  | cons h rest => cases rest <;> simp

theorem supported_correct (r : Registry) (c : Current) (f : Feature) :
    supported r c f = true ↔ Complete r c f := by
  simp only [supported,List.all_eq_true,Bool.and_eq_true,permitted,List.contains_iff_mem,Complete]
  constructor
  · intro h m hm
    rcases h m hm with ⟨hr,ha,hp⟩
    obtain ⟨entry,he,hw⟩ := (ready_correct r m).mp hr
    exact ⟨entry,he,hw,ha,hp⟩
  · intro h m hm
    obtain ⟨entry,he,hw,ha,hp⟩ := h m hm
    exact ⟨(ready_correct r m).mpr ⟨entry,he,hw⟩,ha,hp⟩

structure Discovery where
  principal : PrincipalId -- binding is private model state, not public wire field
  epoch : Epoch
  advertised : List Feature
  supportedVersions : List String
  privateCache : Bool
  ttlMs : Nat
  resultComplete : Bool
  deriving Repr, DecidableEq, BEq

def discover (r : Registry) (c : Current) : Option Discovery :=
  if ready r .discover && permitted c .discover then
    some ⟨c.principal,c.epoch,features.filter (supported r c),["2026-07-28"],true,0,true⟩
  else none

theorem discovery_sound {r c d f} (hd : discover r c = some d) (hf : f ∈ d.advertised) :
    Complete r c f := by
  unfold discover at hd
  split at hd
  · cases hd
    exact (supported_correct r c f).mp ((List.mem_filter.mp hf).2)
  · contradiction

theorem discovery_complete {r c d f} (hd : discover r c = some d) (hf : f ∈ features)
    (hc : Complete r c f) : f ∈ d.advertised := by
  unfold discover at hd
  split at hd
  · cases hd
    exact List.mem_filter.mpr ⟨hf,(supported_correct r c f).mpr hc⟩
  · contradiction

theorem discovery_private_immediate {r c d} (hd : discover r c = some d) :
    d.privateCache = true ∧ d.ttlMs = 0 ∧ d.resultComplete = true ∧
    d.supportedVersions = ["2026-07-28"] ∧ d.principal = c.principal ∧ d.epoch = c.epoch := by
  unfold discover at hd
  split at hd
  · cases hd; exact ⟨rfl,rfl,rfl,rfl,rfl,rfl⟩
  · contradiction

theorem unauthenticated_discovery {r c} (h : c.authenticated = false) : discover r c = none := by
  simp [discover,permitted,h]

def owningFeature : Method → Option Feature
  | .toolsList | .toolsCall => some .tools
  | .resourcesList | .templatesList => some .resources
  | .eventsList | .eventsPoll | .eventsStream => some .events
  | .skillsList | .skillsGet => some .skills
  | _ => none

/-- resources/read is shared by skills/resources and therefore allowed if
its own handler and permission exist; a skill get still requires the bundle. -/
def dispatch (r : Registry) (c : Current) (m : Method) : Bool :=
  ready r m && permitted c m &&
  (match owningFeature m with | none => true | some f => supported r c f)

theorem dispatch_requires_current {r c m} (h : dispatch r c m = true) :
    ready r m = true ∧ c.authenticated = true ∧ m ∈ c.allowedMethods := by
  simp only [dispatch,Bool.and_eq_true,permitted,List.contains_iff_mem] at h
  exact ⟨h.1.1,h.1.2.1,h.1.2.2⟩

theorem dispatch_bundle {r c m f} (h : dispatch r c m = true) (hf : owningFeature m = some f) :
    Complete r c f := by
  simp [dispatch,hf] at h
  exact (supported_correct r c f).mp h.2

theorem stale_catalog_never_grants {r c m} (_old : Discovery) (h : m ∉ c.allowedMethods) :
    dispatch r c m = false := by
  cases e : dispatch r c m with
  | false => rfl
  | true => exact False.elim (h (dispatch_requires_current e).2.2)

/-- First-party names only. Paths are normalized segment lists, not user
filesystem paths. The actual registered exact URI must equal the canonical
URI; resolver integrity is an explicit observed input. -/
inductive SkillName | board | tasks | events
  deriving Repr, DecidableEq

def skillName : SkillName → String
  | .board => "board"
  | .tasks => "board-tasks"
  | .events => "board-events"

def segmentValid (s : String) : Bool :=
  !s.isEmpty && s != "." && s != ".." &&
  s.toList.all (fun c => c.isAlphanum || c == '_' || c == '-' || c == '.')

def canonicalURI (name : SkillName) (segments : List String) : String :=
  "skill://" ++ skillName name ++ "/" ++ String.intercalate "/" segments

def digestValid (d : String) : Bool :=
  d.toList.take 7 == "sha256:".toList && d.toList.length == 71 &&
  (d.toList.drop 7).all (fun c => ('0' ≤ c && c ≤ '9') || ('a' ≤ c && c ≤ 'f'))

structure File where
  segments : List String
  uri : String
  digest : String -- declared manifest metadata
  size : Nat
  packagedBytes : List UInt8 -- immutable package observation
  actualBytes : List UInt8 -- observed read-back
  measuredDigest : String -- actual independent SHA-256 measurement
  safeResolved : Bool -- no symlink escape/ambiguous path/alias (trusted resolver observation)
  deriving Repr, DecidableEq, BEq

structure Entry where
  name : SkillName
  frontmatterName : String
  description : String
  uri : String
  files : List File
  deriving Repr, DecidableEq, BEq

structure PublicFile where
  uri : String
  digest : String
  size : Nat
  deriving Repr, DecidableEq, BEq

structure PublicEntry where
  name : SkillName
  frontmatterName : String
  description : String
  uri : String
  files : List PublicFile
  deriving Repr, DecidableEq, BEq

def publicFile (f : File) : PublicFile := ⟨f.uri,f.digest,f.size⟩
def publicEntry (e : Entry) : PublicEntry :=
  ⟨e.name,e.frontmatterName,e.description,e.uri,e.files.map publicFile⟩

def fileValid (c : Current) (name : SkillName) (f : File) : Bool :=
  f.safeResolved && !f.segments.isEmpty && f.segments.all segmentValid &&
  f.uri == canonicalURI name f.segments && c.allowedUris.contains f.uri &&
  digestValid f.digest && f.measuredDigest == f.digest && f.actualBytes == f.packagedBytes &&
  f.size == f.actualBytes.length

/-- Independent predicate specifying exact bytes, identity and authorization. -/
def ExactFile (c : Current) (name : SkillName) (f : File) : Prop :=
  f.safeResolved = true ∧ f.segments ≠ [] ∧
  (∀ p ∈ f.segments, segmentValid p = true) ∧ f.uri = canonicalURI name f.segments ∧
  f.uri ∈ c.allowedUris ∧ digestValid f.digest = true ∧ f.measuredDigest = f.digest ∧
  f.actualBytes = f.packagedBytes ∧ f.size = f.actualBytes.length

theorem file_valid_correct (c : Current) (name : SkillName) (f : File) :
    fileValid c name f = true ↔ ExactFile c name f := by
  simp [fileValid,ExactFile,Bool.and_eq_true,List.all_eq_true,List.contains_iff_mem,and_assoc]

def unique [BEq α] : List α → Bool
  | [] => true
  | a::rest => !rest.contains a && unique rest

def entryValid (c : Current) (e : Entry) : Bool :=
  e.frontmatterName == skillName e.name && !e.description.isEmpty &&
  e.uri == canonicalURI e.name ["SKILL.md"] &&
  unique (e.files.map (·.uri)) && (e.files.any (fun f => f.uri == e.uri)) &&
  e.files.all (fileValid c e.name)

def catalogUnique (es : List Entry) : Bool := unique (es.map (·.name)) &&
  unique (es.flatMap (fun e => e.files.map (·.uri)))

/-- Entire complete entries only. Ambiguity is a catalog integrity failure,
not an opportunity to pick the first matching byte source. -/
def visibleEntries (r : Registry) (c : Current) (es : List Entry) : List Entry :=
  if dispatch r c .skillsList && catalogUnique es then es.filter (entryValid c) else []

def skillsList (r : Registry) (c : Current) (es : List Entry) : List PublicEntry :=
  (visibleEntries r c es).map publicEntry

def skillsGet (r : Registry) (c : Current) (es : List Entry) (uri : String) : Option PublicEntry :=
  if dispatch r c .skillsGet then
    match (visibleEntries r c es).filter (fun e => e.uri == uri) with
    | [e] => some (publicEntry e)
    | _ => none
  else none

def readResource (r : Registry) (c : Current) (es : List Entry) (uri : String) : Option (List UInt8) :=
  if dispatch r c .resourcesRead then
    let found :=  (visibleEntries r c es).flatMap (fun e => e.files.filter (fun f => f.uri == uri))
    match found with
    | [f] => some f.actualBytes
    | _ => none
  else none

theorem visible_sound {r c es e} (h : e ∈ visibleEntries r c es) :
    e ∈ es ∧ entryValid c e = true ∧ dispatch r c .skillsList = true ∧ catalogUnique es = true := by
  unfold visibleEntries at h
  split at h
  · rename_i guard
    have g : dispatch r c .skillsList = true ∧ catalogUnique es = true := by simpa using guard
    exact ⟨(List.mem_filter.mp h).1,(List.mem_filter.mp h).2,g.1,g.2⟩
  · simp at h

theorem visible_file_exact {r c es e f} (h : e ∈ visibleEntries r c es) (hf : f ∈ e.files) :
    ExactFile c e.name f := by
  have hv := (visible_sound h).2.1
  simp only [entryValid,Bool.and_eq_true,List.all_eq_true] at hv
  exact (file_valid_correct c e.name f).mp (hv.2 f hf)

theorem listed_is_complete {r c es p} (h : p ∈ skillsList r c es) :
    ∃ e ∈ es, p = publicEntry e ∧ entryValid c e = true ∧
      ∀ f ∈ e.files, ExactFile c e.name f := by
  obtain ⟨e,he,eq⟩ := List.mem_map.mp h
  exact ⟨e,(visible_sound he).1,eq.symm,(visible_sound he).2.1,fun f hf => visible_file_exact he hf⟩

theorem got_is_listed {r c es uri p} (h : skillsGet r c es uri = some p) :
    p ∈ skillsList r c es ∧ p.uri = uri := by
  unfold skillsGet at h
  split at h
  · cases e : (visibleEntries r c es).filter (fun e => e.uri == uri) with
    | nil => simp [e] at h
    | cons hd rest =>
      cases rest with
      | nil =>
        simp [e] at h
        have mem : hd ∈ (visibleEntries r c es).filter (fun e => e.uri == uri) := by simp [e]
        have mf := List.mem_filter.mp mem
        subst p
        exact ⟨List.mem_map.mpr ⟨hd,mf.1,rfl⟩,by simpa [publicEntry] using mf.2⟩
      | cons x xs => simp [e] at h
  · contradiction

theorem read_exact {r c es uri bytes} (h : readResource r c es uri = some bytes) :
    dispatch r c .resourcesRead = true ∧ ∃ e ∈ es, ∃ f ∈ e.files,
      f.uri = uri ∧ bytes = f.packagedBytes ∧ ExactFile c e.name f := by
  unfold readResource at h
  split at h
  · rename_i guard
    cases e : (visibleEntries r c es).flatMap (fun e => e.files.filter (fun f => f.uri == uri)) with
    | nil => simp [e] at h
    | cons f rest =>
      cases rest with
      | nil =>
        simp [e] at h
        have mem : f ∈ (visibleEntries r c es).flatMap (fun e => e.files.filter (fun f => f.uri == uri)) := by simp [e]
        obtain ⟨entry,he,hf⟩ := List.mem_flatMap.mp mem
        have mf := List.mem_filter.mp hf
        have exactF := visible_file_exact he mf.1
        exact ⟨guard,entry,(visible_sound he).1,f,mf.1,by simpa using mf.2,h.symm.trans exactF.2.2.2.2.2.2.2.1,exactF⟩
      | cons x xs => simp [e] at h
  · contradiction


theorem unique_nodup [BEq α] [LawfulBEq α] (xs : List α) :
    unique xs = true ↔ xs.Nodup := by
  induction xs with
  | nil => simp [unique]
  | cons a rest ih => simp [unique,List.nodup_cons,ih,List.contains_iff_mem]

theorem flatMap_sublist {α β} {xs ys : List α} (h : List.Sublist xs ys) (f : α → List β) :
    List.Sublist (xs.flatMap f) (ys.flatMap f) := by
  induction h with
  | slnil => simp
  | cons a s ih => simpa [List.flatMap_cons] using ih.trans (List.sublist_append_right (f a) _)
  | cons₂ a s ih => simpa [List.flatMap_cons] using ih.append_left (f a)

theorem visible_sublist (r : Registry) (c : Current) (es : List Entry) :
    List.Sublist (visibleEntries r c es) es := by
  unfold visibleEntries
  split
  · exact List.filter_sublist
  · exact List.nil_sublist _

theorem matching_file_sublist (es : List Entry) (uri : String) :
    List.Sublist (es.flatMap (fun e => e.files.filter (fun f => f.uri == uri))) (es.flatMap (·.files)) := by
  induction es with
  | nil => simp
  | cons e rest ih =>
    simp only [List.flatMap_cons]
    exact List.Sublist.append List.filter_sublist ih

/-- A nonempty match list with a single allowed key and no duplicate keys
must be the exact original single object, not just an equal digest. -/
theorem unique_key_singleton {α β} {xs : List α} (key : α → β) {x : α}
    (nodup : (xs.map key).Nodup) (member : x ∈ xs)
    (same : ∀ y ∈ xs, key y = key x) : xs = [x] := by
  cases xs with
  | nil => simp at member
  | cons a rest =>
    cases rest with
    | nil =>
      have eq : x = a := by simpa using member
      rw [eq]
    | cons b tail =>
      have hn := (List.nodup_cons.mp (by simpa using nodup : (key a :: (b::tail).map key).Nodup)).1
      have eq : key a = key b := (same a (by simp)).trans (same b (by simp)).symm
      apply False.elim (hn (by simp [eq]))

theorem complete_method {r c f m} (h : Complete r c f) (hm : m ∈ bundle f) :
    ready r m = true ∧ permitted c m = true := by
  obtain ⟨entry,he,hw,ha,hauth⟩ := h m hm
  exact ⟨(ready_correct r m).mpr ⟨entry,he,hw⟩,by simp [permitted,ha,hauth]⟩

theorem list_enables_read_and_get {r c} (h : dispatch r c .skillsList = true) :
    dispatch r c .resourcesRead = true ∧ dispatch r c .skillsGet = true := by
  have complete := dispatch_bundle h (f := .skills) rfl
  have support := (supported_correct r c .skills).mpr complete
  have read := complete_method complete (m := .resourcesRead) (by decide)
  have get := complete_method complete (m := .skillsGet) (by decide)
  simp [dispatch,owningFeature,read.1,read.2,get.1,get.2,support]

theorem visible_readable {r c es e f} (h : e ∈ visibleEntries r c es) (hf : f ∈ e.files) :
    readResource r c es f.uri = some f.packagedBytes := by
  let matches' := (visibleEntries r c es).flatMap (fun e => e.files.filter (fun f' => f'.uri == f.uri))
  have hmem : f ∈ matches' := List.mem_flatMap.mpr ⟨e,h,List.mem_filter.mpr ⟨hf,by simp⟩⟩
  have hs : List.Sublist matches' (es.flatMap (·.files)) :=
    (matching_file_sublist (visibleEntries r c es) f.uri).trans (flatMap_sublist (visible_sublist r c es) (·.files))
  have hu := (visible_sound h).2.2.2
  simp only [catalogUnique,Bool.and_eq_true] at hu
  have allUnique : ((es.flatMap (·.files)).map (·.uri)).Nodup := by
    rw [List.map_flatMap]
    exact (unique_nodup _).mp hu.2
  have hmUnique := List.Nodup.sublist (hs.map (·.uri)) allUnique
  have eqMatches : matches' = [f] := unique_key_singleton (·.uri) hmUnique hmem (by
    intro y hy
    obtain ⟨ent,_,hm⟩ := List.mem_flatMap.mp hy
    exact eq_of_beq (List.mem_filter.mp hm).2)
  have hdispatch := (list_enables_read_and_get (visible_sound h).2.2.1).1
  have exactF := visible_file_exact h hf
  unfold readResource
  rw [if_pos hdispatch]
  change (match matches' with | [x] => some x.actualBytes | _ => none) = some f.packagedBytes
  rw [eqMatches]
  change some f.actualBytes = some f.packagedBytes
  rw [exactF.2.2.2.2.2.2.2.1]

theorem entry_uri_canonical {c e} (h : entryValid c e = true) :
    e.uri = canonicalURI e.name ["SKILL.md"] := by
  simp only [entryValid,Bool.and_eq_true,beq_iff_eq] at h
  exact h.1.1.1.2

theorem canonical_skill_root_injective {a b : SkillName}
    (h : canonicalURI a ["SKILL.md"] = canonicalURI b ["SKILL.md"]) : a = b := by
  cases a <;> cases b <;> first | rfl | contradiction

theorem listed_get_exact {r c es e} (h : e ∈ visibleEntries r c es) :
    skillsGet r c es e.uri = some (publicEntry e) := by
  let matches' := (visibleEntries r c es).filter (fun x => x.uri == e.uri)
  have hm : e ∈ matches' := List.mem_filter.mpr ⟨h,by simp⟩
  have hu := (visible_sound h).2.2.2
  simp only [catalogUnique,Bool.and_eq_true] at hu
  have allUnique := (unique_nodup _).mp hu.1
  have hs : List.Sublist matches' es := List.filter_sublist.trans (visible_sublist r c es)
  have hmUnique := List.Nodup.sublist (hs.map (·.name)) allUnique
  have eqMatches : matches' = [e] := unique_key_singleton (·.name) hmUnique hm (by
    intro y hy
    have mf := List.mem_filter.mp hy
    have heq : y.uri = e.uri := eq_of_beq mf.2
    exact canonical_skill_root_injective (by rw [← entry_uri_canonical (visible_sound mf.1).2.1,← entry_uri_canonical (visible_sound h).2.1,heq]))
  unfold skillsGet
  rw [if_pos (list_enables_read_and_get (visible_sound h).2.2.1).2]
  have meq : (visibleEntries r c es).filter (fun x => x.uri == e.uri) = [e] := eqMatches
  rw [meq]

theorem listed_roundtrip {r c es p} (h : p ∈ skillsList r c es) :
    skillsGet r c es p.uri = some p ∧ ∃ e ∈ es, p = publicEntry e ∧
      ∀ f ∈ e.files, readResource r c es f.uri = some f.packagedBytes := by
  obtain ⟨e,he,eq⟩ := List.mem_map.mp h
  subst p
  exact ⟨listed_get_exact he, e,(visible_sound he).1,rfl,fun _ hf => visible_readable he hf⟩


/-- Exact current C6 wire names; no unsupported extension aliases or
initialize-based compatibility fallback. -/
def methodName : Method → String
  | .discover => "server/discover" | .ping => "ping"
  | .toolsList => "tools/list" | .toolsCall => "tools/call"
  | .resourcesList => "resources/list" | .templatesList => "resources/templates/list"
  | .resourcesRead => "resources/read" | .eventsList => "events/list"
  | .eventsPoll => "events/poll" | .eventsStream => "events/stream"
  | .skillsList => "skills/list" | .skillsGet => "skills/get"

def methods : List Method := [.discover,.ping,.toolsList,.toolsCall,.resourcesList,.templatesList,
  .resourcesRead,.eventsList,.eventsPoll,.eventsStream,.skillsList,.skillsGet]

def parseMethod (name : String) : Option Method := methods.find? (fun m => methodName m == name)

theorem method_roundtrip (m : Method) : parseMethod (methodName m) = some m := by cases m <;> decide

theorem parsed_exact {name m} (h : parseMethod name = some m) : methodName m = name := by
  have found := List.find?_some h
  exact eq_of_beq found

inductive Call | accepted | permissionDenied | unknownMethod | invalidVersion | incompleteBundle
  deriving Repr, DecidableEq, BEq

def authorizeCall (r : Registry) (c : Current) (version name : String) : Call :=
  if !c.authenticated then .permissionDenied
  else if version != "2026-07-28" then .invalidVersion
  else match parseMethod name with
    | none => .unknownMethod
    | some m => if !ready r m then .unknownMethod
                else if !permitted c m then .permissionDenied
                else if dispatch r c m then .accepted else .incompleteBundle

theorem accepted_call_current {r c ver name} (h : authorizeCall r c ver name = .accepted) :
    ∃ m, methodName m = name ∧ dispatch r c m = true ∧ ver = "2026-07-28" := by
  unfold authorizeCall at h
  split at h
  · contradiction
  split at h
  · contradiction
  · rename_i hv
    have vv : ver = "2026-07-28" := by simpa using hv
    cases hp : parseMethod name with
    | none => simp [hp] at h
    | some m =>
      simp only [hp] at h
      split at h
      · contradiction
      split at h
      · contradiction
      split at h
      · rename_i hd
        exact ⟨m,parsed_exact hp,hd,vv⟩
      · contradiction

theorem unknown_exact_method {r c ver name} (auth : c.authenticated = true)
    (version : ver = "2026-07-28") (unknown : parseMethod name = none) :
    authorizeCall r c ver name = .unknownMethod := by simp [authorizeCall,auth,version,unknown]

/-- Wire projection intentionally excludes internal principal/epoch and any
unsupported optional flags. These two extension names are the actual C6 ids. -/
structure PublicDiscovery where
  tools : Bool
  resources : Bool
  extensions : List String
  supportedVersions : List String
  privateCache : Bool
  ttlMs : Nat
  resultComplete : Bool
  deriving Repr, DecidableEq, BEq

def publicDiscovery (d : Discovery) : PublicDiscovery :=
  ⟨d.advertised.contains .tools,d.advertised.contains .resources,
    (if d.advertised.contains .events then ["io.modelcontextprotocol/events"] else []) ++
    (if d.advertised.contains .skills then ["io.modelcontextprotocol/skills"] else []),
    d.supportedVersions,d.privateCache,d.ttlMs,d.resultComplete⟩

theorem extension_exact (d : Discovery) {x : String} (h : x ∈ (publicDiscovery d).extensions) :
    x = "io.modelcontextprotocol/events" ∨ x = "io.modelcontextprotocol/skills" := by
  simp [publicDiscovery] at h
  exact h.elim (fun a => .inl a.2) (fun b => .inr b.2)


theorem ready_exact_handler {r m} (h : ready r m = true) :
    ∃ entry ∈ r, entry.method = m ∧ entry.working = true ∧
      ∀ other ∈ r, other.method = m → other = entry := by
  obtain ⟨entry,he,hw⟩ := (ready_correct r m).mp h
  have hm : entry ∈ methodEntries r m := by simp [he]
  have em := List.mem_filter.mp hm
  refine ⟨entry,em.1,eq_of_beq em.2,hw,?_⟩
  intro other ho hmethod
  have op : other ∈ methodEntries r m := List.mem_filter.mpr ⟨ho,by simp [hmethod]⟩
  simpa [he] using op

theorem revoked_uri_no_read {r c es uri} (denied : uri ∉ c.allowedUris) :
    readResource r c es uri = none := by
  cases h : readResource r c es uri with
  | none => rfl
  | some bytes =>
    obtain ⟨_,entry,_,f,_,uriEq,_,exactF⟩ := read_exact h
    apply False.elim (denied (uriEq ▸ exactF.2.2.2.2.1))

theorem revoked_get_no_read {r c es uri} (denied : .skillsGet ∉ c.allowedMethods) :
    skillsGet r c es uri = none := by
  have h := stale_catalog_never_grants (r := r) (c := c) (m := .skillsGet)
    ⟨c.principal,c.epoch,[],[],true,0,true⟩ denied
  simp [skillsGet,h]

end Plasma.Protocol
