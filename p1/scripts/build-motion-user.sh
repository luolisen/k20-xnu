#!/bin/bash
set -euo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
case "${P1_MOTION_REVISION:-156}" in
  156) src="$P1/src/versions/156" ;;
  157) src="$P1/src/versions/157" ;;
  158) src="$P1/src/versions/158" ;;
  159) src="$P1/src/versions/159" ;;
  160) src="$P1/src/versions/160" ;;
  161|176) src="$P1/src" ;;
  *) exit 2 ;;
esac
out="$W/out/probes/motion"
extra=()
if [[ ${P1_MOTION_REVISION:-0} == 161 ]]; then out="$W/out/probes/store-motion"; fi
if [[ ${P1_MOTION_REVISION:-0} == 176 ]]; then
    out="$W/out/probes/store-sense"
    extra=(-DP1_STORE_SENSE=1)
fi
mkdir -p "$out"
sdk="$THEOS/sdks/iPhoneOS16.5.sdk"
# Compile the normal backboard client with two named inserts, without
# altering any of the existing G6/G7 input files or common libraries.
python3 - "$S/userland/src/inject.c" <<'PY' | xnu-clang -arch arm64 -isysroot "$sdk" -O1 -dynamiclib \
   -install_name /redwood/lib/libhakios.dylib -framework CoreFoundation -framework IOKit -lobjc \
   -I"$S/userland/src" -I"$src" -I"$P1/src" -Werror=implicit-function-declaration -Werror=incompatible-pointer-types \
   -x c - -o "$out/libhakios.dylib.new"
import hashlib,sys
from pathlib import Path
b=Path(sys.argv[1]).read_bytes()
if hashlib.sha256(b).hexdigest()!='8d5d440d18bc1bbb851f9fb978a80aaabd9230fce355776318a99976d076a9ce':raise RuntimeError('input base changed')
s=b.decode()
for key,insert in [('/* One frame of the touch screen:', '#include "p1-motion-hid.inc"\n'),
                   ('\twhile (read(device, &t, sizeof(t)) == (ssize_t)sizeof(t)) {','\tp1_hid_begin(client);\n')]:
    if s.count(key)!=1:raise RuntimeError('unknown input structure')
    s=s.replace(key,insert+key)
print(s)
PY
names=(libhakios.dylib)
if [[ ${P1_MOTION_REVISION:-0} != 161 && ${P1_MOTION_REVISION:-0} != 176 ]]; then
names+=(p1-motion)
xnu-clang -arch arm64 -isysroot "$sdk" -O2 -fobjc-arc -framework Foundation -framework CoreMotion \
    -framework CoreLocation -Wall -Wextra -Werror -Wl,-sectcreate,__TEXT,__info_plist,"$P1/src/p1-motion-Info.plist" \
    "$src/p1-motion.m" -o "$out/p1-motion.new"
fi
if [[ -f "$src/p1-compass.m" ]]; then
    xnu-clang -arch arm64 -isysroot "$sdk" -O2 -fobjc-arc -Wall -Wextra -Werror -dynamiclib \
        -install_name /redwood/lib/libp1.compass.dylib -framework CoreMotion -framework CoreLocation -framework Foundation \
        ${extra[@]+"${extra[@]}"} "$src/p1-compass.m" -o "$out/libp1.compass.dylib.new"
    file "$out/libp1.compass.dylib.new" |grep -F 'arm64'
    grep -aqF 'P1bridge: ready=' "$out/libp1.compass.dylib.new"
    mv "$out/libp1.compass.dylib.new" "$out/libp1.compass.dylib"
    shasum -a 256 "$out/libp1.compass.dylib"
fi
for name in "${names[@]}"; do
    file "$out/$name.new" |grep -F 'arm64'
    grep -aqF 'kern.p1_motion' "$out/$name.new"
    mv "$out/$name.new" "$out/$name"
    shasum -a 256 "$out/$name"
done
