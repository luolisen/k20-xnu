#!/bin/bash
# Build the isolated V24 Rust/AIR library. Does not replace G7 display libraries.
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
m="$W/src/metal"
v="$S/experiments/metal-apps-v24"
o="$W/out/metal-v24"
sysroot="$m/rust-std-1.99.1-aarch64-apple-ios/rust-std-aarch64-apple-ios"
test -d "$sysroot/lib/rustlib/aarch64-apple-ios/lib"
python3 - "$v" "$m" <<'PY'
import hashlib,json,sys
from pathlib import Path
v,m=map(Path,sys.argv[1:])
j=json.loads((v/'metal2vulkan-lock.json').read_bytes())
if len(j['source_changes'])!=72 or j['commit']!='555b13d57e09bff70996a88cff64f1275256d5cf':
    raise SystemExit('unexpected translator revision')
for row in j['source_changes']:
    f=m/'translator'/row['path']
    if hashlib.sha256(f.read_bytes()).hexdigest()!=row['after']:raise SystemExit('runtime differs '+row['path'])
PY
python3 "$P1/scripts/metal_sources.py"
mkdir -p "$m/build-bridge" "$m/userland/bridge" "$o"
cp "$v"/build-bridge/{Cargo.lock,Cargo.toml} "$m/build-bridge/"
cp "$v"/userland/bridge/*.rs "$m/userland/bridge/"
export CARGO_HOME="$m/cargo-home" CARGO_TARGET_DIR="$o/bridge-target"
export NMB_FIXTURE_AIR="$o/runtime_examples.air" NMB_FC_AIR="$o/function_constant.air" NMB_SCANOUT_AIR="$o/scanout_convert.air"
for t in "$NMB_FIXTURE_AIR" "$NMB_FC_AIR" "$NMB_SCANOUT_AIR"; do test -s "$t"; done
NMB_RUNTIME_ID=$(python3 - "$v" "$m" "$o" <<'PY'
import hashlib,sys
from pathlib import Path
v,m,o=map(Path,sys.argv[1:])
files=[v/'metal2vulkan-lock.json',v/'metal2vulkan-ios16.patch',m/'build-bridge/Cargo.lock',
       m/'build-bridge/Cargo.toml',*sorted((m/'userland/bridge').glob('*.rs')),
       *sorted(o.glob('*.air'))]
for crate in ('metal2vulkan-air','metal2vulkan','metal2vulkan-runtime'):
    root=m/'translator/crates'/crate
    files+=[root/'Cargo.toml',*sorted(root.rglob('*.rs'))]
digest=hashlib.sha256()
for f in files:
    base=next(p for p in (v,m,o) if p in f.parents)
    digest.update(f.relative_to(base).as_posix().encode()+b'\0'+hashlib.sha256(f.read_bytes()).digest())
print('raphael-v24-555b13d5-'+digest.hexdigest())
PY
)
export NMB_RUNTIME_ID
echo "runtime $NMB_RUNTIME_ID"
export CARGO_TARGET_AARCH64_APPLE_IOS_RUSTFLAGS="--sysroot=$sysroot"
export CC_aarch64_apple_ios="$S/xnu-deps/host/bin/xnu-clang"
export CFLAGS_aarch64_apple_ios="-isysroot $THEOS/sdks/iPhoneOS16.5.sdk"
export AR_aarch64_apple_ios="$(command -v llvm-ar)"
# cc-rs needs the iOS userland SDK. Rust host build scripts need macOS.
mkdir -p "$o/host-bin"
cat >"$o/host-bin/xcrun" <<'SH'
#!/bin/bash
case "$*" in
  '--show-sdk-path --sdk iphoneos'|'--sdk iphoneos --show-sdk-path')
    printf '%s\n' "$P1_IOS_USER_SDK" ;;
  *) exec /usr/bin/xcrun "$@" ;;
esac
SH
chmod 700 "$o/host-bin/xcrun"
export P1_IOS_USER_SDK="$THEOS/sdks/iPhoneOS16.5.sdk"
test -f "$P1_IOS_USER_SDK/usr/lib/libSystem.tbd"
export PATH="$o/host-bin:$PATH"
export IPHONEOS_DEPLOYMENT_TARGET=16.5
rustc -Vv
cargo build -j5 --manifest-path "$m/build-bridge/Cargo.toml" --release --target aarch64-apple-ios --locked
lib="$CARGO_TARGET_DIR/aarch64-apple-ios/release/libraphael_adreno_metal_bridge_ios16.a"
file "$lib"
shasum -a 256 "$lib"
