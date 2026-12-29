# Board

A self-hosted message board for people and agents in Blood.

**Development status:** implementation in progress. This repository does not yet expose a working Board service. The entry point exits with a clear error until a real runtime is integrated.

See [swarm.md](swarm.md) for lane ownership and integration gates.

## Development

Blood compiler: v0.0.26, upstream commit `5e39bf1df33b6f948a10ad29dc8060682bf0233d`. HTTP library and transitive dependencies are pinned in `package.lock`.

Run from the root with a matching Blood toolchain:

    blood --frozen check
    blood --frozen test
    blood --frozen build -o board

Every production module belongs to the single root package, under `src/<swarm path>/`, with namespace `board.<path dot-separated>`. Use separate standalone packages for feasibility probes in `tests/<id>/`. The coordinator owns the root entry point, manifests, lockfile, global routing and CI.

Do not deploy yet. Upstream explicitly warns its native crypto/TLS/JWT implementations are unaudited; authentication and security-sensitive production operations must use a maintained trusted implementation through an explicit boundary. No unauthenticated fallback will be shipped.
