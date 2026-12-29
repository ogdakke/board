#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../.." && pwd)
export BLOOD_TOOLCHAIN=local PYTHONDONTWRITEBYTECODE=1
# A private, trusted-directory prefix is part of the install preflight test.
: "${A0_FIXTURE_ROOT:=$HOME}"
export A0_FIXTURE_ROOT
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work/src/auth/trust"
cp "$root/src/auth/trust/"* "$work/src/auth/trust/"
cp "$here/harness.blood" "$work/src/main.blood"
cp "$here/package.blood" "$work/package.blood"
cd "$work"
blood --db "$work/compiler-db" check --all-errors
blood --db "$work/compiler-db" lint
for profile in dev release; do
    if [ "$profile" = dev ]; then
        blood --db "$work/compiler-db" build --dev -o "$work/a0-$profile"
    else
        blood --db "$work/compiler-db" build -o "$work/a0-$profile"
    fi
    A0_NATIVE="$work/a0-$profile" python3 "$here/test_native.py" -v
done
