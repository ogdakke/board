import Spec.Protocol

set_option maxRecDepth 8192
set_option maxHeartbeats 4000000

namespace Plasma.Protocol.Examples

def registry : Registry := methods.map fun m => ⟨m,true⟩
def uri : String := "skill://board/SKILL.md"
def binaryURI : String := "skill://board/example.bin"
def current : Current := ⟨true,11,4,methods,[uri,binaryURI]⟩
def rootFile : File := ⟨["SKILL.md"],uri,"sha256:4bf5122f344554c53bde2ebb8cd2b7e3d1600ad631c385a5d7cce23c7785459a",1,[1],[1],"sha256:4bf5122f344554c53bde2ebb8cd2b7e3d1600ad631c385a5d7cce23c7785459a",true⟩
def binFile : File := ⟨["example.bin"],binaryURI,"sha256:b413f47d13ee2fe6c845b2ee141af81de858df4ec549a58b7970bb96645bc8d2",2,[0,1],[0,1],"sha256:b413f47d13ee2fe6c845b2ee141af81de858df4ec549a58b7970bb96645bc8d2",true⟩
def entry : Entry := ⟨.board,"board","Synthetic F8 example",uri,[rootFile,binFile]⟩
def catalog : List Entry := [entry]

def missing (m : Method) : Registry := registry.filter (fun h => h.method != m)
def forbidden (m : Method) : Current := {current with allowedMethods := current.allowedMethods.filter (· != m)}
def withoutBinary : Current := {current with epoch := 5, allowedUris := [uri]}
def unauth : Current := {current with authenticated := false}
def damaged (f : File) : List Entry := [{entry with files := [rootFile,f]}]

def discovered := discover registry current

theorem full_bundle : discovered.map (·.advertised) = some features := by decide

theorem full_exact_extensions : discovered.map (fun d => (publicDiscovery d).extensions) =
    some ["io.modelcontextprotocol/events","io.modelcontextprotocol/skills"] := by decide

theorem no_discovery_when_unauthenticated : discover registry unauth = none := by decide

theorem no_discovery_without_handler : discover (missing .discover) current = none := by decide

theorem missing_event_stream_no_events : supported (missing .eventsStream) current .events = false := by decide

theorem missing_event_poll_no_events : supported (missing .eventsPoll) current .events = false := by decide

theorem missing_event_list_no_events : supported (missing .eventsList) current .events = false := by decide

theorem missing_shared_read_no_skills : supported (missing .resourcesRead) current .skills = false := by decide

theorem missing_skill_get_no_skills : supported (missing .skillsGet) current .skills = false := by decide

theorem missing_skill_list_no_skills : supported (missing .skillsList) current .skills = false := by decide

theorem denied_stream_no_events : supported registry (forbidden .eventsStream) .events = false := by decide

theorem denied_binary_method_no_skills : supported registry (forbidden .resourcesRead) .skills = false := by decide

theorem duplicated_method_no_events : supported (registry ++ [⟨.eventsPoll,true⟩]) current .events = false := by decide

theorem disabled_method_no_events : supported (missing .eventsStream ++ [⟨.eventsStream,false⟩]) current .events = false := by decide

theorem missing_call_no_tools : supported (missing .toolsCall) current .tools = false := by decide

theorem missing_resource_template_no_resources : supported (missing .templatesList) current .resources = false := by decide

theorem unregistered_extension_no_fallback : authorizeCall registry current "2026-07-28" "webhooks/subscribe" = .unknownMethod := by decide

theorem unsupported_tasks_no_fallback : authorizeCall registry current "2026-07-28" "tasks/list" = .unknownMethod := by decide

theorem no_legacy_initialize : authorizeCall registry current "2025-11-25" "initialize" = .invalidVersion := by decide

theorem no_method_alias : authorizeCall registry current "2026-07-28" "skills/Get" = .unknownMethod := by decide

theorem partial_bundle_dispatch_denied : authorizeCall (missing .eventsPoll) current "2026-07-28" "events/list" = .incompleteBundle := by decide

theorem stale_discovery_does_not_authorize : discovered.isSome = true ∧
    authorizeCall registry (forbidden .eventsPoll) "2026-07-28" "events/poll" = .permissionDenied := by decide

theorem listed_exact : skillsList registry current catalog = [publicEntry entry] := by decide

theorem get_matches_list : skillsGet registry current catalog uri = some (publicEntry entry) := by decide

theorem exact_binary : readResource registry current catalog binaryURI = some [0,1] := by decide

theorem exact_root : readResource registry current catalog uri = some [1] := by decide

theorem no_unknown_resource : readResource registry current catalog "skill://board/unlisted.txt" = none := by decide

theorem no_unknown_skill : skillsGet registry current catalog "skill://board-events/SKILL.md" = none := by decide

theorem whole_entry_filtered_after_revocation : skillsList registry withoutBinary catalog = [] ∧
    skillsGet registry withoutBinary catalog uri = none ∧ readResource registry withoutBinary catalog binaryURI = none := by decide

theorem no_escape : skillsList registry current (damaged {binFile with safeResolved := false}) = [] := by decide

theorem no_traversal : skillsList registry current (damaged {binFile with segments := ["..","example.bin"]}) = [] := by decide

theorem no_segment_alias : skillsList registry current (damaged {binFile with segments := ["a/example.bin"]}) = [] := by decide

theorem no_uri_alias : skillsList registry current (damaged {binFile with uri := "skill://board/%65xample.bin"}) = [] := by decide

theorem no_wrong_digest : skillsList registry current (damaged {binFile with measuredDigest := rootFile.digest}) = [] := by decide

theorem no_uppercase_digest : skillsList registry current (damaged {binFile with digest := "SHA256:" ++ binFile.digest}) = [] := by decide

theorem no_wrong_size : skillsList registry current (damaged {binFile with size := 3}) = [] := by decide

theorem digest_alone_not_enough : skillsList registry current (damaged {binFile with actualBytes := [1,0]}) = [] := by decide

theorem no_duplicate_file : skillsList registry current [ {entry with files := [rootFile,binFile,binFile]} ] = [] := by decide

theorem no_duplicate_entry : skillsList registry current [entry,entry] = [] := by decide

theorem no_missing_root : skillsList registry current [ {entry with files := [binFile]} ] = [] := by decide

theorem no_wrong_frontmatter : skillsList registry current [ {entry with frontmatterName := "board-events"} ] = [] := by decide

theorem no_empty_description : skillsList registry current [ {entry with description := ""} ] = [] := by decide

theorem no_dynamic_unknown_package : skillsGet registry current catalog "skill://other/SKILL.md" = none := by decide

theorem exact_manifest_roundtrip : skillsGet registry current catalog uri = some (publicEntry entry) ∧
    ∃ e ∈ catalog, publicEntry entry = publicEntry e ∧ ∀ f ∈ e.files,
      readResource registry current catalog f.uri = some f.packagedBytes :=
  listed_roundtrip (p := publicEntry entry) (by rw [listed_exact]; simp)

end Plasma.Protocol.Examples
