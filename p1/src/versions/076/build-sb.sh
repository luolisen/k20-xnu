#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
mkdir -p "$W/out/probes"
out="$W/out/probes/libhakios.sb.dylib"
case "${P1_SB_PROFILE:-warm}" in
    census|observe) src=sb-observe.inc ;;
    warm|trace) src=sb-warm.inc ;;
    *) echo "unrecognized SpringBoard build" >&2; exit 2 ;;
esac
sources=("$S/userland/src/inject_sb.c" "$P1/src/$src")
if [[ ${1:-normal} == camgesture ]]; then
    test "$src" = sb-warm.inc
    sources+=("$P1/src/sb-camera.inc")
fi
if [[ $P1_SB_PROFILE == trace ]]; then sources+=("$P1/src/sb-trace.inc"); fi
cat "${sources[@]}" | xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O1 -dynamiclib \
  -install_name /redwood/lib/libhakios.sb.dylib -framework CoreFoundation -framework IOKit -lobjc \
  -Werror=implicit-function-declaration -x c - -o "$out.new"
file "$out.new" |grep 'Mach-O 64-bit dynamically linked shared library arm64'
mv "$out.new" "$out"
