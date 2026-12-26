#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
mkdir -p "$W/out/probes"
out="$W/out/probes/libhakios.sb.dylib"
case "${P1_SB_PROFILE:-warm}" in
    warm|trace|census|observe) src=sb-warm.inc ;;
    *) echo "unrecognized SpringBoard build" >&2; exit 2 ;;
esac
sources=("$S/userland/src/inject_sb.c" "$P1/src/$src")
case "${P1_SB_PREPARE:-0}" in
    0) ;;
    1) case "${1:-normal}" in
          perf|camgesture|camcycle|store|audio) sources+=("$P1/src/sb-prepare.inc") ;;
          *) echo 'unsupported sidebar preparation target' >&2; exit 2 ;;
       esac ;;
    *) echo 'unknown sidebar warmup' >&2; exit 2 ;;
esac
case "${P1_SB_TODAY:-0}" in
    0) ;;
    1) test "${1:-normal}" = perf && test "${P1_SB_PREPARE:-0}" = 1 || exit 2
       sources+=("$P1/src/sb-today.inc") ;;
    *) echo 'unknown Today preparation option' >&2; exit 2 ;;
esac
if [[ ${1:-normal} == camgesture ]]; then
    test "$src" = sb-warm.inc
    sources+=("$P1/src/sb-camera.inc")
fi
if [[ ${1:-normal} == perf ]]; then
    test "$src" = sb-warm.inc
    if [[ $P1_SB_PROFILE == census || $P1_SB_PROFILE == observe ]]; then sources+=("$P1/src/sb-observe.inc"); fi
    if [[ $P1_SB_PROFILE == trace ]]; then sources+=("$P1/src/sb-overlay-trace.inc"); fi
    sources+=("$P1/src/sb-ui-state.inc")
    xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
      -I"$S/userland/src" "$P1/src/ui-drag.c" -o "$W/out/probes/ui-drag.new"
    file "$W/out/probes/ui-drag.new" |grep 'Mach-O 64-bit executable arm64'
    mv "$W/out/probes/ui-drag.new" "$W/out/probes/ui-drag"
elif [[ ${P1_SB_PROFILE:-warm} != warm ]]; then
    echo "diagnostic profiles require the perf volume" >&2
    exit 2
fi
cat "${sources[@]}" | xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O1 -dynamiclib \
  -install_name /redwood/lib/libhakios.sb.dylib -framework CoreFoundation -framework IOKit -lobjc \
  -Werror=implicit-function-declaration -x c - -o "$out.new"
file "$out.new" |grep 'Mach-O 64-bit dynamically linked shared library arm64'
mv "$out.new" "$out"
