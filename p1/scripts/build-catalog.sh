#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
mkdir -p "$W/out/probes"
out="$W/out/probes/catalog"
extra=()
if [[ ${P1_CATALOG_PRODUCT:-0} == 1 ]]; then
    [[ ${P1_CATALOG_STOCK:-0} == 1 && ${P1_IDS:-0} == 1 && ${P1_ACCOUNT_PANEL:-0} == 0 ]] || exit 2
    extra=(-DP1_CATALOG_PRODUCT=1 -framework UIKit)
fi
if [[ ${P1_CATALOG_ASYNC:-0} == 1 ]]; then
    [[ ${P1_CATALOG_PRODUCT:-0} == 1 ]] || exit 2
    sdk="$THEOS/sdks/iPhoneOS16.5.sdk"
    cache="$W/tmp/catalog-swift-cache"
    mkdir -p "$cache"
    xcrun swiftc -target arm64-apple-ios16.5 -sdk "$sdk" -module-cache-path "$cache" \
        -O -parse-as-library -module-name P1Catalog -emit-object "$P1/src/catalog-current.swift" \
        -o "$W/out/probes/catalog-current.o"
    extra+=(-DP1_CATALOG_ASYNC=1 "-L$sdk/usr/lib/swift" "$W/out/probes/catalog-current.o")
fi
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -O2 -Wall -Wextra -Werror \
  -fobjc-arc -framework Foundation -framework SystemConfiguration -framework CoreFoundation -framework StoreKit \
  ${extra[@]+"${extra[@]}"} "$P1/src/catalog.m" -o "$out.new"
file "$out.new" | grep 'Mach-O 64-bit executable arm64'
mv "$out.new" "$out"
if [[ ${P1_IDS:-0} == 1 ]]; then
    tmp=$(mktemp -d "$W/tmp/ids-build.XXXXXXXX")
    trap 'rm -f "$tmp"/{init.c,mini.o,start.o}; rmdir "$tmp"' EXIT
    python3 - "$S/userland/src/init.c" "$P1/src/ids-mount.inc" "$tmp/init.c" <<'PY'
from pathlib import Path
import hashlib,sys
source,snippet,out=map(Path,sys.argv[1:])
b=source.read_bytes()
if hashlib.sha256(b).hexdigest()!='3f4a81c838e454d0516ed0a67fc1de6cf257f0373ee998fd3d2234ede1e32aa8':
    raise RuntimeError("unverified PID 1 source")
at=b'\tshow_system();\n\tmount_writable();'
if b.count(at)!=1:raise RuntimeError("ambiguous mount location")
out.write_bytes(b.replace(at,snippet.read_bytes()+at))
PY
    static=(xnu-clang -arch arm64 -Os -static -nostdlib -ffreestanding -fno-stack-protector -fno-builtin -Wall -Wextra -I"$S/userland/libmini")
    "${static[@]}" -c "$S/userland/libmini/mini.c" -o "$tmp/mini.o"
    "${static[@]}" -c "$S/userland/libmini/start.S" -o "$tmp/start.o"
    "${static[@]}" -Wl,-e,_start -Wl,-pagezero_size,0x100000000 -o "$W/out/probes/init-catalog.new" "$tmp/init.c" "$tmp/mini.o" "$tmp/start.o"
    file "$W/out/probes/init-catalog.new" | grep 'Mach-O 64-bit executable arm64'
    mv "$W/out/probes/init-catalog.new" "$W/out/probes/init-catalog"
fi
