#!/bin/bash
set -euo pipefail
source "$(dirname "$0")/env.sh"
ndk=$(dirname "$(realpath "$W/tools/bin/ld.lld")")
out="$W/out/probes/offline-map"
"$ndk/aarch64-linux-android28-clang" -DP1_OFFLINE=1 -Wall -Wextra -Werror -O2 -static "$P1/src/android-cache-map.c" -o "$out.new"
file "$out.new"|grep 'ARM aarch64.*statically linked'
mv "$out.new" "$out"
