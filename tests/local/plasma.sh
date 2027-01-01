#!/bin/sh
# Starts an installed `plasma` on its own data and port, and checks signing in,
# what is refused, that a post survives a restart, and a clean stop.
#   sh tests/local/plasma.sh [PROGRAM] [PORT]
# The web client is checked against the installed package tree, so every
# directory above it must be owned by you and not writable by others. A
# throwaway install under /private/tmp or /tmp fails that check. Install into a
# throwaway HOME under your home directory, never your own ~/.plasma or
# ~/.local/share/plasma:
#   HOME=$HOME/.plasma-test/home BLOOD=/path/to/blood sh deploy/local/install.sh
#   TMPDIR=$HOME/.plasma-test/tmp sh tests/local/plasma.sh $HOME/.plasma-test/home/.local/bin/plasma 4187
set -eu
umask 077
program=${1:-plasma}
port=${2:-4187}
url=http://127.0.0.1:$port
dir=$(CDPATH='' cd -- "$(mktemp -d "${TMPDIR:-/tmp}/plasma-test.XXXXXX")" && pwd -P)
export PLASMA_HOME="$dir/home" PLASMA_PORT="$port"
pid=
finish() { [ -z "$pid" ] || kill "$pid" 2>/dev/null || :; rm -rf -- "$dir"; }
trap finish EXIT
trap 'exit 1' HUP INT TERM
fail() { echo "FAIL: $1" >&2; sed 's/^/  /' "$dir/log" >&2; exit 1; }
want() { [ "$2" = "$3" ] || fail "$1: expected $3, got $2"; echo "ok  $1"; }
field() { sed -n "s/.*\"$1\":\"\([^\"]*\)\".*/\1/p"; }
start() {
    "$program" serve > "$dir/log" 2>&1 & pid=$!
    n=0
    until "$program" status >/dev/null 2>&1; do n=$((n + 1)); [ "$n" -lt 100 ] || fail 'it did not start'; sleep 0.2; done
}
stop() { kill -INT "$pid"; code=0; wait "$pid" || code=$?; pid=; want 'stops cleanly on Ctrl-C' "$code" 0; }
session() { curl -sS -b "$dir/$1" -c "$dir/$1" "$url/api/session"; }
send() { # jar csrf path body [curl arguments]
    jar=$1 csrf=$2 path=$3 body=$4; shift 4
    printf '%s' "$body" | curl -sS -o "$dir/answer" -w '%{http_code}' -b "$dir/$jar" -c "$dir/$jar" -H "Origin: $url" -H "X-Board-CSRF: $csrf" -H 'Content-Type: application/json' "$@" --data-binary @- "$url$path"
}
sign_in() { # jar
    csrf=$(session "$1" | field csrf)
    key=$("$program" link); key=${key#*key=}
    want 'signs in with the key' "$(send "$1" "$csrf" /auth/local "{\"key\":\"$key\"}")" 204
    csrf=$(session "$1" | field csrf)
}

if "$program" status >/dev/null; then fail 'says it is running before it is'; fi
start
want 'keeps its key private' "$(ls -l "$PLASMA_HOME/sign-in.key" | cut -c1-10)" -rw-------
key=$("$program" link); key=${key#*key=}
bad=$(session bad | field csrf)
want 'refuses a wrong key' "$(send bad "$bad" /auth/local '{"key":"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"}')" 401
want 'refuses another site' "$(send bad "$bad" /auth/local "{\"key\":\"$key\"}" -H 'Sec-Fetch-Site: cross-site')" 403
want 'refuses a missing CSRF proof' "$(send bad AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA /auth/local "{\"key\":\"$key\"}")" 403
want 'refuses another host name' "$(curl -sS -o /dev/null -w '%{http_code}' -H 'Host: evil.example' "$url/api/session")" 400
want 'has no Google sign-in' "$(send bad "$bad" /auth/google/start '{"enrollment":"existing"}')" 404
want 'stays signed out' "$(session bad | field state)" signedOut
sign_in me
want 'is signed in' "$(session me | field state)" signedIn
base=$(session me | field apiBase)
actor=$(session me | sed -n 's/.*"actor":{"id":"\([^"]*\)".*/\1/p')
[ -n "$base" ] && [ -n "$actor" ] || fail 'has no workspace'
code=$(send me "$csrf" "$base/channels" '{"path":"general"}'); case $code in 200|201) echo 'ok  makes a channel' ;; *) fail "makes a channel: $code" ;; esac
code=$(send me "$csrf" "$base/messages" '{"channel":"general","text":"hello from the test"}')
case $code in 200|201) echo 'ok  posts a message' ;; *) fail "posting: $code $(cat "$dir/answer")" ;; esac
want 'serves the web client' "$(curl -sS -o /dev/null -w '%{http_code}' "$url/board/sign-in")" 200
want 'says it is already running' "$("$program" serve | cut -c1-25)" 'Plasma is already running'
stop
old=$key
start
bad=$(session bad | field csrf)
want 'a restart ends old links' "$(send bad "$bad" /auth/local "{\"key\":\"$old\"}")" 401
sign_in again
want 'is the same person after a restart' "$(session again | sed -n 's/.*"actor":{"id":"\([^"]*\)".*/\1/p')" "$actor"
curl -sS -b "$dir/again" "$url$base/channels/general/messages" "$url$base/threads?channel=general" | grep -q 'hello from the test' || fail 'lost the post'
echo 'ok  keeps the post'
stop
echo 'plasma: all checks passed'
