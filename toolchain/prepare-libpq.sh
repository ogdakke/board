#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
include=${D2_LIBPQ_INCLUDE:-$(pg_config --includedir)}
lib=${D2_LIBPQ_SO:-$(ldconfig -p | awk '/libpq\.so\.5 \(/ {print $NF;exit}')}
test -f "$lib"
python3 - "$lib" <<'PY'
import ctypes,sys
v=ctypes.CDLL(sys.argv[1]).PQlibVersion()
if v<170000:raise SystemExit("Maintained libpq 17+ required")
print("libpq",v)
PY
mkdir -p "$root/vendor/libpq/include/postgresql" "$root/vendor/libpq/lib"
# Public header layout follows the installed maintained libpq. PostgreSQL 19
# no longer ships pg_config_ext.h; older versions include it transitively.
# Never manufacture missing ABI header declarations. Copy public top-level
# headers and verify the actual installed header closure.
for f in libpq-fe.h postgres_ext.h; do test -f "$include/$f"; done
dest="$root/vendor/libpq/include/postgresql"
# Avoid a stale header from a different installed version in a reused checkout.
for f in "$dest"/*.h; do test ! -f "$f" || rm -f "$f"; done
for f in "$include"/*.h; do cp "$f" "$dest/"; done
printf '%s\n' '#include <postgresql/libpq-fe.h>' 'int main(void) { return PQlibVersion() < 170000; }' |
    "${CC:-cc}" -I"$root/vendor/libpq/include" -x c -fsyntax-only -
cp -L "$lib" "$root/vendor/libpq/lib/libpq.so"
ln -sf libpq.so "$root/vendor/libpq/lib/libpq.so.5"
