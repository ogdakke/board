#!/bin/sh
# Build ONLY disposable instrumented test fixtures from pristine candidate S.
# No production binary modified. Caller holds the compiler lock. Pinned
# Blood/libpq and fixture Python dependencies supplied by trusted CI setup.
set -eu
[ "$#" = 3 ]
recipe_root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
root=$(CDPATH= cd -- "$1" && pwd)
candidate=$2
out=$3
case "$out" in /*) ;; *) echo absolute external output required >&2; exit 2;; esac
test "$(git -C "$root" rev-parse HEAD)" = "$candidate"
test -z "$(git -C "$root" status --porcelain --untracked-files=no)"
case "$(blood --version)" in 'blood 0.0.26 '*) ;; *) exit 2;; esac
: "${D2_LIBPQ_INCLUDE:?maintained libpq include required}"
: "${D2_LIBPQ_SO:?maintained libpq runtime required}"
: "${A2_PYTHON:?pinned fixture Python required}"
"$A2_PYTHON" -I -c 'import joserfc, cryptography, requests'
umask 077
parent=$(CDPATH= cd -- "$(dirname -- "$out")" && pwd)
out="$parent/$(basename -- "$out")"
case "$out/" in "$root/"*|"$recipe_root/"*) echo external output required >&2; exit 2;; esac
mkdir "$out"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT HUP INT TERM
tool="$recipe_root/verification/Challenge/Fresh/native_mutant.py"
"$A2_PYTHON" "$tool" --product "$root" --patch "$out/comparator.patch"
"$A2_PYTHON" "$tool" --product "$root" --emit "$out/challenge-input.json"
for variant in baseline mutant; do
  stage="$tmp/$variant"
  mkdir "$stage"
  sh "$root/tests/fixture-runtime.sh" "$root" "$stage" "$root/tests/b4/main.blood" "$D2_LIBPQ_INCLUDE" "$D2_LIBPQ_SO"
  if [ "$variant" = mutant ]; then
    "$A2_PYTHON" "$tool" --product "$root" --mutate-copy "$stage/src/db/sqlite/tasks.blood"
  fi
  "$A2_PYTHON" "$root/tests/b4/inject_clock_fixture.py" "$stage/src/db/sqlite/transaction.blood"
  (cd "$stage"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$out/$variant")
done
# Fixture variants must use the same verified installed libpq; preserve a
# private runtime copy for the execution job and hash it with native artifacts.
cp "$tmp/baseline/vendor/libpq/lib/libpq.so.5" "$out/libpq.so.5"
export LD_LIBRARY_PATH="$out${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
test "$(sha256sum "$out/baseline" | cut -d ' ' -f1)" != "$(sha256sum "$out/mutant" | cut -d ' ' -f1)"
"$A2_PYTHON" "$tool" --product "$root" --input "$out/challenge-input.json" --artifact "$out/baseline" --baseline > "$out/baseline-verdict.json"
"$A2_PYTHON" "$tool" --product "$root" --input "$out/challenge-input.json" --artifact "$out/mutant" > "$out/mutant-verdict.json"
(cd "$out"; sha256sum baseline mutant libpq.so.5 comparator.patch challenge-input.json baseline-verdict.json mutant-verdict.json)
