#!/bin/bash
# Compile the checked-out P1 source set after checking all applied deltas.
set -eo pipefail
source "$(dirname "$0")/env.sh"
label=${1:?give the build log a unique suffix}
[[ $label =~ ^[A-Za-z0-9_-]+$ ]] || exit 2
log="$W/logs/kernel-$label.log"
test ! -e "$log" || exit 2
python3 "$P1/scripts/check-series.py"
python3 "$P1/scripts/charge_inputs.py" > "$W/logs/smb5-$label.log"
python3 -c 'import sys; sys.path.insert(0,sys.argv[1]); import ipa_inputs; ipa_inputs.verify(5)' "$P1/scripts"
(cd "$S" && JOBS="${JOBS:-8}" bash scripts/build-components.sh kernel) > "$log" 2>&1 || {
  tail -60 "$log" >&2; exit 1;
}
tail -4 "$log"
shasum -a 256 "$S/build/artifacts/kernel.macho"
