#!/bin/bash
# Statically link just the source-built H.264 encoder plus its dependencies.
set -euo pipefail
source "$(dirname "$0")/env.sh"
commit=1bca62311e447fd9c39fc93de2c4b96cd5ce971c
src="$W/src/openh264"
if [[ ! -e "$src" ]]; then
    git clone --depth 1 --branch v2.7.0 https://github.com/cisco/openh264.git "$src"
fi
[[ $(git -C "$src" rev-parse HEAD) == "$commit" ]]
os=${1:-ios}
args=(-j6 OS=darwin ARCH=arm64 USE_ASM=Yes AR="$W/tools/bin/llvm-ar" CC=/usr/bin/clang CXX=/usr/bin/clang++)
case "$os" in
    ios) args+=("CFLAGS_OPT=-O3 -target arm64-apple-ios16.5 -isysroot $THEOS/sdks/iPhoneOS16.5.sdk -DAPPLE_IOS -fvisibility=hidden -ffunction-sections -fdata-sections") ;;
    host) ;;
    *) exit 2 ;;
esac
out="$W/out/avc/$os"
mkdir -p "$out"
tmp=$(mktemp -d "$out/build.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
git -C "$src" archive "$commit" | /usr/bin/tar -xf - -C "$tmp"
cd "$tmp"
# The archive has no writable .git. Derive version_gen.h from the pinned tree.
sed 's/\$FULL_VERSION/"1bca623"/g' codec/common/inc/version_gen.h.template >codec/common/inc/version_gen.h
export ZERO_AR_DATE=1
make -o generate-version "${args[@]}" libencoder.a libprocessing.a libcommon.a > "$out/build.log" 2>&1 || {
    grep -E -m8 'error:|No rule|Error [0-9]' "$out/build.log" || tail -10 "$out/build.log"
    exit 1
}
for f in libencoder.a libprocessing.a libcommon.a; do
    "$W/tools/bin/llvm-ar" t "$f" | grep -q 'aarch64_neon' || { echo "Missing NEON in $f";exit 1; }
    install -m 0600 "$f" "$out/$f"
done
install -m 0600 LICENSE "$out/LICENSE"
cd "$out"
shasum -a 256 *.a LICENSE > SHA256SUMS
cat SHA256SUMS
