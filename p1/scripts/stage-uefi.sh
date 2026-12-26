#!/bin/bash
set -euo pipefail
P=${K20_WORK:-/Volumes/ExStorage/k20-xnu-p1}
M="$P/src/helium/Mu-Silicium"
# Use the same overlay-resolved, live-board-checked DTB as pack_ram.py.
python3 "$(dirname "$0")/board.py"
blob="$P/out/board/raphael.dtb"
test "$(fdtget -t s "$blob" / model)" = RAPHAEL
test "$(fdtget -t x "$blob" / qcom,board-id)" = "28 0"
test -f "$M/Binaries/raphael/manifest.json"
cp "$blob" "$M/Resources/DTBs/raphael.dtb"
cp "$(dirname "$0")"/../vm/unpack.sh "$P/vm/unpack.sh"
cd "$M"
export COPYFILE_DISABLE=1
tar --no-xattrs --no-mac-metadata --exclude='*/.DS_Store' -cf - .git .gitmodules .gitignore Binaries/.git Binaries/raphael Common Mu_Basecore Platforms Resources Silicon Silicium-ACPI BootShim build_uefi.py pip-requirements.txt | zstd -q -T4 -2 -f -o "$P/cache/mu-raphael.tar.zst"
prlctl exec Ubuntu26.04 /bin/bash /media/psf/ExStorage/k20-xnu-p1/vm/unpack.sh
