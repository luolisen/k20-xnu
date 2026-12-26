#!/bin/bash
set -euo pipefail
umask 077
cd /home/k20build/k20-xnu-p1
work=$(mktemp -d -p "$PWD" f2fs-fix.XXXXXX)
trap 'rm -rf "$work"' EXIT
cd "$work"
mkdir tree
truncate -s 536870912 synthetic.img
test -f synthetic.img && test ! -L synthetic.img
mkfs.f2fs -f -t 0 -O extra_attr,inode_checksum,sb_checksum,encrypt -l K20LAB synthetic.img >/dev/null
printf 'sample file for Apple silicon fsck checker' >tree/file
sload.f2fs -f tree synthetic.img >/dev/null
zstd -q -1 synthetic.img -o /media/psf/ExStorage/k20-xnu-p1/cache/f2fs-test.zst -f
