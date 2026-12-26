#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
dest="$W/out/probes/av-fixture"
python3 "$P1/scripts/stream_fixture.py" "$dest"
python3 "$P1/scripts/gl_slots.py" "$C/userland/obj/eagl_gen.h" > "$dest/gl-probe-slots.h"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
    -Wno-deprecated-declarations -I"$dest" -framework CoreFoundation -framework IOSurface \
    -framework CoreMedia -framework CoreVideo -framework Foundation -framework AVFoundation -lobjc \
    "$P1/src/stream-test.m" -o "$dest/stream-test.new"
file "$dest/stream-test.new"|grep 'Mach-O 64-bit executable arm64'
mv "$dest/stream-test.new" "$dest/stream-test"
shasum -a256 "$dest/stream-test"
