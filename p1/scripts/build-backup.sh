#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
ndk=$(dirname "$(realpath "$W/tools/bin/ld.lld")")
out="$W/out/probes/backup-reader"
"$ndk/aarch64-linux-android28-clang" -Wall -Wextra -Werror -O2 -static "$P1/src/backup-reader.c" -o "$out.new"
file "$out.new" | grep 'ARM aarch64.*statically linked'
mv "$out.new" "$out"
