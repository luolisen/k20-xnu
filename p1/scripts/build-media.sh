#!/bin/bash
# Rebuild the actual mediaserverd camera bridge from the checked-out sources.
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
mkdir -p "$W/out/probes"
# The permanent AV build and camera diagnostics may run in either order.
# Keep the verified AV bridge separate from transient preview-only builds.
out="$W/out/probes/libhakios.media.dylib"
if [[ ${P1_STORE_AV:-0} == 1 ]]; then
    mkdir -p "$W/out/probes/store-av"
    out="$W/out/probes/store-av/libhakios.media.dylib"
fi
extra=()
case "${1:-normal}" in
    camgesture)
        extra=(-DP1_CAMERA_GESTURES=1 -I"$P1/src")
        timing=()
        case "${P1_TAP_TIMING:-normal}" in
            normal) ;;
            burst) timing=(-DP1_GESTURE_BURST=1) ;;
            *) echo 'unsupported preview timing' >&2; exit 2 ;;
        esac
        xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
            "${timing[@]}" -I"$S/userland/src" -framework CoreFoundation "$P1/src/cam-gesture.c" -o "$W/out/probes/cam-gesture.new"
        file "$W/out/probes/cam-gesture.new" |grep 'Mach-O 64-bit executable arm64'
        mv "$W/out/probes/cam-gesture.new" "$W/out/probes/cam-gesture"
        ;;
    normal|store|camcycle) ;;
    *) exit 2 ;;
esac
case "${P1_CAMERA_LATENCY:-0}" in
    0) ;;
    1) [[ "${1:-normal}" == camcycle ]] || exit 2
       extra+=(-DP1_CAMERA_LATENCY=1) ;;
    *) exit 2 ;;
esac
case "${P1_PREVIEW_NEON:-0}" in
    0) ;;
    1) [[ "${1:-normal}" == camcycle || "${1:-normal}" == camgesture || "${1:-normal}" == store ]] || exit 2
       extra+=(-DP1_PREVIEW_NEON=1) ;;
    *) exit 2 ;;
esac
case "${P1_VIDEO_NEON:-0}" in
    0) ;;
    1) [[ "${P1_PREVIEW_NEON:-0}" == 1 ]] || exit 2
       extra+=(-DP1_VIDEO_NEON=1) ;;
    *) exit 2 ;;
esac
case "${P1_VIDEO_COMPARE:-0}" in
    0) ;;
    1) [[ "${P1_VIDEO_NEON:-0}" == 1 && "${1:-normal}" == camcycle &&
          "${P1_UI_GUARD:-0}" == 1 ]] || exit 2
       extra+=(-DP1_VIDEO_COMPARE=1 -I"$P1/src") ;;
    *) exit 2 ;;
esac
case "${P1_CAMERA_LIFETIME:-0}" in
    0) ;;
    1) [[ "${1:-normal}" == camcycle || "${1:-normal}" == camgesture || "${1:-normal}" == store ]] || exit 2
       extra+=(-DP1_CAMERA_LIFETIME=1 -I"$P1/src") ;;
    *) exit 2 ;;
esac
case "${P1_CAMERA_QUEUE:-0}" in
    0) ;;
    1) [[ "${1:-normal}" == camcycle && "${P1_CAMERA_CPU:-0}" == 1 &&
          "${P1_CAMERA_LATENCY:-0}" == 1 ]] || exit 2
       python3 "$P1/scripts/camera_queue_abi.py"
       extra+=(-DP1_CAMERA_QUEUE=1 -I"$P1/src") ;;
    *) exit 2 ;;
esac
case "${P1_CAMERA_CPU:-0}/${P1_CAMERA_QOS:-inherit}" in
    0/inherit) ;;
    1/inherit|1/initiated|1/interactive)
        [[ "${1:-normal}" == camcycle && "${P1_CAMERA_LATENCY:-0}" == 1 ]] || exit 2
        extra+=(-DP1_CAMERA_CPU=1)
        case "${P1_CAMERA_QOS:-inherit}" in
            initiated) extra+=(-DP1_CAMERA_QOS=QOS_CLASS_USER_INITIATED) ;;
            interactive) extra+=(-DP1_CAMERA_QOS=QOS_CLASS_USER_INTERACTIVE) ;;
        esac ;;
    *) exit 2 ;;
esac
if [[ ${P1_FRONT_PREVIEW:-0} == 1 ]]; then
    [[ ${1:-} == store && ${P1_CAMERA_LIFETIME:-0} == 1 ]] || exit 2
    extra+=(-DP1_FRONT_PREVIEW=1)
fi
case "${P1_STORE_AV:-0}" in
    0) ;;
    1) [[ ${1:-} == store && ${P1_FRONT_PREVIEW:-0} == 0 && ${P1_CAMERA_LIFETIME:-0} == 1 &&
          ${P1_CAMERA_WRITER:-0} == 0 && ${P1_CAMERA_DRAIN:-0} == 0 && ${P1_CAMERA_AVC:-0} == 1 ]] || exit 2
       extra+=(-DP1_STORE_AV=1) ;;
    *) exit 2 ;;
esac
case "${P1_CAMERA_AUDIO_CLOCK:-0}" in
    0) ;;
    1) [[ ( ${P1_FRONT_PREVIEW:-0} == 1 || ${P1_STORE_AV:-0} == 1 ) && ${1:-} == store ]] || exit 2
       extra+=(-DP1_CAMERA_AUDIO_CLOCK=1)
       if [[ ${P1_CAMERA_DRAIN:-0} != 1 ]]; then python3 "$P1/scripts/camera_graph_abi.py"; fi ;;
    *) exit 2 ;;
esac
case "${P1_CAMERA_WRITER:-0}" in
    0) ;;
    1) [[ ${P1_CAMERA_DRAIN:-0} == 1 ]] || exit 2
       extra+=(-DP1_CAMERA_WRITER=1) ;;
    *) exit 2 ;;
esac
case "${P1_CAMERA_DRAIN:-0}" in
    0) ;;
    1) [[ ${P1_FRONT_PREVIEW:-0} == 1 && ${1:-} == store ]] || exit 2
       python3 "$P1/scripts/camera_graph_abi.py"
       extra+=(-DP1_CAMERA_DRAIN=1) ;;
    *) exit 2 ;;
esac
avc=()
case "${P1_CAMERA_AVC:-0}" in
    0) ;;
    1) [[ ${P1_CAMERA_AUDIO_CLOCK:-0} == 1 && ${P1_CAMERA_COMPATIBLE:-0} == 1 &&
          ( ${P1_FRONT_PREVIEW:-0} == 1 || ${P1_STORE_AV:-0} == 1 ) && ${1:-} == store ]] || exit 2
       a="$W/out/avc/ios"
       if [[ ! -f "$a/SHA256SUMS" ]]; then bash "$P1/scripts/build-openh264.sh" ios; fi
       python3 "$P1/scripts/camera_avc_abi.py"
       flags=(-target arm64-apple-ios16.5 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O3 -Wall -Wextra -Werror -fvisibility=hidden)
       /usr/bin/clang++ "${flags[@]}" -std=c++17 -I"$W/src/openh264/codec/api" -c "$P1/src/camera-avc.cpp" -o "$a/avc.o"
       /usr/bin/clang "${flags[@]}" -c "$P1/src/camera-avc-vt.c" -o "$a/vt.o"
       extra+=(-DP1_CAMERA_AVC=1)
       avc=("$a/avc.o" "$a/vt.o" "$a/libencoder.a" "$a/libprocessing.a" "$a/libcommon.a" -lc++ -framework VideoToolbox) ;;
    *) exit 2 ;;
esac
cd "$S/userland"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 "${extra[@]}" -dynamiclib \
  -install_name /redwood/lib/libhakios.media.dylib -framework CoreFoundation -framework CoreMedia \
  -framework CoreVideo -framework IOSurface -lobjc -Werror=implicit-function-declaration \
  -o "$out.new" src/inject_media.c src/camera_device.c src/camera_isp.c "${avc[@]}"
if [[ ${P1_CAMERA_AVC:-0} == 1 ]]; then
    grep -aqF 'P1avc: registered status=' "$out.new"
elif grep -aqF 'P1avc:' "$out.new"; then exit 1; fi
file "$out.new" | grep 'Mach-O 64-bit dynamically linked shared library arm64'
if [[ ${P1_CAMERA_DRAIN:-0} == 1 ]]; then
    grep -aqF 'P1drain: timeout sink=' "$out.new"
elif grep -aqF 'P1drain:' "$out.new"; then exit 1; fi
if [[ ${P1_CAMERA_WRITER:-0} == 1 ]]; then
    grep -aqF 'P1writer: busy=' "$out.new"
elif grep -aqF 'P1writer:' "$out.new"; then exit 1; fi
if [[ ${P1_CAMERA_AUDIO_CLOCK:-0} == 1 ]]; then
    grep -aqF 'P1aclock: source fill disabled=' "$out.new"
elif grep -aqF 'P1aclock:' "$out.new"; then exit 1; fi
grep -aqF 'Raphael callback gaps:' "$out.new"
if [[ ${P1_CAMERA_LATENCY:-0} == 1 ]]; then
    grep -aqF 'P1cb: n=' "$out.new"
elif grep -aqF 'P1cb: n=' "$out.new"; then exit 1; fi
if [[ ${P1_CAMERA_CPU:-0} == 1 ]]; then
    grep -aqF 'P1cpu: n=' "$out.new"
elif grep -aqF 'P1cpu:' "$out.new"; then exit 1; fi
if [[ ${P1_CAMERA_LIFETIME:-0} == 1 ]]; then
    grep -aqF 'Raphael stream join failed:' "$out.new"
    grep -aqF 'Raphael stream stop idle:' "$out.new"
elif grep -aqF 'Raphael stream stop idle:' "$out.new"; then exit 1; fi
if [[ ${P1_CAMERA_QUEUE:-0} == 1 ]]; then
    grep -aqF 'P1sink: frame' "$out.new"
    grep -aqF 'P1src: n=' "$out.new"
elif grep -aqE 'P1sink:|P1src:' "$out.new"; then exit 1; fi
if [[ ${P1_PREVIEW_NEON:-0} == 1 ]]; then
    grep -aqF 'Raphael preview SIMD:' "$out.new"
elif grep -aqF 'Raphael preview SIMD:' "$out.new"; then exit 1; fi
if [[ ${P1_VIDEO_NEON:-0} == 1 ]]; then
    grep -aqF 'Raphael 1080p preview:' "$out.new"
elif grep -aqF 'Raphael 1080p preview:' "$out.new"; then exit 1; fi
if [[ ${P1_VIDEO_COMPARE:-0} == 1 ]]; then
    grep -aqF 'P1video: n=' "$out.new"
elif grep -aqF 'P1video:' "$out.new"; then exit 1; fi
mv "$out.new" "$out"
