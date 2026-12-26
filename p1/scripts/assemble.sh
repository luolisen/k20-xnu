#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
flavor=${1:-gui}
case "$flavor" in gui|cli|basic) ;; *) exit 2;; esac
test -e "$C/sysimage/.done-rootfs" && test -e "$C/sysimage/.done-cryptex" && test -e "$C/sysimage/.done-cryptex-app" || exit 1
test "$(git -C "$S" rev-parse HEAD)" = 56b4ec4368e3cdfc2131592796d379806f52b82d
test "$(git -C "$W/src/helium" rev-parse HEAD)" = 57722468a3774e2ec60017705ec356ae9b31f40e
cd "$C"
python3 "$P1/scripts/cryptex.py"
# Start with the pinned blob even when prepare_sources has already patched the checkout.
git -C "$S" show HEAD:userland/build.sh > userland/build.sh
patch --batch -F 0 -p1 < "$P1/patches/004-ram-userland.patch"
python3 - "$P1" <<'VERIFY'
import hashlib,json,pathlib,sys
manifest=pathlib.Path(sys.argv[1]).parent/'evidence/p1/patch-series.json'
expected=json.loads(manifest.read_bytes())['patched_files']['userland/build.sh']
if hashlib.sha256(pathlib.Path('userland/build.sh').read_bytes()).hexdigest()!=expected:
    raise SystemExit('Incorrect staged build script')
VERIFY
git -C "$W/src/helium" archive HEAD userland/var | /usr/bin/tar -xf -
cp "$P1/src/rc-p1" "$P1/src/rc-jobs" userland/
python3 - "$W/private/vendor" <<'PY'
import sys,json,hashlib,shutil,os
from pathlib import Path
src=Path(sys.argv[1]); manifest=json.loads((src/'manifest.json').read_text())
for group in ('gpu','audio','bt'):
    out=Path('fw-'+group)
    out.mkdir(exist_ok=True)
    assert not out.is_symlink()
    for key,rec in manifest.items():
        if not key.startswith(group+'/'):continue
        p=src/key
        assert p.resolve().parent==src/group and hashlib.sha256(p.read_bytes()).hexdigest()==rec['sha256']
        f=out/p.name
        assert not f.is_symlink()
        shutil.copyfile(p,f)
        f.chmod(0o644)
for path in (Path('userland/var'),Path('userland')):
    for p in path.glob('**/*.plist') if path.name=='var' else path.glob('*.plist'):p.chmod(0o644)
for p in Path('userland/var').rglob('*'):
    if p.is_dir():p.chmod(0o755)
Path('userland/var').chmod(0o755)
PY
unset JOBS FLASHBOOT PREBUILT STOREFRONT MPSS_FW MODEM ADSP EXTRA EXTRA_SHARE CHECK SYSTEM RC_JOBS RC REST GL INJECT
export P1_ARTIFACTS="$S/build/artifacts" P1_SCRIPTS="$P1/scripts" P1_KEEP_TREE=1
export SHARE=1 WIFID=0 RC=rc-p1 RC_JOBS=rc-jobs
export INJECT='/redwood/lib/libhakios.dylib backboardd containermanagerd containermanagerd_system
/redwood/lib/libhakios.sb.dylib SpringBoard
/redwood/lib/libhakios.media.dylib mediaserverd'
case "$flavor" in
  cli) export RC=rc.ios INJECT= ;;
  gui) export REST=1 GL=1 ;;
esac
[[ ${K20_REBUILD_SYSTEM:-0} == 1 || -s userland/system.apfs ]] || export SYSTEM=1
[[ ${K20_REBUILD_SYSTEM:-0} == 0 ]] || export SYSTEM=1
bash userland/build.sh
test -s userland/root.apfs && test -s userland/system.apfs
test -s userland/root/sbin/init && test -s userland/root/bin/hello_dyn
for f in network nv-fsg nv-fsc nv-modemst1 nv-modemst2; do test ! -e "userland/root/fw/$f"; done
dest="$W/out/ios"
mkdir -p "$dest"
for f in root.apfs system.apfs; do
    out=$f
    [[ $f != root.apfs ]] || out=root-$flavor.apfs
    if [[ ! -s $dest/$out || userland/$f -nt $dest/$out ]]; then
        cp "userland/$f" "$dest/$out.new"
        cmp -s "userland/$f" "$dest/$out.new"
        mv "$dest/$out.new" "$dest/$out"
    fi
done
shasum -a 256 "$dest/root-$flavor.apfs" "$dest/system.apfs"
