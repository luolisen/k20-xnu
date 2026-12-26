#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
mkdir -p "$W/out/probes"
out="$W/out/probes/av-playback"
options=()
src="$P1/src/av-playback.m"
if [[ ${P1_DSP_PAIR:-0} == 1 ]]; then
    mkdir -p "$W/out/probes/motion"
    out="$W/out/probes/motion/av-playback"
    options+=(-DP1_DSP_PAIR=1)
    if [[ ${P1_CORE_TEST:-0} == 1 ]]; then
        [[ ${P1_LIGHT:-0} == 1 && ${P1_MOTION_REVISION:-0} == 160 ]] || exit 2
        options+=(-DP1_CORE_TEST=1 -framework CoreHaptics)
    fi
    if [[ ${P1_MOTION_REVISION:-159} == 159 ]]; then src="$P1/src/versions/159/av-playback.m"; fi
fi
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -Wall -Wextra -Werror -O2 \
    "${options[@]}" -fobjc-arc -framework Foundation -framework AVFoundation -o "$out.new" "$src"
file "$out.new" | grep 'Mach-O 64-bit executable arm64'
mv "$out.new" "$out"
