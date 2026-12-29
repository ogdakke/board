# Q1: actual disposable C2 acceptance

The two previously skipped HTTP cases are mandatory in the native/release
job when invoked through `live_native.py`. Ordinary contract fixture tests
remain separate and do not claim live product success.

```sh
python3 -m venv "$RUNNER_TEMP/service-auth"
"$RUNNER_TEMP/service-auth/bin/pip" install -r src/auth/google/requirements.txt
mkdir -m 700 "$RUNNER_TEMP/c2-live"
python3 tests/c2/live_native.py "$RUNNER_TEMP/plasma" \
  "$RUNNER_TEMP/service-auth" "$(git rev-parse HEAD)" "$RUNNER_TEMP/c2-live"
```

Use the exact built root executable, not an adapter. The runner uses a
fresh loopback SQLite/local service with real native migration and bootstrap,
real signed A2 Google transport fixture (no actual network/account), a
separate invited member, two genuine session cookies with CSRF, a private
throwaway fixture file and fail-on-nonzero/fail-on-skip execution. The only
proofs and credentials involved are generated for this disposable fixture;
none are printed, persisted as release evidence or shared with production.
The existing optional upstream Bearer mode is preserved but cannot satisfy
the required native run; `BOARD_C2_REQUIRE_LIVE=1` without the native fixture
fails before tests execute.

## Recovery evidence (not final RELEASE SHA signoff)

- Native candidate source (recovered local): `2505abfb3b81e35e844da2c2c82b648ef3db6a84`.
- Actual root listener SHA-256: `8e4bee38b9e8c28e70dc3497e96d5b9c74ce0f5cb19f11123f71eacf3c00968a`.
- Scope: actual HTTP listener, SQLite/local, synthetic signed OIDC owner and
  independent invited member. Release candidate must rerun at its own exact
  source/binary hash; this test is not a release signoff or proof of PG/S3.
- Two runs passed, each **2/2 tests, zero skipped**. Additional assertions in
  the second run verify other actor's idempotent key lookup denied, and the
  returned tombstone's exact ID/reply ancestry with text/reactions/labels/
  links/attachments cleared. Ordinary C2 contract suite **6/6**, zero skips.
  Required native mode without fixture correctly failed (0 pass, 1 fail,
  0 skips).
- Coverage: same-key retry/payload conflict; cross-actor key isolation;
  simultaneous reply and edit CAS; actual nested parent identity; idempotent
  reaction/version and revision distinctions; deletion/tombstone; two
  independently authenticated actors racing claim with exact epoch issuance;
  no claim token on GET; release/reclaim fences stale holder; completing
  prerequisite transitions dependent to ready.
- Not claimed: wall-clock exact-expiry history, event replay, labeling,
  inbox, attachment, search, restricted-channel and cross-workspace
  acceptance, PostgreSQL, S3, or product MCP authentication. Other Q1/Q2–Q6
  product acceptance lanes must cover applicable gates explicitly, and
  unsupported routes must remain unadvertised rather than counted as passed.
