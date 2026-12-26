#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
out="$W/out/probes/av-mic"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
   -fobjc-arc -framework Foundation -framework AVFoundation -framework AudioToolbox \
   -o "$out.new" "$P1/src/av-mic.m"
file "$out.new" | grep 'Mach-O 64-bit executable arm64'
ldid -S"$S/userland/src/record_test.entitlements" "$out.new"
/usr/bin/codesign -d --entitlements - "$out.new" 2>/dev/null | grep -q kTCCServiceMicrophone
mv "$out.new" "$out"
shasum -a 256 "$out"
