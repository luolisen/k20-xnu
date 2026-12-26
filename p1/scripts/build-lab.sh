#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
mkdir -p "$W/out/probes"
out="$W/out/probes"
static=(xnu-clang -arch arm64 -Os -static -nostdlib -ffreestanding -fno-stack-protector -fno-builtin -Wall -Wextra -I"$S/userland/libmini")
"${static[@]}" -c "$S/userland/libmini/mini.c" -o "$out/mini.o"
"${static[@]}" -c "$S/userland/libmini/start.S" -o "$out/start.o"
"${static[@]}" -Wl,-e,_start -Wl,-pagezero_size,0x100000000 -o "$out/init-data" "$S/components/persistence/init.c" "$out/mini.o" "$out/start.o"
xnu-clang -arch arm64 -isysroot "$THEOS/sdks/iPhoneOS16.5.sdk" -Wall -Wextra -Werror -O2 -o "$out/data-check" "$P1/src/data-check.c"
for f in "$out/init-data" "$out/data-check"; do file "$f" |grep 'Mach-O 64-bit executable arm64'; done
