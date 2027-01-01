#!/bin/sh
# Native repository, no fake DB. All writes are in a disposable private directory.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../.." && pwd)
case "$(blood --version)" in 'blood 0.0.28 '*) ;; *) echo 'Blood 0.0.28 required' >&2; exit 2 ;; esac
umask 077
export BLOOD_TOOLCHAIN=local
export BLOOD_JOBS="${BLOOD_JOBS:-1}"
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$out/src/auth" "$out/src/db"
cp -R "$root/src/auth/profile" "$out/src/auth/"
cp "$here/package.blood" "$here/package.lock" "$out/"
cp "$here/main.blood" "$here/auth_atomic.blood" "$out/src/"
cp -R "$root/src/db/sqlite" "$out/src/db/"
cp -R "$root/src/db/searchnorm" "$out/src/db/"
cd "$out"
blood pkg fetch
blood --frozen check
blood --frozen build --dev -o "$out/d1"
blood --frozen build plasma.d1_auth_probe.main --dev -o "$out/d1-auth"
"$out/d1-auth" "$out/auth-atomic.db"
python3 "$here/native_race.py" "$out/d1" "$out"
