#!/bin/sh
# Install only into an explicitly provided new directory (no global PATH changes).
set -eu
if [ "$#" -ne 1 ] || [ -z "$1" ]; then
    echo 'Usage: sh toolchain/install.sh NEW_INSTALL_DIR' >&2
    exit 2
fi
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# This tracked file contains only validated constants; reject other fields.
read_key() { sed -n "s/^$1=//p" "$here/blood.lock"; }
version=$(read_key version)
commit=$(read_key commit)
case "$version" in 0.0.26) ;; *) echo 'Unreviewed version' >&2; exit 2 ;; esac
case "$commit" in 5e39bf1df33b6f948a10ad29dc8060682bf0233d) ;; *) echo 'Unreviewed commit' >&2; exit 2 ;; esac
case "$(uname -sm)" in
    'Linux x86_64') platform=linux-x86_64; hash=$(read_key linux_x86_64_sha256) ;;
    'Linux aarch64'|'Linux arm64') platform=linux-arm64; hash=$(read_key linux_arm64_sha256) ;;
    'Darwin arm64') platform=macos-arm64; hash=$(read_key macos_arm64_sha256) ;;
    *) echo "Unsupported platform: $(uname -sm)" >&2; exit 2 ;;
esac
printf '%s\n' "$hash" | grep -Eq '^[0-9a-f]{64}$' || { echo 'Invalid pinned SHA256' >&2; exit 2; }
dest=$1
if [ -e "$dest" ] || [ -L "$dest" ]; then echo "Destination already exists: $dest" >&2; exit 2; fi
parent=$(dirname -- "$dest")
if [ ! -d "$parent" ]; then echo 'Destination parent must exist' >&2; exit 2; fi
stage=$(mktemp -d "$parent/.blood-stage.XXXXXX")
cleanup() {
    if [ -d "$stage/install/std-store" ]; then find "$stage/install/std-store" -type d -exec chmod u+w {} + || :; fi
    rm -rf -- "$stage"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
archive="blood-$version-$platform.tar.gz"
curl -fsSL --retry 2 "https://github.com/anomalyco/blood/releases/download/v$version/$archive" -o "$stage/$archive"
if command -v sha256sum >/dev/null 2>&1; then
    got=$(sha256sum "$stage/$archive" | awk '{print $1}')
else
    got=$(shasum -a 256 "$stage/$archive" | awk '{print $1}')
fi
[ "$got" = "$hash" ] || { echo 'Blood archive checksum mismatch' >&2; exit 1; }
mkdir "$stage/install"
tar -xzf "$stage/$archive" -C "$stage/install"
[ -x "$stage/install/blood" ] && [ -s "$stage/install/std-store/sysroot.k2" ] || { echo 'Unexpected Blood archive layout' >&2; exit 1; }
actual=$("$stage/install/blood" --version)
case "$actual" in "blood $version "*) ;; *) echo "Unexpected compiler version: $actual" >&2; exit 1 ;; esac
# Recheck destination: never overwrite an installed compiler.
if [ -e "$dest" ] || [ -L "$dest" ]; then echo 'Destination appeared during installation' >&2; exit 2; fi
# Use atomic directory rename; destination parent is chosen by the invoking operator.
mv "$stage/install" "$dest"
printf '%s\nInstalled %s in %s\n' "$actual" "$commit" "$dest"
