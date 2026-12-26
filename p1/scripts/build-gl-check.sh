#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
build=$(mktemp -d "$W/tmp/gltile.XXXXXXXX")
trap 'rm -f "$build/gl-probe-slots.h"; rmdir "$build"' EXIT
name=${1:-gl-surfaces}
[[ $name == gl-surfaces || $name == gl-reuse ]] || exit 2
python3 "$P1/scripts/gl_slots.py" "$C/userland/obj/eagl_gen.h" "$name" > "$build/gl-probe-slots.h"
out="$W/out/probes/$name"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
    -I"$build" -framework CoreFoundation -framework IOSurface -lobjc \
    "$P1/src/$name.c" -o "$out.new"
file "$out.new"|grep 'Mach-O 64-bit executable arm64'
mv "$out.new" "$out"
shasum -a256 "$out"
