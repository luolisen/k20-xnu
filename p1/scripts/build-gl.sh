#!/bin/bash
# Rebuild the EAGL bridge against the same Mesa and registry as the installed system.
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
mesa="$S/xnu-deps/build/mesa/out"
test "$(cat "$mesa/built-from")" = "$(cat "$S"/tools/mesa/*.patch "$S"/tools/mesa/hakios-drm/* | shasum -a256)"
(cd "$mesa" && shasum -a256 -c - <<'END'
7179ebdf81662ce1fbaed95b145376df92c689db2fbd2e719eb04a508c31711d  libOSMesa.8.dylib
efce4436efdf766ba37a8d12f42815f57d69c68d8a188f956537ed260b98f129  gl.xml
b87ad9020a9a34b15adc0d0f5bad10ee1a38fc1d0a523394187f8f4c4ff427aa  exported-gl.txt
END
)
cmp "$mesa/libOSMesa.8.dylib" "$C/userland/root/lib/libOSMesa.8.dylib"
build=$(mktemp -d "$W/tmp/eagl.XXXXXXXX")
trap 'rm -f "$build"/{eagl_gen.h,eagl.c,eagl.c.orig,eagl.c.rej,gl-span.h}; rmdir "$build"' EXIT
out="$W/out/probes/libhakios.gl.dylib"
flags=()
src=src/eagl.c
if [[ ${1:-} == refresh ]]; then
    [[ ${P1_STREAM_TEST:-0} == 0 ]] || exit 2
    (cd "$S/userland" && echo '7d26dde92456af7263abe71794101e48b33cc4ecaa25bf539400b165a69c9113  src/eagl.c' | shasum -a256 -c -)
    cp "$S/userland/src/eagl.c" "$P1/src/gl-span.h" "$build/"
    (cd "$build" && patch --batch -F 0 -p3 < "$P1/overlays/eagl-refresh.patch")
    src="$build/eagl.c"
    flags=(-Isrc)
    out="$W/out/probes/p1.refresh.gl.dylib"
fi
if [[ ${P1_STREAM_TEST:-0} == 1 ]]; then
    [[ ${1:-} == audio ]] || exit 2
    flags=(-DP1_STREAM_TEST=1)
fi
cd "$S/userland"
python3 mkeagl.py src/eagl_slots.txt "$mesa/gl.xml" "$mesa/exported-gl.txt" "$src" > "$build/eagl_gen.h"
cmp "$build/eagl_gen.h" "$C/userland/obj/eagl_gen.h"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O1 -dynamiclib "${flags[@]}" \
   -install_name /redwood/lib/libhakios.gl.dylib -I"$build" -framework CoreFoundation \
   -framework IOKit -framework IOSurface -lobjc "$mesa/libOSMesa.8.dylib" -o "$out.new" \
   "$src" src/gl_osmesa.c
file "$out.new" | grep 'Mach-O 64-bit dynamically linked shared library arm64'
grep -aqF 'P1gl: grow frame=' "$out.new"
if [[ ${1:-} == refresh ]]; then grep -aqF 'P1refresh: attach rejected' "$out.new"
elif grep -aqF 'P1refresh:' "$out.new"; then exit 1; fi
if [[ ${P1_STREAM_TEST:-0} == 1 ]]; then
    grep -aqF 'P1plane:' "$out.new"
elif grep -aqF 'P1plane:' "$out.new"; then exit 1; fi
! grep -aqF 'more textures with IOSurfaces' "$out.new" || exit 1
mv "$out.new" "$out"
shasum -a256 "$out"
