#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
include=${D2_LIBPQ_INCLUDE:-/usr/include/postgresql}
lib=${D2_LIBPQ_SO:-$(ldconfig -p | awk '/libpq\.so\.5 \(/ {print $NF;exit}')}
test -f "$lib"
python3 - "$lib" <<'PY'
import ctypes,sys
v=ctypes.CDLL(sys.argv[1]).PQlibVersion()
if v<170000:raise SystemExit("Maintained libpq 17+ required")
print("libpq",v)
PY
mkdir -p "$root/vendor/libpq/include/postgresql" "$root/vendor/libpq/lib"
for f in libpq-fe.h postgres_ext.h pg_config_ext.h; do cp "$include/$f" "$root/vendor/libpq/include/postgresql/$f";done
cp -L "$lib" "$root/vendor/libpq/lib/libpq.so"
ln -sf libpq.so "$root/vendor/libpq/lib/libpq.so.5"
