#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
python3 "$P1/scripts/light_inputs.py"
out="$W/out/probes/motion/p1-light"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -fobjc-arc -framework Foundation \
  -Wall -Wextra -Werror "$P1/src/p1-light.m" -o "$out.new"
file "$out.new" | grep 'Mach-O 64-bit executable arm64'
mv "$out.new" "$out"
shasum -a 256 "$out"
