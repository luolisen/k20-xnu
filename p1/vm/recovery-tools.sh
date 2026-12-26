#!/bin/bash
# Run in Ubuntu arm64. All test writes go to temporary regular files here.
set -euo pipefail
umask 077
test "$(uname -m)" = aarch64
P=/media/psf/ExStorage/k20-xnu-p1
cd /home/k20build/k20-xnu-p1
work=$(mktemp -d -p "$PWD" f2fs-test.XXXXXX)
trap 'rm -rf "$work"' EXIT
cd "$work"
mkdir runtime tree
for exe in /usr/sbin/partclone.f2fs /usr/sbin/fsck.f2fs; do
    test -x "$exe"
    install -m 0755 "$exe" runtime/
    ldd "$exe" | awk '{if ($3~/^\//) print $3; else if ($1~/^\//) print $1}' | while read -r lib; do
        install -m 0755 "$lib" "runtime/$(basename "$lib")"
    done
done
# glibc loads the stack unwinder lazily on pthread_exit. ldd omits it.
install -m 0755 /usr/lib/aarch64-linux-gnu/libgcc_s.so.1 runtime/libgcc_s.so.1
run() { local bin=$1; shift; runtime/ld-linux-aarch64.so.1 --inhibit-cache --library-path "$PWD/runtime" "$PWD/runtime/$bin" "$@"; }
truncate -s 1073741824 source.f2fs
test -f source.f2fs && test ! -L source.f2fs
mkfs.f2fs -f -t 0 -O extra_attr,inode_checksum,sb_checksum,encrypt -l K20LAB source.f2fs >mkfs.log
dd if=/dev/urandom of=tree/test.bin bs=4096 count=1031 status=none
sload.f2fs -f tree source.f2fs >sload.log
sha256sum source.f2fs >before
run partclone.f2fs -D -q -s source.f2fs -o domain -L partclone.log
sha256sum -c before
head -n 18 domain
run fsck.f2fs --dry-run --no-kernel-check -f source.f2fs >fsck.log
sha256sum -c before
tail -n 12 fsck.log
python3 - <<'PY'
from pathlib import Path
rows=[l.split() for l in Path('domain').read_text().splitlines() if l.strip() and l.strip()[0]!='#']
print('domain format',rows[:2])
assert rows[0]==['0x40000000','?']
spans=[(int(a,0),int(b,0),c) for a,b,c in rows[1:]]
assert spans and spans[0][0]==0 and spans[-1][0]+spans[-1][1]==1<<30
with open('source.f2fs','rb') as a,open('replayed.f2fs','xb') as b:
    b.truncate(1<<30)
    pos=0
    for off,n,flag in spans:
        assert pos==off and not (off|n)%4096 and n>0 and flag in ('+','?')
        pos+=n
        if flag=='+':
            a.seek(off);b.seek(off)
            while n:
                buf=a.read(min(1<<20,n))
                assert buf
                b.write(buf);n-=len(buf)
    assert pos==1<<30
PY
run fsck.f2fs --dry-run --no-kernel-check -f replayed.f2fs >fsck-copy.log
tail -n 10 fsck-copy.log
cmp source.f2fs replayed.f2fs || echo 'Unallocated blocks may differ. Both fsck runs must still pass.'
for check in fsck.log fsck-copy.log; do
    grep -q '\[Ok..\]' "$check"
    if grep -Eq '\[Fail\]|\[FIX\]|\[ASSERT\]' "$check"; then exit 1; fi
done
(cd runtime && sha256sum * > SHA256SUMS)
dpkg-query -W f2fs-tools partclone libc6
cp domain "$P/logs/f2fs-domain-example.txt"
tar -C runtime -cf "$P/cache/recovery-tools.tar.new" .
mv "$P/cache/recovery-tools.tar.new" "$P/cache/recovery-tools.tar"
echo 'Recovery tools verified on disposable F2FS image'
