# Private synthetic verification runner — v2 trust architecture

**Private synthetic verification trust architecture.** The owner approved
the specific private repository `ogdakke/plasma-verification` for synthetic
verification evidence only. Public Plasma product source remains
`ogdakke/plasma`. Do not upload any raw capture, private database, helper
transcript, or user/production content to a public Actions artifact.
The source remains free of actual private raw captures, credentials and release verdicts.

## Two separate immutable identities

- S: exact public Plasma main commit selected once by a trusted resolver
  job. Product, verification, source checkout, trace headers and model/
  contract/toolchain pins all refer to S. Each source checkout is pristine
  and `origin` must be the canonical public Plasma repository. Final gate
  requires public origin/main still equals S.
- P: exact private runner repository workflow commit that triggered the
  actual job. GitHub Actions `GITHUB_SHA`/workflow SHA and artifact
  provider `workflow_run.head_sha` refer to P, **never** S. The workflow
  is reviewed in the owner-approved private repository.

Public v1 trusted inputs and manifests remain exactly unchanged. A
private v2 trusted input must have the following additional fields:
```json
{
  "schemaVersion": 2,
  "candidate": "<public S>",
  "repository": "ogdakke/plasma",
  "runnerRepository": "ogdakke/plasma-verification",
  "runnerRepositoryId": 12345678,
  "runnerSha": "<private P>",
  "runnerWorkflowPath": ".github/workflows/plasma-verification.yml",
  "fixtureScope": "synthetic-only",
  "runId": 1234,
  "runAttempt": 1,
  "artifacts": {}
}
```
The numeric ID above is an illustrative placeholder, not a configured
repository. The private repo owner/manager must verify actual visibility,
identity and access using authenticated GitHub metadata first, then set
the actual approved numeric ID in the private repository's Actions
configuration variable `PLASMA_PRIVATE_REPO_ID`. Never derive the approved
ID merely from the workflow's unverified claim or accept a same-named
replacement repository. No token, SSH key or user credentials are needed
in chat or source.

Private v2 producer manifests keep all existing v1 common keys except
schemaVersion=2 and add the exact five runner/scope fields from that trust
context. Existing JSONL trace/witness versions are unchanged; their
source SHA is actual S. Historical public artifacts cannot be renamed,
retagged, or mixed into a v2 candidate. The artifact name is
`plasma-private-fresh-<slot>-<S>-<runId>-<runAttempt>`. Direct needs
outputs still bind independent exact job name, artifact ID, archive
SHA256 and manifest SHA256. A trace cannot attest to its own origin.

## Required actual private preflight

The private runner gate rejects absent or wrong repo ID, missing explicit
synthetic scope, any other repository/visibility (including internal),
public runner, fork/archived/disabled repo, wrong owner, missing API
access, wrong event/ref, wrong workflow path or workflow SHA, candidate
S=P, wrong attempt/job, artifact head P mismatch, artifact
repository/head-repository ID mismatch, digest mismatch, expired artifact,
or mixed v1/v2 metadata. The private gate only admits explicit
`workflow_dispatch` at private main. A signed-in UI or a user assertion
of privacy is not sufficient. Current provider API data must actually
say private=true and visibility=private for the explicitly approved ID,
and authenticate the actual run/job/artifact metadata. The GITHUB_TOKEN
stays in metadata/preflight process env, never in test subprocesses.

Each actual producer job must preflight immediately before generating
any allowed raw synthetic capture and recheck immediately before the
artifact upload. Run the preflight once more at final join; the gate
also rechecks the private repo identity/visibility on each artifact
verification. Use a short retention (one day) and keep the repository
private; no preflight can atomically prevent a future owner visibility
change or revoke a downloaded copy. Synthetic-only data is still
mandatory even if visibility is confirmed.

`private_context.py` has the explicit private runner helper and safe
subprocess environment. The included `private_workflow.example.yml` runs the **private partial producer workflow** for the approved private repo. It uploads normal build products, proof audit and bounded synthetic challenge/QA summaries, not raw capture histories or fixture databases. Only install it after the actual
repo visibility/access and ID have been independently confirmed. Copy
to the exact private workflow path above. This example resolves public
main S once from its canonical HTTPS Git origin, checks out only that
S, and validates actual private workflow P. It must fail if the required
v2 implementation is absent from public S. The separate checked-out source and runner are independently validated. A preflight pass is not a full release pass.

## Producer migration (remaining work, no fake retag)

The genuine public build/proof/product/native challenge producer code
and F0/UI/B4 capture handlers remain in the public source checkout.
Native, proof, browser-static, OCI, challenge and provider QA wrappers explicitly support v2 while preserving v1. They must never be tricked by overwriting GITHUB_REPOSITORY/GITHUB_SHA. Remaining capture and replay producers must explicitly use `private_context.context` for v2, retain candidate S in every raw record, and derive actual manifest fields from the independently preflighted runner context. Configure actual disposable
fixture setup only: SQLite, disposable TLS/SCRAM PostgreSQL, actual
disposable S3, signed *synthetic* local Google transport, fixture CLI/MCP/
browser actions. No real user banking, credentials, personal content,
real production Google session, live production database or bucket is
permitted in this private evidence repo. A required live Google test
needs separately authorized test infrastructure and only permitted safe
categorical results; absence remains blocked.

Keep independent build/proof/product/F12/F13/F14/replay/challenge
jobs and trusted direct needs outputs. The raw synthetic captures and
exact replay witnesses may only become private artifacts after actual
preflight, with source and runner SHA pins and strict artifact names.
The final v2 gate authenticates each actual producer job and private
artifact against P/run/attempt/repository ID, checks all raw observations/
witnesses against S, and confirms public S still equals main. Reuse
immutable actual artifacts; do not copy public prior-run fixture results
or invent missing artifacts. Full producer coverage and coordinator
sign-offs remain outstanding. No deployment/publication.

## Tests

`tests/fresh/test_private_context.py` exercises the versioned private
trust boundary with wholly synthetic metadata and fixtures, including a
complete synthetic v2 join, wrong visibility/repo ID/runner head/source/
attempt/artifact identity, missing approved ID, public manifest/name
rejection, and no secret subprocess env. Synthetic successes only
validate the fail-closed gate mechanics. All existing public v1 gate
tests still run. A real private repoworkflow must be created and checked
before this lane can generate/upload raw synthetic evidence.
