#!/bin/sh
set -eu
umask 077
[ "$(id -u)" -eq 10001 ] || { echo "Refusing to run Plasma as unexpected identity" >&2; exit 78; }
exec /usr/local/bin/plasma "$@"
