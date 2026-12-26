#!/bin/bash
# On the Linux VM, copy the immutable output and use the reader built from this kernel.
set -euo pipefail
name=${1:?}
case "$name" in system|system-radio|root-gui|root-cli|root-basic|root-diag|root-metal|root-perf|root-camera|root-radio|root-combined|root-device|root-data|root-field|root-store|root-audio|root-settings|root-camcycle|root-camgesture|root-camwatch|root-camfront|smoke|flashboot|data-test|resource) ;; *) exit 2;; esac
runuser -u k20build -- /bin/bash -eu -c '
umask 077
cd "$HOME/k20-xnu-p1/readers"
P=/media/psf/ExStorage/k20-xnu-p1
n=$1
temp=$(mktemp --suffix=.apfs -p "$PWD")
trap "rm -f \"$temp\"" EXIT
cp "$P/out/ios/$n.apfs" "$temp"
hash=$(sha256sum "$temp" | cut -d" " -f1)
echo "Validating $n $hash"
apfsprogs/apfsck/apfsck -cw "$temp"
APFS_TOOL_VOLUME=0 apfs-work/apfs-tool census "$temp" > "$P/logs/$n.census.tmp"
test "$(sha256sum "$temp" | cut -d" " -f1)" = "$hash"
mv "$P/logs/$n.census.tmp" "$P/logs/$n.census"
echo "$hash" >"$P/logs/$n.checked"
' -- "$name"
