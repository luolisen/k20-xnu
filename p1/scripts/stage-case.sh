#!/bin/bash
# Use a project-only case-sensitive image on ExStorage. Keep the Android snapshot on FileVault.
set -euo pipefail
source "$(dirname "$0")/env.sh"
mount=/Volumes/K20P1Build
image="$W/staging/iOS16.sparsebundle"
test -d "$S/userland" && test -f "$S/xnu-env.sh"
mkdir -p "$W/staging"
if [[ ! -e $image ]]; then
    hdiutil create -size 48g -type SPARSEBUNDLE -fs 'Case-sensitive APFS' -volname K20P1Build -nospotlight "$image"
fi
if ! mount | grep -Fq " on $mount ("; then
    test ! -e "$mount"
    hdiutil attach -nobrowse -noautoopen "$image"
fi
mount | grep -F " on $mount ("
python3 - "$image" "$mount" <<'PYINFO'
import subprocess, sys, plistlib
matches=[x for x in plistlib.loads(subprocess.check_output(['hdiutil','info','-plist']))['images']
         if x.get('image-path')==sys.argv[1] and any(e.get('mount-point')==sys.argv[2] for e in x['system-entities'])]
if len(matches)!=1: raise SystemExit('unexpected mounted image')
PYINFO
test "$(diskutil info -plist "$mount" | /usr/bin/plutil -extract VolumeName raw -)" = K20P1Build
mkdir -p "$C"
chmod 700 "$C"
test ! -e "$mount/BUILD"
# Keep both trees on this volume, never hard link a source extraction to a mutable staging copy.
for item in sysimage userland; do
  mkdir -p "$C/$item"
  git -C "$S" archive HEAD "$item" | /usr/bin/tar -xf - -C "$C"
done
for item in xnu-env.sh tools xnu-deps kernel components; do
  if [[ ! -e $C/$item ]]; then ln -s "$S/$item" "$C/$item"; fi
  [[ $(readlink "$C/$item") == "$S/$item" ]]
done
df -h "$mount"
