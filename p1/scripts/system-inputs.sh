#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
bash "$P1/scripts/stage-case.sh"
python3 "$P1/scripts/extract-ipsw.py" "$C/sysimage"
cd "$C"
KEEP=1 bash sysimage/fetch.sh
test -s sysimage/rootfs/sbin/launchd
test -s sysimage/rootfs/System/Library/CoreServices/SpringBoard.app/SpringBoard
test -s sysimage/20F66__iPhone10,3_6/dyld_shared_cache_arm64
