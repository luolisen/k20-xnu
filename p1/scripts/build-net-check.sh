#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
mkdir -p "$W/out/probes"
out="$W/out/probes/net-check"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
  -fobjc-arc -framework Foundation -framework SystemConfiguration -framework CoreFoundation \
  "$P1/src/net-check.m" -o "$out.new"
file "$out.new" | grep 'Mach-O 64-bit executable arm64'
mv "$out.new" "$out"
