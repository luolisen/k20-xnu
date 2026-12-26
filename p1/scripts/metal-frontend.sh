#!/bin/bash
# Compile a process-local Objective-C Metal device and IOSurface exercise.
# Do not load the orchestration plugin, change IOGPU, or register a global device.
set -euo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
v="$S/experiments/metal-apps-v24/userland"
o="$W/out/metal-v24"
b="$o/frontend"
mkdir -p "$b"
archive="$o/bridge-target/aarch64-apple-ios/release/libraphael_adreno_metal_bridge_ios16.a"
python3 "$P1/scripts/metal_probe.py" inputs
flags=(-arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -miphoneos-version-min=16.5 -Os -I"$v")
objc=(-std=c++20 -stdlib=libc++ -fobjc-arc -fblocks)
extra=()
if [[ ${P1_METAL_CROSS:-0} == 1 ]]; then
    flags+=(-DP1_REUSE_GPU)
    python3 "$P1/scripts/gl_slots.py" "$C/userland/obj/eagl_gen.h" gl-reuse > "$b/gl-probe-slots.h"
    xnu-clang "${flags[@]}" -O2 -Wall -Wextra -Werror -I"$b" -Dmain=p1_reuse \
        -c "$P1/src/gl-reuse.c" -o "$b/reuse.o"
    extra+=("$b/reuse.o")
fi
xnu-clang "${flags[@]}" "${objc[@]}" -Wno-deprecated-declarations -Wno-unguarded-availability-new \
    -c "$v/NativeBridgeMetalFrontend.mm" -o "$b/native.o"
xnu-clang "${flags[@]}" "${objc[@]}" -Wall -Wextra -Werror -c "$P1/src/metal/surfaces.mm" -o "$b/surfaces.o"
xnu-clang "${flags[@]}" -DP1_NATIVE_SURFACES -Wl,-dead_strip -Wl,-S \
    "$P1/src/metal/probe.c" "$P1/src/metal/recipes.m" "$b/native.o" "$b/surfaces.o" ${extra[@]+"${extra[@]}"} "$archive" \
    -framework Foundation -framework Security -framework CoreFoundation -framework IOSurface -framework Metal -lc++ -o "$b/m2vtest.build"
file "$b/m2vtest.build" | grep 'Mach-O 64-bit executable arm64'
mv "$b/m2vtest.build" "$b/m2vtest"
shasum -a 256 "$b/m2vtest"
