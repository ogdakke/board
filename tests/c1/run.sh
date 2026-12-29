#!/bin/sh
# Requires checksum-verified Blood v0.0.26, Clang >=16 and Python 3.
# Fetch the locked upstream dependencies once, then use frozen builds.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
case "$(blood --version)" in 'blood 0.0.26 '*) ;; *) echo 'Blood 0.0.26 required; use toolchain/install.sh' >&2; exit 2 ;; esac
export BLOOD_TOOLCHAIN=local
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
trap 'exit 1' HUP INT TERM
(
    cd "$here/layout"
    blood check
    blood test --engine native
    blood lint
    blood build -o "$out/layout"
    "$out/layout"
)
(
    cd "$here/http"
    blood pkg fetch
    blood --frozen check
    blood --frozen test --engine native
    blood --frozen lint
    blood --frozen build --dev -o "$out/http-dev"
    python3 http_roundtrip.py "$out/http-dev"
    blood --frozen build -o "$out/http-release"
    python3 http_roundtrip.py "$out/http-release"
)
