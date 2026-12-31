#!/bin/sh
# Builds Plasma from this checkout and installs it for the current user on an
# Apple silicon Mac: the program in ~/.local/share/plasma, `plasma` in
# ~/.local/bin. Data in ~/.plasma is never touched. Run again to update.
#
#   sh deploy/local/install.sh [--with-web]
#
# BLOOD   a matching Blood compiler, if one is already unpacked
set -eu
umask 022
root=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd -P)
share=$HOME/.local/share
dest=$share/plasma
bin=$HOME/.local/bin/plasma
die() { echo "install: $1" >&2; exit 1; }
[ "$(uname -sm)" = 'Darwin arm64' ] || die 'this installer is for Apple silicon Macs'
with_web=false
case ${1:-} in '') ;; --with-web) with_web=true; shift ;; *) die 'usage: sh deploy/local/install.sh [--with-web]' ;; esac
[ "$#" -eq 0 ] || die 'usage: sh deploy/local/install.sh [--with-web]'
if "$with_web"; then command -v npm >/dev/null || die 'npm is required to build the optional web UI'; fi
for need in cc curl openssl install_name_tool codesign; do command -v "$need" >/dev/null || die "$need is missing"; done
ssl=${OPENSSL_PREFIX:-}
if [ -z "$ssl" ]; then
    for at in /opt/homebrew/opt/openssl@4 /opt/homebrew/opt/openssl@3; do [ ! -f "$at/lib/libcrypto.a" ] || { ssl=$at; break; }; done
fi
[ -f "$ssl/lib/libcrypto.a" ] || die 'OpenSSL is missing: brew install openssl'
if [ -e "$dest" ] && [ ! -f "$dest/.plasma-install" ]; then die "$dest exists and is not a Plasma installation"; fi
if [ -e "$bin" ] || [ -L "$bin" ]; then [ "$(readlink "$bin" || :)" = "$dest/bin/plasma" ] || die "$bin exists and is not this program"; fi
mkdir -p "$share" "$HOME/.local/bin"
work=$(mktemp -d "$share/.plasma-build.XXXXXX")
work=$(CDPATH='' cd -- "$work" && pwd -P)
cleanup() { chmod -R u+w "$work" 2>/dev/null || :; rm -rf -- "$work"; }
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

blood=${BLOOD:-}
if [ -z "$blood" ]; then
    sh "$root/toolchain/install.sh" "$work/blood"
    blood=$work/blood/blood
fi

echo 'install: fetching the PostgreSQL client library'
pq=darwin-arm64-18.7.0-beta.19
curl -fsSL --retry 2 "https://registry.npmjs.org/@embedded-postgres/darwin-arm64/-/$pq.tgz" -o "$work/pg.tgz"
[ "$(openssl dgst -sha512 -binary "$work/pg.tgz" | openssl base64 -A)" = 'cUehAUPzwxweDYLrzYDvAQSV7Ie9+19RbT7m+jhOCQoykjjWFInPu0FB+58k/nlyQ8xIkjEzFg/OTMQg4wgRdw==' ] || die 'the PostgreSQL client library is not the reviewed one'
mkdir "$work/pg"
tar xzf "$work/pg.tgz" -C "$work/pg"
# The matching release's public headers; that package ships none.
mkdir "$work/include"
header() { # path sha256
    curl -fsSL --retry 2 "https://raw.githubusercontent.com/postgres/postgres/REL_18_7/$1" -o "$work/include/${1##*/}"
    [ "$(openssl dgst -sha256 -r "$work/include/${1##*/}" | cut -d ' ' -f1)" = "$2" ] || die "${1##*/} is not the reviewed one"
}
header src/interfaces/libpq/libpq-fe.h 499d984421f5490be016f7d49a8599e7f8be120f0cf80c200e872265064be7c0
header src/include/postgres_ext.h 7f2d7945243abf649e0c574457db63abd3b704603db245e15f2268e823154322

echo 'install: building the server'
src=$work/src
mkdir -p "$src/vendor/libpq/include/postgresql" "$src/vendor/libpq/lib" "$src/vendor/ssl/include" "$src/vendor/ssl/lib"
cp -R "$root/src" "$root/package.blood" "$root/package.lock" "$src/"
cp "$work/include/libpq-fe.h" "$work/include/postgres_ext.h" "$src/vendor/libpq/include/postgresql/"
cp "$work/pg/package/native/lib/libpq.5.dylib" "$src/vendor/libpq/lib/libpq.dylib"
cp -RL "$ssl/include/openssl" "$src/vendor/ssl/include/openssl"
cp "$ssl/lib/libcrypto.a" "$src/vendor/ssl/lib/"
(cd "$src" && "$blood" pkg fetch && "$blood" --frozen build -o plasma-native) > "$work/build.log" 2>&1 || { grep -v '^ld: warning' "$work/build.log" >&2; die 'the server did not build'; }

if "$with_web"; then
    echo 'install: building the web client'
    mkdir "$work/web"
    (cd "$root/web" && tar cf - --exclude node_modules --exclude dist .) | tar xf - -C "$work/web"
    (cd "$work/web" && npm ci --ignore-scripts --no-audit --no-fund --loglevel=error && npm run check && npm run build) > "$work/web.log" 2>&1 || { tail -30 "$work/web.log" >&2; die 'the web client did not build'; }
fi

out=$work/out
mkdir -p "$out/bin" "$out/lib"

cp "$src/plasma-native" "$out/bin/plasma-native"
cp "$root/deploy/local/plasma" "$out/bin/plasma"
if "$with_web"; then
    cp -R "$work/web/dist" "$out/web"
    rm -rf "$out/web/.vite"
fi
# The client library and everything it loads in turn from the same package.
bundle() { # file name
    [ ! -f "$out/lib/$1" ] || return 0
    cp "$work/pg/package/native/lib/$1" "$out/lib/"
    for next in $(otool -L "$out/lib/$1" | sed -n 's|^[[:space:]]*@rpath/\([^ ]*\).*|\1|p' | sort -u); do bundle "$next"; done
}
bundle libpq.5.dylib
install_name_tool -add_rpath @loader_path/../lib "$out/bin/plasma-native" 2>/dev/null
codesign --force --sign - "$out/bin/plasma-native" 2>/dev/null
chmod -R u+rwX,go+rX,go-w "$out"
chmod 755 "$out/bin/plasma-native" "$out/bin/plasma"
(cd "$root" && git rev-parse HEAD 2>/dev/null || echo unknown) > "$out/.plasma-install"
# Runs the program once: a missing library or a wrong setting shows here, before
# anything already installed is replaced.
PLASMA_HOME="$work/check" "$out/bin/plasma" check >/dev/null || die 'the built program did not start'

old=
if [ -e "$dest" ]; then old=$work/old; mv "$dest" "$old"; fi
mv "$out" "$dest" || { [ -z "$old" ] || mv "$old" "$dest"; die 'could not install'; }
ln -sfn "$dest/bin/plasma" "$bin"
echo "install: done. Run: plasma"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "install: add $HOME/.local/bin to your PATH first" ;; esac
