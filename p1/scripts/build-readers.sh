#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
A="$W/src/apfsprogs"
if [[ ! -d "$A/.git" ]]; then
  git init -q "$A"
  git -C "$A" remote add origin https://github.com/linux-apfs/apfsprogs.git
fi
commit=1bd1c1c2140d13d1b6d2e03379316572bee70aa3
if ! git -C "$A" cat-file -e "$commit^{commit}" 2>/dev/null; then
  git -C "$A" fetch --depth=1 origin "$commit"
fi
git -C "$A" archive -o "$W/cache/apfsprogs.tar" "$commit"
git -C "$S" archive -o "$W/cache/apfs-xnu.tar" HEAD kernel/bsd/miscfs/apfs kernel/bsd/vfs kernel/bsd/sys/unicode.h tools/apfs
cp "$P1/vm/build-readers.sh" "$W/vm/"
prlctl exec Ubuntu26.04 /bin/bash /media/psf/ExStorage/k20-xnu-p1/vm/build-readers.sh
