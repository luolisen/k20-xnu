#!/bin/bash
# Build the upstream V24 diagnostic only. No Metal plugin or compositor replacement.
set -euo pipefail
source "$(dirname "$0")/env.sh"
if [[ ${P1_METAL_SURFACES:-0} == 1 ]]; then
    bash "$P1/scripts/metal-frontend.sh"
    cp "$W/out/metal-v24/frontend/m2vtest" "$W/out/metal-v24/m2vtest.new-front"
    cmp "$W/out/metal-v24/frontend/m2vtest" "$W/out/metal-v24/m2vtest.new-front"
    mv "$W/out/metal-v24/m2vtest.new-front" "$W/out/metal-v24/m2vtest"
    exit 0
fi
source "$S/xnu-env.sh"
v="$S/experiments/metal-apps-v24"
o="$W/out/metal-v24"
archive="$o/bridge-target/aarch64-apple-ios/release/libraphael_adreno_metal_bridge_ios16.a"
python3 "$P1/scripts/metal_probe.py" inputs
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -Os -Wl,-dead_strip -Wl,-S \
    -I"$v/userland" "$P1/src/metal/probe.c" "$P1/src/metal/recipes.m" "$archive" -framework Foundation -framework Security -framework CoreFoundation \
    -lc++ -o "$o/m2vtest.build"
file "$o/m2vtest.build" | grep 'Mach-O 64-bit executable arm64'
mv "$o/m2vtest.build" "$o/m2vtest"
shasum -a 256 "$o/m2vtest"
