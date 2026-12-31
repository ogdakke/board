# OCI packaging from exact build artifacts

This is O1's private container packaging input for the fresh build job. It
does not rebuild Blood or the frontend. The Linux amd64 executable and
maintained libpq are restored from the independently authenticated root
bundle by tests/coordinator/root_artifact.py. Exact browser static files are
verified against the independently authenticated browser-build-fragment and
extracted without traversal, symlinks, directory escapes or a rebuild.
Only those files, explicit provider source, checked wheel locks and the
container packaging files enter the build context. No runtime secrets,
live database, user records, deploy environment or private credentials.

The base is pinned Debian trixie-slim. Wheel locks are copied from the
reviewed production packaging, checked to match the exact repository's
provider requirement pins, installed with hashes, binary wheels only and
no dependency resolution. Runtime packages are maintained Debian packages
and the actual package inventory is included in the image; their exact
versions are bound by the OCI layer digests rather than a claim of
byte-identical reproducibility across different apt runs. The exact native
libpq shared library from the root artifact is copied into /opt/board/lib;
ldd and PQlibVersion verify it is selected. User/group 10001, root-owned
immutable code/helpers/static files, private /var/lib/plasma data directory.
The in-image and independent host-side readback verify actual installed
bytes, browser tree, provider imports and non-root readability.

## Same-run producer

The coordinator authenticates the direct needs job/artifact IDs and digests
against GitHub provider metadata before invoking this exact main checkout.
The root-bundle SHA and browser fragment SHA must come from the trusted
producer outputs, not the downloaded files' self-reported contents.

    python3 verification/fresh/oci_producer.py \
      --checkout "$GITHUB_WORKSPACE" --candidate "$GITHUB_SHA" \
      --native-bundle "$RUNNER_TEMP/root-download/root-bundle.tar" \
      --native-bundle-sha256 "$TRUSTED_ROOT_BUNDLE_SHA" \
      --browser-fragment "$RUNNER_TEMP/browser-download/browser-products.json" \
      --browser-fragment-sha256 "$TRUSTED_BROWSER_FRAGMENT_SHA" \
      --browser-archive "$RUNNER_TEMP/browser-download/web.tar" \
      --out "$RUNNER_TEMP/oci-products"

Runs only in the exact main CI context, using producer_common.context. It
emits actual plasma.oci.tar and oci-products.json fragment. Build uses unique
temporary local image tag, explicit linux/amd64, no push. Requires Docker
with OCI-layout-capable image save (Docker 29 containerd image store is
observed working). If Docker only provides legacy archive without OCI
index, fail rather than manufacture a replacement manifest. The producer
checks actual OCI config/manifest/all layer digests via gate.verify_oci,
checks legacy Docker load manifest refers to the same config/layers and
only its exact unique tag, removes only its own tag, reimports actual
archive, verifies actual non-root runtime/provider imports and independent
Docker copy of executable, libpq and all browser static bytes. The local
engine can cache layers, so this is not the independent fresh-daemon
docker-clean-install QA case. The latter must independently use the
same verified OCI archive on clean runner, real native service and
disposable provider/state with health/restart verification.

Independent coordinator verifies source job and immutable artifact metadata,
then calls oci_producer.verify_fragment(fragment,archive,expected_context,
native_sha,libpq_sha,browser_archive), which binds OCI config labels and
selected digest to actual independently verified native/libpq/browser tree.
Do not infer trusted origin from a manifest itself or from this local proof.

## Actual pre-integration diagnosis (historical mixed source, not same-S)

The genuine production-like historical image export, Docker29.1.3, contained
oci-layout/index.json/manifest.json and complete referenced blobs, verified
by gate.verify_oci. Archive SHA256
ce7d7beb59aec72ae62b7c240ac71d7d4e0385256b903800ef959579b6a333bf,
manifest SHA256 9ce0956324828202dd610b3b1adfa5a3982679e37c5bd177d22dbb2874a0100f.

The new packaging() path ran on actual historical native executable
(source 8586ff410ad4916a33a089e6ca97ba8ed232bbc8, SHA256
4078a12713890a0ba73f49bd2b6f5efb6c112bca2eb9425ed219b2be228dffee),
actual libpq17.12 SHA256
12d76c9f131d8857e4c465300a1a1bc08307a9d4b580d2c0c1cbc7cf21e66135,
actual historical static tree (source a587b4f5d7b399e905b163d3842ce8da0c849eca,
442 files, 13,771,459 bytes, treeSHA256
ca4aafaedf330ba943bed57d4882e8b2f4ae566fc219a39ce1a7dca853a57c4c)
and provider source 335a0316325eac205f75e0652e62ebcbfdf85b1a. Actual
hash-locked wheels installed and provider imports verified. Fresh new
container image built, actual OCI archive exported and verified, unique
tag removed and actual load verified, independently copied installed
native and static bytes match, actual non-root runtime checks passed,
temporary image tag/container removed. Archive 113,227,264 bytes, SHA256
77ecc4d8fab8e9212a96350ae948bb09dcb9fbbeb2ae0d9a7eba55b7edc7f8c0,
selected manifest
99f246de4b2b1d6926d49d3ec22331336aedc431c1a8d60610cf04c83de773b0.
Build log SHA256
1764665719aaef00a946d4d12ca55caa0097eb5d5898b0b6149848351ff7c3bc.
Final independent relation helper tested actual diagnostic archive and
wrong native digest rejection, log SHA256
7137d60607e0ef122e08fbad1f3c75eb3ccb09046f6a03b3e220652460d4767b.

    python3 verification/tests/fresh/test_oci_producer.py

Five boundary tests pass: deterministic static extraction, unsafe tar
path/duplicate/symlink/ambiguous root, exact OCI/legacy identity and
mismatched tag/layers/label denial, fragment binding independent native,
libpq and web tree/run context, file symlink refusal. These are synthetic
negative boundary checks, not actual image construction evidence. Final
log SHA256 dae585942b4c957c36c01e83843575a0c1154a28de763015f64d728fe8e3a7c7.
Actual packaging diagnostic is separate and explicitly not current main,
same-run fresh-build or clean-daemon Docker QA evidence. No deployed
services/containers/volumes changed and no user content or credential
copied. No OCI archive published.

## Independent real Docker clean-install QA runner

After trusted same-run OCI build artifact download, execute the actual
archived image on a separate clean runner (no existing tag), against only
new disposable SQLite/local data, a signed synthetic Google transport
fixture in an independent provider volume, and an isolated internal
network without host port or external provider routes. Source code:

    python3 verification/fresh/oci_clean_install.py \
      --checkout "$GITHUB_WORKSPACE" --candidate "$GITHUB_SHA" \
      --archive "$RUNNER_TEMP/oci-products/plasma.oci.tar" \
      --archive-sha256 "$TRUSTED_OCI_ARCHIVE_SHA" \
      --image-digest "$TRUSTED_OCI_MANIFEST_SHA" \
      --native-sha256 "$TRUSTED_BOARD_SHA" \
      --libpq-sha256 "$TRUSTED_LIBPQ_SHA" --libpq-version "$TRUSTED_LIBPQ_VERSION" \
      --browser-archive "$RUNNER_TEMP/browser-products/web.tar" \
      --browser-sha256 "$TRUSTED_BROWSER_SHA" \
      --out "$RUNNER_TEMP/docker-clean-install"

The caller obtains all hashes from independently authenticated direct needs/
build artifact evidence; this script checks exact main CI context,
archive/config/digest/native/browser linkage, refuses an already existing
tag, loads actual OCI archive, independently checks installed bytes as
non-root, seeds fresh isolated volumes, migrates native SQLite, issues
synthetic bootstrap proof, starts actual image with default non-root
entrypoint, requires native /health/ready and actual static sign-in asset,
signed synthetic owner login, thread/reply/task completion and unauthenticated
denial. Orderly stop/start the same container, readiness and persisted
session/thread/reply/completed task. Exact uniquely labeled fixture
containers/network/volumes and temporary loaded tag removed even on
failure. No external OAuth, S3, production credentials or real user records;
test validates signed synthetic transport using packaged actual A1/JWT
helper and maintained libraries. This is native Docker QA, not real live
Google or real browser interoperability. The only output log is categorical
docker-clean-install.log. Coordinator authenticates QA job artifact and
binds required docker-clean-install case to the actual container-oci
artifact SHA, not a local fixture verdict.

Actual independent source harness ran against the historical diagnostic
OCI archive above (not current main, no same-S certification). Fresh
empty named data/provider/client volumes, actual native SQLite/local
health ready; signed synthetic owner session, actual HTTP static asset,
channel/thread/reply/completed task and unauthorized denial; after
orderly stop/start, native health and persisted signed session, thread,
reply and completed task passed. Exact fixture resources removed; a
separate post-cleanup label query found no clean-install container,
network or volume. Existing production image references untouched.
Actual categorical log SHA256
cceff92e6463f4fedf348f2d476abf0763210d748adc50534f471a920b87e536;
console log SHA256
8810d009b598bc97504ac6bfb003cd8d3d713fd47d44578807191db50a603f70.
On local diagnostic Docker engine layers may be cached; only new exact
tag import and new runtime volumes are observed. Required fresh CI
clean-daemon QA is not claimed until actual trusted same-run execution.

The default Dockerfile target contains the headless service. Use `--target with-web` and supply the reviewed static tree to package the UI. Both images run `/usr/local/bin/plasma`.
