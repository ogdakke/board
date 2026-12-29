#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
producer=${1:?immutable product checkout}
out=${2:?absolute output path}
variant=${3:-actual}
case "$out" in /*) ;; *) echo absolute output required >&2; exit 2;; esac
case "$(blood --version)" in 'blood 0.0.26 '*) ;; *) exit 2;; esac
umask 077
temp=$(mktemp -d)
trap 'rm -rf -- "$temp"' EXIT HUP INT TERM
mkdir -p "$temp/src/db"
cp "$here"/package.blood "$here"/package.lock "$temp/"
cp "$here/probe.blood" "$temp/src/main.blood"
cp -R "$producer/src/db/sqlite" "$producer/src/db/migrate" "$temp/src/db/"
if [ "$variant" = mutant ]; then
 python3 - "$temp/src/db/sqlite/tasks.blood" <<'PY'
import sys,pathlib
p=pathlib.Path(sys.argv[1]);s=p.read_text()
start=s.index('pub fn finish_claim('); end=s.index('\npub fn expire_claim',start)
section=s[start:end];assert section.count('claim_until_ms>$now')==1
p.write_text(s[:start]+section.replace('claim_until_ms>$now','claim_until_ms>=$now')+s[end:])
PY
elif [ "$variant" != actual ];then exit 2;fi
(cd "$temp"; blood pkg fetch; blood --frozen check --all-errors; blood --frozen build --dev --opt 0 --lto off -o "$out")
