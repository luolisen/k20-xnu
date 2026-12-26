#!/bin/bash
# Store profile has no automatic test, setting change or brightness-factor call.
set -euo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
out="$W/out/probes/store-sense"
mkdir -p "$out"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -fobjc-arc -framework Foundation \
    -DP1_STORE_SENSE=1 -Wall -Wextra -Werror "$P1/src/p1-light.m" -o "$out/p1-light.new"
file "$out/p1-light.new" | grep 'Mach-O 64-bit executable arm64'
mv "$out/p1-light.new" "$out/p1-light"
shasum -a 256 "$out/p1-light"
