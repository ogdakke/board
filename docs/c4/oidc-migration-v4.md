# OIDC identity migration (schema v4)

The external identity key remains the **verified issuer and subject**, not the
provider nickname, subject alone, or email. The provider field may now store
an instance-configured OIDC provider ID (1–40 characters), rather than only
`google`. An accepted database value does not enable a login provider or grant
membership. Configuration and verified login handle those decisions.

The migration preserves every existing identity and its linked user. SQLite
copies the rows into a table with the new constraint and swaps tables within
the D3 migration transaction. PostgreSQL replaces only the provider constraint.
The v1–3 scripts, markers and catalog fingerprints do not change. Use the
normal migration command, not manual DDL.

| Driver | v4 script checksum | Cumulative catalog fingerprint |
| --- | --- | --- |
| SQLite | `d4a43679f3d0477e2e068cc887c510e6b286f987560b685f789ea4d75572b02c` | `5140ee3d6d932dd3fc329a0c9c04a8068e108675ea41bd56a4a90117c0d79806` |
| PostgreSQL 18 | `70d548b3f5e397f6ea92fd84f16383a453905d1c0dc025d3d72cd09ff88706a0` | `bd8bb749b6f37eebbedc11469d2f6d9c517a8cfd5aeae511c52439f8af812ffb` |

The D3 native upgrade fixtures exercise preservation of a Google link, separate
identities for identical subjects at different issuers, duplicate-key and
foreign-key rejection, provider length, downgrade rejection and idempotent
reopen. All data used for those checks is synthetic.
