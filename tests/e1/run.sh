#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../.." && pwd)
case "$(blood --version)" in 'blood 0.0.26 '*) ;; *) echo 'Blood 0.0.26 required' >&2; exit 2 ;; esac
umask 077
export BLOOD_TOOLCHAIN=local
export BLOOD_JOBS=1
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
mkdir -p "$out/src/auth" "$out/src/db" "$out/src/events"
cp "$here/package.blood" "$here/package.lock" "$out/"
cp "$here/main.blood" "$out/src/"
# Inbox delivery checks the recipient against live agent grants.
cp -R "$root/src/auth/google" "$root/src/auth/accounts" "$root/src/auth/policy" "$root/src/auth/profile" "$root/src/auth/trust" "$root/src/auth/agents" "$out/src/auth/"
cp -R "$root/src/workspaces" "$out/src/"
cp -R "$root/src/db/sqlite" "$out/src/db/"
cp -R "$root/src/watchers" "$root/src/schedules" "$out/src/"
cp -R "$root/src/db/searchnorm" "$out/src/db/"
cp -R "$root/src/events/log" "$out/src/events/"
cd "$out"
blood pkg fetch
blood --frozen check
blood --frozen build --dev --opt 0 --lto off -o "$out/e1"
python3 "$here/native_race.py" "$out/e1" "$out/board.db"
