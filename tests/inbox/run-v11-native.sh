#!/bin/sh
# Private repository and actual proposed V11 DDL; no F0/runtime/event capture.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
: "${D2_LIBPQ_INCLUDE:?maintained libpq include directory}"
: "${D2_LIBPQ_SO:?maintained libpq shared library}"
: "${D2_PG_NATIVE:?disposable PG 18.7 distribution}"
PYTHON=${A2_PYTHON:-python3}
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
trap 'exit 1' HUP INT TERM
umask 077
export BLOOD_TOOLCHAIN=local BLOOD_JOBS="${BLOOD_JOBS:-1}" PYTHONDONTWRITEBYTECODE=1
mkdir -p "$out/src/db/postgres" "$out/src/auth" "$out/toolchain"
cp -R "$root/src/db/sqlite" "$root/src/db/searchnorm" "$out/src/db/"
cp -R "$root/src/auth/trust" "$out/src/auth/"
cp -R "$root/src/watchers" "$root/src/schedules" "$out/src/"
cp "$root/src/db/postgres/driver.blood" "$root/src/db/postgres/libpq.c" "$root/src/db/postgres/inbox_schema.blood" "$out/src/db/postgres/"
cp "$root/tests/inbox/v11_native_main.blood" "$out/src/main.blood"
cp "$root/tests/inbox/v11_native_fixture.blood" "$out/src/db/sqlite/v11_fixture.blood"
cp "$root/tests/inbox/v11_package.blood" "$out/package.blood"
cp "$root/tests/d1/package.lock" "$out/package.lock"
cp "$root/toolchain/prepare-libpq.sh" "$out/toolchain/"
D2_LIBPQ_INCLUDE="$D2_LIBPQ_INCLUDE" D2_LIBPQ_SO="$D2_LIBPQ_SO" sh "$out/toolchain/prepare-libpq.sh"
(
    cd "$out"
    blood pkg fetch
    blood --frozen check
    blood --frozen build --dev --opt 0 --lto off -o "$out/v11-native"
)
LD_LIBRARY_PATH="$out/vendor/libpq/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$PYTHON" "$root/tests/inbox/v11_native.py" "$out/v11-native" "$D2_PG_NATIVE"
