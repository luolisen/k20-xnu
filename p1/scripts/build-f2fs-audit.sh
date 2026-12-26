#!/bin/bash
# Native host reader for the FileVault-backed sparse restore. No block nodes.
set -eo pipefail
source "$(dirname "$0")/env.sh"
base=06c027abc6153c4a97cba5317844e8dcaaee3cf7
src="$W/src/f2fs-tools"
if ! test -d "$src/.git"; then git clone --depth 1 --branch v1.16.0 https://git.kernel.org/pub/scm/linux/kernel/git/jaegeuk/f2fs-tools.git "$src"; fi
test "$(git -C "$src" rev-parse HEAD)" = "$base"
tmp=$(mktemp -d "$W/tmp/f2fs-audit.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
git -C "$src" archive "$base" | tar xf -
cat > config.h <<'CONFIG'
#define HAVE_FCNTL_H 1
#define HAVE_STDLIB_H 1
#define HAVE_STRING_H 1
#define HAVE_SYS_IOCTL_H 1
#define HAVE_SYS_MOUNT_H 1
#define HAVE_SYS_UTSNAME_H 1
#define HAVE_UNISTD_H 1
#define HAVE_MEMSET 1
#define HAVE_FSTAT 1
#define HAVE_FSYNC 1
#define HAVE_UUID_UUID_H 1
#define HAVE_LIBUUID 1
#define HAVE_MACH_TIME_H 1
#define F2FS_TOOLS_VERSION "1.16.0-p1-readonly"
#define F2FS_TOOLS_DATE "2023-04-11"
CONFIG
python3 "$P1/scripts/f2fs-reader-source.py"
clang -O2 -DHAVE_CONFIG_H -I. -Iinclude -Ifsck -ffunction-sections -Wl,-dead_strip \
   lib/{libf2fs,libf2fs_io,libf2fs_zoned,nls_utf8}.c \
   fsck/{main,fsck,dump,mount,node,segment,dir,xattr,compress,dict,mkquota,quotaio,quotaio_tree,quotaio_v2}.c -o fsck.f2fs
mkdir -p "$W/tools/f2fs-audit"
install -m 0700 fsck.f2fs "$W/tools/f2fs-audit/fsck.f2fs"
"$W/tools/f2fs-audit/fsck.f2fs" -V
