#!/usr/bin/env bash
# Optional reproducible standalone Linux/x86_64 installer for verification only.
set -euo pipefail
test "$(uname -s)" = Linux && test "$(uname -m)" = x86_64
dest="${1:?provide an absolute dedicated toolchain directory}"
case "$dest" in /*) ;; *) echo "absolute destination required" >&2; exit 64;; esac
mkdir -p "$dest"
work="$(mktemp -d "$dest/.lean-fetch.XXXXXX")"
trap 'rm -rf "$work"' EXIT
curl -fL --retry 2 --max-time 300 https://github.com/leanprover/lean4/releases/download/v4.19.0/lean-4.19.0-linux.tar.zst -o "$work/lean.tar.zst"
printf '%s  %s\n' 6fe3ce97a58f44e2b3567d455b994eacec5bfe9ae7774f2a573444480ba813fe "$work/lean.tar.zst" | sha256sum --check
tar --zstd -xf "$work/lean.tar.zst" -C "$work"
test ! -e "$dest/lean-4.19.0-linux"
mv "$work/lean-4.19.0-linux" "$dest/"
"$dest/lean-4.19.0-linux/bin/lean" --version
