#!/bin/sh
# Build only into a NEW absolute bundle. Operator supplies a separately
# verified official Node binary and its trusted SHA-256 (no credential).
set -eu
if [ "$#" -ne 3 ]; then echo 'Usage: install.sh NEW_ABSOLUTE_BUNDLE NODE_BINARY NODE_SHA256' >&2; exit 64; fi
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
dest=$1; node=$2; expected=$3
case "$dest" in /*) ;; *) echo 'Absolute install target required' >&2; exit 64;; esac
case "$node" in /*) ;; *) echo 'Absolute verified Node binary required' >&2; exit 64;; esac
printf '%s\n' "$expected" | grep -Eq '^[0-9a-f]{64}$' || { echo 'Expected SHA-256 required' >&2; exit 64; }
[ -f "$node" ] && [ -x "$node" ] && [ ! -e "$dest" ] && [ ! -L "$dest" ] || exit 78
if command -v sha256sum >/dev/null 2>&1; then got=$(sha256sum "$node"|awk '{print $1}'); else got=$(shasum -a 256 "$node"|awk '{print $1}'); fi
[ "$got" = "$expected" ] && [ "$("$node" --version)" = 'v24.24.0' ] || { echo 'Node pin or digest incorrect' >&2; exit 78; }
parent=$(dirname -- "$dest"); [ -d "$parent" ] || exit 78
stage=$(mktemp -d "$parent/.board-client.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT HUP INT TERM
cp "$root/package.json" "$root/package-lock.json" "$root/client.mjs" "$stage/"
mkdir "$stage/bin"; cp -L "$node" "$stage/bin/node"; chmod 755 "$stage/bin/node"
(cd "$stage" && npm ci --omit=dev --ignore-scripts --no-audit --no-fund)
# npm's executable symlink is unnecessary; SDK is imported by module path.
rm -f -- "$stage/node_modules/.bin/node-which"
if find "$stage" -type l -print | grep -q .; then echo 'Unsafe symlink in SDK bundle' >&2; exit 78; fi
find "$stage" -type d -exec chmod 755 {} +; find "$stage" -type f -exec chmod go-w {} +
[ ! -e "$dest" ] && [ ! -L "$dest" ] || exit 78
mv "$stage" "$dest"
printf 'Installed reviewed CLI SDK package at new target. Production bundle must be root-owned; run client as nonroot.\n'
