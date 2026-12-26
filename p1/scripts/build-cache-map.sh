#!/bin/bash
set -euo pipefail
source "$(dirname "$0")/env.sh"
NDK_BIN=$(dirname "$(realpath "$W/tools/bin/ld.lld")")
mkdir -p "$W/out/probes"
"$NDK_BIN/aarch64-linux-android34-clang" -Wall -Wextra -Werror -O2 -fPIE -pie "$P1/src/android-cache-map.c" -o "$W/out/probes/android-cache-map"
file "$W/out/probes/android-cache-map"
