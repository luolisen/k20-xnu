#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
out="$W/out/probes/libp1.capture-defaults.dylib"
python3 "$P1/scripts/camera_save_abi.py"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
  -fobjc-arc -dynamiclib -install_name /redwood/lib/libp1.capture-defaults.dylib \
  -framework Foundation "$P1/src/capture-defaults.m" -o "$out.new"
file "$out.new" | grep 'Mach-O 64-bit dynamically linked shared library arm64'
mv "$out.new" "$out"
