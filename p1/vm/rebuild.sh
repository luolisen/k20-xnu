#!/bin/bash
# Isolated repeat of a DEBUG/RELEASE build. No access to the handset.
set -eEuo pipefail
trap 'echo "isolated firmware build failed at line $LINENO" >&2' ERR
umask 077
P=/media/psf/ExStorage/k20-xnu-p1
V=/home/k20build/k20-xnu-p1
mode=${1:?mode}
label=${2:?label}
[[ $mode == DEBUG || $mode == RELEASE ]]
[[ $label =~ ^[a-zA-Z0-9_-]{1,24}$ ]]
base="$V/independent-$label"
out="$P/out/rebuild/uefi-$label"
test -d "$out" && test ! -e "$out/SILICIUM_UEFI.fd" && test ! -e "$base"
test -r "$V/venv/bin/activate"
test "$(df -B1 --output=avail "$V" | tail -1)" -gt 4294967296
install -d -m700 -o k20build -g k20build "$base" "$base/k20-xnu-p1" "$base/k20-xnu-p1/mu"
X="$base/k20-xnu-p1"
zstd -qdc "$P/cache/mu-raphael.tar.zst" | runuser -u k20build -- tar -xf - -C "$X/mu"
zstd -qdc "$P/cache/mu-more.tar.zst" | runuser -u k20build -- tar -xf - -C "$X/mu/Mu_Basecore"
test -d "$X/mu/Mu_Basecore/SecurityPkg/DeviceSecurity/SpdmLib/libspdm/include"
runuser -u k20build -- cp -a "$V/venv" "$X/venv"
test ! -e "$X/mu/Build" && test ! -e "$X/mu/BootShim/BootShim.bin"
# The early VM tarball has the upstream resource DTB. The boot packager
# appends out/board/raphael.dtb. Stage that same verified file for this run.
echo '5cc6d2f1b7fcd10ab8e36a31659be09cf349c1fdf6e6122d25f6eee243d334ae  '"$X/mu/Resources/DTBs/raphael.dtb" | sha256sum -c -
install -m600 -o k20build -g k20build "$P/out/board/raphael.dtb" "$X/mu/Resources/DTBs/raphael.dtb"
cmp -s "$P/out/board/raphael.dtb" "$X/mu/Resources/DTBs/raphael.dtb"
install -m700 -o k20build -g k20build "$out/build.sh" "$X/build.sh"
# The firmware contains paths in diagnostics and embedded PE records.
# Match the initial build directory inside a new mount namespace only.
# The running VM's working tree and mounts are left as they were.
unshare --mount --propagation private /bin/bash -euc '
    test "$(readlink /proc/self/ns/mnt)" != "$(readlink /proc/1/ns/mnt)"
    mount --bind "$1" "$2"
    test -e "$2/build.sh" && test ! -e "$2/mu/Build"
    runuser -u k20build -- /bin/bash "$2/build.sh" "$3"
' k20-private-build "$X" "$V" "$mode"
for file in base.log "uefi-$mode.log" "report-$mode.txt"; do cp "$X/$file" "$out/"; done
cp "$X/mu/Build/raphaelPkg/${mode}_CLANGPDB/FV/SILICIUM_UEFI.fd" "$X/mu/BootShim/BootShim.bin" "$out/"
