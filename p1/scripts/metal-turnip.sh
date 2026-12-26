#!/bin/bash
# Separate from G7's Mesa 25 GL runtime. NativeAdreno v1 on arm64 20F66.
set -eo pipefail
source "$(dirname "$0")/env.sh"
source "$S/xnu-env.sh"
base="$W/out/metal-v24"
src="$W/src/metal/mesa-85fda3b"
ref="$W/src/unixnu"
abi="$S/experiments/metal-apps-v24/kernel-overlay/iokit/Kernel"
build="$base/tu"
export PATH="$W/tools/metal/glslang/16.7.0/bin:$PATH"
test "$(git -C "$ref" rev-parse HEAD)" = b6ae99c17194e6a18fd819d3148e69fe405e91fc
test "$(git -C "$src" rev-parse HEAD)" = 85fda3b36405bcaea8bffc64aa4f2651dc90770d
test "$(git -C "$src" rev-parse 'HEAD^{tree}')" = b72ff1eb2138026ed6aba524770899faabf7d7c8
test -f "$abi/NativeAdrenoABI.h"
mkdir -p "$base"
python3 - "$ref" "$src" "$base" <<'PY'
import sys,os,json,tempfile,subprocess,hashlib
from pathlib import Path
r,s,b=map(Path,sys.argv[1:])
sys.path.insert(0,str(r/'scripts'))
from mesa_patch_identity import validate_recorded_patches
j=json.loads((r/'scripts/data/adreno-compiler-inputs.json').read_bytes())
with tempfile.TemporaryDirectory(dir=b) as td:
 scan=Path(td);(scan/'.cache').mkdir();(scan/'patches').symlink_to(r/'patches',target_is_directory=True)
 validate_recorded_patches(scan,s,j)
print('Turnip: exact UniXNU patch replay',len(j['patches']))
PY
glslangValidator --version |head -1
cp "$S/xnu-deps/build/mesa/cross.ini" "$base/ios16.cross"
args=(setup "$build" "$src" --cross-file "$base/ios16.cross" --wrap-mode=nodownload
 -Dgallium-drivers= -Dvulkan-drivers=freedreno -Dfreedreno-kmds=darwin "-Dtu-darwin-abi-dir=$abi"
 -Dplatforms=macos -Dglx=disabled -Degl=disabled -Dgbm=disabled -Dopengl=false -Dgles1=disabled -Dgles2=disabled
 -Dllvm=disabled -Dshared-glapi=disabled -Dxmlconfig=disabled -Dshader-cache=disabled
 -Dtools= -Dbuild-tests=false -Dvideo-codecs= -Dvulkan-layers= -Dlibunwind=disabled -Dlmsensors=disabled
 -Dvalgrind=disabled -Dexpat=disabled -Dzstd=disabled -Dbuildtype=release -Db_ndebug=true)
if [[ -f "$build/meson-private/coredata.dat" ]];then args+=(--reconfigure);fi
meson "${args[@]}"
ninja -C "$build" -j6 src/freedreno/vulkan/libvulkan_freedreno.dylib
out="$build/src/freedreno/vulkan/libvulkan_freedreno.dylib"
file "$out";otool -L "$out";shasum -a 256 "$out"
