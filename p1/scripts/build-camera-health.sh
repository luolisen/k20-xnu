#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
out="$W/out/probes/libp1.camera-health.dylib"
extra=()
if [[ ${1:-} == camfront ]]; then extra=(-DP1_CAMERA_FLIP=1 -DP1_CAMERA_PASSIVE=1); fi
case "${P1_CAPTURE_RACE:-0}" in
    0) ;;
    1|2|3|4) [[ ${1:-} == camfront ]] || exit 2
       extra+=("-DP1_CAPTURE_RACE=$P1_CAPTURE_RACE") ;;
    *) exit 2 ;;
esac
case "${P1_DUAL_REAR:-0}" in
    0) ;;
    1) [[ ${1:-} == camfront && ${P1_FRONT_WATCH:-0} == 1 &&
          ( ${P1_CAPTURE_RACE:-0} == 3 || ${P1_CAPTURE_RACE:-0} == 4 ) ]] || exit 2
       extra+=(-DP1_DUAL_REAR=1) ;;
    *) exit 2 ;;
esac
case "${P1_CAMERA_KEEP_FINDER:-0}" in
    0) ;;
    1) [[ ${1:-} == camfront && ${P1_CAPTURE_RACE:-0} == 4 ]] || exit 2
       extra+=(-DP1_CAMERA_KEEP_FINDER=1) ;;
    *) exit 2 ;;
esac
case "${P1_CAMERA_COMPATIBLE:-0}" in
    0) ;;
    1) [[ ${1:-} == camfront ]] || exit 2
       extra+=(-DP1_CAMERA_COMPATIBLE=1) ;;
    *) exit 2 ;;
esac
if [[ ${1:-} == camwatch ]]; then extra=(-DP1_CAMERA_PASSIVE=1); fi
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
  "${extra[@]}" -fobjc-arc -dynamiclib -install_name /redwood/lib/libp1.camera-health.dylib \
  -framework Foundation -framework UIKit -framework CoreGraphics -framework QuartzCore -framework AVFoundation \
  "$P1/src/camera-health.m" -o "$out.new"
file "$out.new" | grep 'Mach-O 64-bit dynamically linked shared library arm64'
mv "$out.new" "$out"
if [[ ${1:-} == camfront ]]; then
    out="$W/out/probes/cam-files"
    xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
      "$P1/src/cam-files.c" -o "$out.new"
    file "$out.new" | grep 'Mach-O 64-bit executable arm64'
    mv "$out.new" "$out"
    if [[ ${P1_CAMERA_AVC:-0} == 1 ]]; then
        out="$W/out/probes/cam-decode"
        xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
            -Wno-deprecated-declarations -framework CoreFoundation -framework CoreMedia -framework CoreVideo \
            -fno-builtin-fprintf -DP1_AV_CAMERA="${P1_AV_CAMERA:-0}" -framework AudioToolbox \
            -framework Foundation -framework AVFoundation -lobjc "$P1/src/cam-decode.m" -o "$out.new"
        file "$out.new" | grep 'Mach-O 64-bit executable arm64'
        mv "$out.new" "$out"
    fi
fi
if [[ ${1:-} == camwatch || ${1:-} == camfront ]]; then exit 0; fi

out="$W/out/probes/cam-clock"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
  "$P1/src/cam-clock.c" -o "$out.new"
file "$out.new" |grep 'Mach-O 64-bit executable arm64'
mv "$out.new" "$out"
