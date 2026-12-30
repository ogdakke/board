#!/bin/sh
# Small native standalone pure model. No product, DB, server, event runtime,
# credentials, restart or scheduler is built or started here.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
case "$(blood --version)" in 'blood 0.0.26 '*) ;; *) echo 'Blood 0.0.26 required' >&2; exit 2 ;; esac
export BLOOD_TOOLCHAIN=local BLOOD_JOBS=1
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$out/src/inbox"
cp "$ROOT/src/inbox/ledger.blood" "$ROOT/src/inbox/following.blood" "$out/src/inbox/"
cp "$ROOT/tests/inbox/model_main.blood" "$out/src/main.blood"
cat > "$out/package.blood" <<'MANIFEST'
Package {
    name: "inbox_model_fixture"
    src: "src"
    entry: "fixture.main"
    toolchain: "0.0.26"
}
MANIFEST
cd "$out"
blood --frozen check --all-errors
blood --frozen build --dev --opt 0 --lto off -o "$out/model"
"$out/model" < "$ROOT/tests/inbox/vectors.json"
