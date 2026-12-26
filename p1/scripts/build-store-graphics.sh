#!/bin/bash
# Offline only. Carry the tested EAGL bridge into a copy of the sealed G8 root.
set -euo pipefail
source "$(dirname "$0")/env.sh"
test "$#" -ge 2
# Refresh the network observer reference after the minimal performance image.
P1_LINK_HEALTH=1 bash "$P1/scripts/build-probes.sh"
bash "$P1/scripts/build-gl.sh" refresh
python3 "$P1/scripts/store_graphics.py" "$@"
cd "$C/userland"
tree=root-store
dest="$W/out/ios/root-store.apfs"
python3 ../tools/apfs/mkapfs.py -z --plain fw -o "$tree.apfs" "redwood=$tree"
chmod 0600 "$tree.apfs"
cp "$tree.apfs" "$dest.new"
cmp "$tree.apfs" "$dest.new"
mv "$dest.new" "$dest"
python3 "$P1/scripts/verify-apfs.py" root-store
