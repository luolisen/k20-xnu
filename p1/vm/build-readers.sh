#!/bin/bash
set -euo pipefail
runuser -u k20build -- /bin/bash -eu -c '
P=/media/psf/ExStorage/k20-xnu-p1
V="$HOME/k20-xnu-p1/readers"
mkdir -p "$V"/{apfsprogs,xnu-src}
cd "$V"
tar xf "$P/cache/apfsprogs.tar" -C apfsprogs
tar xf "$P/cache/apfs-xnu.tar"
ln -sfn ../kernel xnu-src/xnu-8796.121.2
make -C apfsprogs/apfsck --silent --no-print-directory -j4
bash tools/apfs/build-tool.sh
sha256sum apfsprogs/apfsck/apfsck apfs-work/apfs-tool
'
