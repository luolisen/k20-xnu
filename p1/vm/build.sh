#!/bin/bash
# Run as the unprivileged build user. Only a local VM checkout is modified.
set -euo pipefail
umask 022
cd "$HOME/k20-xnu-p1"
V=$PWD
if [[ -e venv/bin/activate ]]; then source venv/bin/activate; fi
cd "$V/mu"
mode=${1:-DEBUG}
[[ $mode = DEBUG || $mode = RELEASE ]]
test "$(git rev-parse HEAD)" = e51cd877e31c8fbb322032dc4cb6715e83d25ad3
test "$(git -C Mu_Basecore rev-parse HEAD)" = cfb93724a06ff86ff5ba971413368a7809ee42a5
test -s Binaries/raphael/manifest.json
export WORKSPACE=$PWD EDK_TOOLS_PATH=$PWD/Mu_Basecore/BaseTools CONF_PATH=$V/conf
export PYTHON_COMMAND=python3 CLANG_BIN=/usr/bin/ CLANGPDB_AARCH64_PREFIX=aarch64-linux-gnu-
export SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)"
export PATH="$EDK_TOOLS_PATH/BinWrappers/PosixLike:$EDK_TOOLS_PATH/Source/C/bin:$PATH"
export PACKAGES_PATH="$PWD/Platforms/Xiaomi:$PWD/Common/Mu:$PWD/Common/Mu_OEM_Sample:$PWD/Mu_Basecore:$PWD/Silicon/Qualcomm:$PWD/Silicon/Silicium:$PWD/Silicium-ACPI:$PWD/Silicium-ACPI/Platforms/Xiaomi:$PWD/Silicium-ACPI/Silicon/Qualcomm"
export PYTHONPATH="$EDK_TOOLS_PATH/Source/Python"
mkdir -p "$CONF_PATH"
for file in target tools_def build_rule; do cp "$EDK_TOOLS_PATH/Conf/$file.template" "$CONF_PATH/$file.txt"; done
make -C "$EDK_TOOLS_PATH/Source/C" -j4 EXTRA_OPTFLAGS="-Wno-error -std=gnu17" > "$V/base.log" 2>&1 || { tail -25 "$V/base.log"; exit 1; }
for name in AsmMacroLib Auth-Service Boot-Manager Timer Usb-Bus; do
  patch="$PWD/Resources/MuPatches/$name.patch"
  if git -C Mu_Basecore apply --reverse --check "$patch" 2>/dev/null; then continue; fi
  git -C Mu_Basecore apply --check "$patch"
  git -C Mu_Basecore apply "$patch"
done
read -r fb fs blocks payload < <(python3 - <<'PY'
import tomllib, pathlib, re
fd=tomllib.loads(pathlib.Path('Resources/Configs/raphael.toml').read_text())['uefi_fd']
m=pathlib.Path('Platforms/Xiaomi/raphaelPkg/Library/MemoryMapLib/MemoryMapLib.c').read_text()
base,size=[int(x,16) for x in re.search(r'{"UEFI FD", (0x\w+), (0x\w+),',m).groups()]
assert (base,size)==(fd['base'],fd['size']) and size%4096==0
payload=re.search(r'{"XNU Payload", (0x\w+),',m)[1]
print(hex(base),hex(size),size//4096,payload)
PY
)
make -B -C BootShim REQUIRES_KERNEL_HEADER=1 FD_BASE="$fb" FD_SIZE="$fs" CFLAGS="--target=aarch64-linux-gnu -DPAYLOAD_BASE=$payload"
build -p raphaelPkg/raphael.dsc -a AARCH64 -b "$mode" -t CLANGPDB -n 4 \
 -D FD_BASE="$fb" -D FD_SIZE="$fs" -D FD_BLOCKS="$blocks" -D DEVICE_MODEL=0 \
 -D BUILDID_STRING=K20-P1 -D MEMORY_PROTECTION=TRUE -D SHIP_MODE=FALSE -D ENABLE_SECUREBOOT=0 \
 -y "$V/report-$mode.txt" -Y PCD -Y FLASH -Y BUILD_FLAGS > "$V/uefi-$mode.log" 2>&1 || { tail -35 "$V/uefi-$mode.log"; exit 1; }
fd="Build/raphaelPkg/${mode}_CLANGPDB/FV/SILICIUM_UEFI.fd"
test "$(stat -c%s "$fd")" = "$((fs))"
sha256sum "$fd" BootShim/BootShim.bin
