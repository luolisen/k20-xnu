#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
out="$W/out/probes/libp1.camera-health.dylib"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
  -fobjc-arc -dynamiclib -install_name /redwood/lib/libp1.camera-health.dylib \
  -framework Foundation -framework UIKit -framework CoreGraphics -framework QuartzCore -framework AVFoundation \
  "$P1/src/camera-health.m" -o "$out.new"
file "$out.new" | grep 'Mach-O 64-bit dynamically linked shared library arm64'
mv "$out.new" "$out"
