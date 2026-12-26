#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
out="$W/out/probes/motion/p1-gnss"
mkdir -p "$(dirname "$out")"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -fobjc-arc -fblocks \
  -Wall -Wextra -Werror -framework Foundation -framework CoreLocation "$P1/src/p1-gnss.m" -o "$out.new"
file "$out.new" | grep 'Mach-O 64-bit executable arm64'
mv "$out.new" "$out"
shasum -a 256 "$out"
