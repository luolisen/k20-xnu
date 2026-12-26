#!/bin/bash
set -euo pipefail
P=/media/psf/ExStorage/k20-xnu-p1
V=/home/k20build/k20-xnu-p1
mode=${1:-DEBUG}
[[ $mode = DEBUG || $mode = RELEASE ]]
install -m700 -o k20build -g k20build "$P/vm/build.sh" "$V/build.sh"
status=0
runuser -u k20build -- "$V/build.sh" "$mode" || status=$?
for name in base.log "uefi-$mode.log" "report-$mode.txt"; do
    if [[ -f $V/$name ]]; then cp "$V/$name" "$P/logs/$name"; fi
done
if ((status == 0)); then
    dir="$P/out/uefi/$mode"; mkdir -p "$dir"
    cp "$V/mu/Build/raphaelPkg/${mode}_CLANGPDB/FV/SILICIUM_UEFI.fd" "$V/mu/BootShim/BootShim.bin" "$dir/"
fi
exit "$status"
