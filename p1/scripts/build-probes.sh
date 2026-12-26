#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
mkdir -p "$W/out/probes"
for n in hwtelemetry camera-count radio-state wlan-check guard-open radio-open; do
    test -f "$P1/src/$n.c" || continue
    extra=()
    if [[ $n == radio-state && ${P1_LINK_HEALTH:-0} == 1 ]]; then
        extra=(-DP1_LINK_HEALTH=1 -framework CoreFoundation -framework SystemConfiguration)
    fi
    xnu-clang "${extra[@]}" -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -Wall -Wextra -Werror -O2 -I"$S/userland/src" -o "$W/out/probes/$n.new" "$P1/src/$n.c"
    file "$W/out/probes/$n.new" | grep 'Mach-O 64-bit executable arm64'
    mv "$W/out/probes/$n.new" "$W/out/probes/$n"
done
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -Wall -Wextra -Werror -O2 \
    -fobjc-arc -framework Foundation -framework AVFoundation -o "$W/out/probes/av-controls.new" "$P1/src/av-controls.m"
file "$W/out/probes/av-controls.new" | grep 'Mach-O 64-bit executable arm64'
mv "$W/out/probes/av-controls.new" "$W/out/probes/av-controls"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -Wall -Wextra -Werror -O2 \
    -framework CoreFoundation -lMobileGestalt -o "$W/out/probes/device-name.new" "$P1/src/device-name.c"
file "$W/out/probes/device-name.new" |grep 'Mach-O 64-bit executable arm64'
mv "$W/out/probes/device-name.new" "$W/out/probes/device-name"
