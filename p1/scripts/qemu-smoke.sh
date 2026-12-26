#!/bin/bash
# Run the freshly built firmware application under stock QEMU virt (never attach USB or physical disks).
set -euo pipefail
P=${K20_WORK:-/Volumes/ExStorage/k20-xnu-p1}
S="$P/src/raphael"
Q="$P/out/qemu"
K=${KERNEL:-$S/build/artifacts/kernel.macho}
FW=${QEMU_FIRMWARE:-/opt/homebrew/opt/qemu/share/qemu}
mkdir -p "$Q/esp/EFI/BOOT"
source "$S/xnu-env.sh"
SRC="$(cd "$(dirname "$0")/../src" && pwd)"
cd "$Q"
cp "$S/build/artifacts/loader.efi" esp/EFI/BOOT/BOOTAA64.EFI
cp "$FW/edk2-arm-vars.fd" vars.fd
mkdir -p root/sbin root/dev root/private/var root/tmp
cc=(xnu-clang -arch arm64 -Os -static -nostdlib -ffreestanding -fno-stack-protector -fno-builtin -I"$S/userland/libmini")
"${cc[@]}" -c "$S/userland/libmini/mini.c" -o mini.o
"${cc[@]}" -c "$S/userland/libmini/start.S" -o start.o
"${cc[@]}" -Wl,-e,_start -Wl,-pagezero_size,0x100000000 -o root/sbin/launchd "$SRC/ram-init.c" mini.o start.o
"${cc[@]}" -Wl,-e,_start -Wl,-pagezero_size,0x100000000 -o root/sbin/p1-child "$S/userland/src/child.c" mini.o start.o
printf 'raphael\n' > root/p1-sentinel
chmod 644 root/p1-sentinel
chmod 755 root root/sbin root/dev root/private root/private/var root/tmp root/sbin/{launchd,p1-child}
python3 "$S/tools/apfs/mkapfs.py" -o init.apfs Test=root
python3 "$S/xnuloader/mkpayload.py" -o payload.bin "kernel=$K" ramdisk=init.apfs --cmdline "loader_return_after=12 ufs=0 ufs_write=0 wifi=0 modem=0 adsp=0 gpu=0 cpus=1 -v"
exec qemu-system-aarch64 -M virt,gic-version=3 -cpu cortex-a76 -smp 1 -m 6G -accel tcg,tb-size=256 \
  -drive if=pflash,format=raw,readonly=on,file="$FW/edk2-aarch64-code.fd" \
  -drive if=pflash,format=raw,file=vars.fd \
  -drive file=fat:ro:esp,format=raw,if=virtio,readonly=on \
  -device loader,file=payload.bin,addr=0xF0000000,force-raw=on \
  -nic none -display none -serial stdio -monitor none -no-reboot
