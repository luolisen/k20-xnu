#!/bin/bash
set -euo pipefail
V=/home/k20build/k20-xnu-p1
P=/media/psf/ExStorage/k20-xnu-p1
test -d "$V" && test ! -e "$V/mu"
install -d -o k20build -g k20build -m 700 "$V/mu"
zstd -qdc "$P/cache/mu-raphael.tar.zst" | runuser -u k20build -- tar -xf - -C "$V/mu"
runuser -u k20build -- git -C "$V/mu" rev-parse HEAD
runuser -u k20build -- git -C "$V/mu/Mu_Basecore" rev-parse HEAD
du -sh "$V/mu"
