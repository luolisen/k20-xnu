#!/bin/bash
# Archive the actual inputs, start an interactive run, then check identity and GPT.
# End a run with ram.py stop --run <UTC>. No timer is added here.
set -eo pipefail
# Bash reads the file incrementally. Parse the entire trial before handing
# off USB so a concurrent source edit cannot shift the post-run commands.
run_trial() {
source "$(dirname "$0")/env.sh"
N=${1:?need a new test number}
V=${2:?need the small volume variant}
shift 2
[[ $N =~ ^[0-9]{2,3}$ && $V =~ ^[a-z]+$ ]] || exit 2
D="$W/out/validated/ios-$N"
log="$W/logs/phone-ios-$N.log"
test ! -e "$log" && test ! -e "$P1/../evidence/p1/ios-$N.json" || exit 2
kernel=$(python3 "$P1/scripts/trial_kernel.py" "$V" "$@")
mkdir "$D"
cp -R "$W/out/ram" "$D/"
cp "$kernel" "$S/build/artifacts/loader.efi" "$W/out/ios/root-$V."{apfs,verified.json} "$W/out/ios/system-radio.verified.json" "$D/"
printf '%s\n' "$V" "$@" > "$D/trial-args"
(cd "$D" && find . -type f |sort |xargs shasum -a 256) > "$W/logs/sha-ios$N.txt"
python3 "$P1/scripts/ram.py" ios --local --cpus 7 --variant "$V" "$@" 2>&1 | tee "$log"
if ! grep -qFx -- '--installed' "$D/trial-args"; then
    python3 "$P1/scripts/gpt.py" > "$W/logs/gpt-after-ios$N.log"
fi
python3 "$P1/scripts/run-evidence.py" "$N"
(cd "$D" && shasum -a 256 -c "$W/logs/sha-ios$N.txt" >/dev/null)
python3 - "$P1/../evidence/p1/ios-$N.json" "$D" <<'PY'
import hashlib,json,sys
from pathlib import Path
doc=json.loads(Path(sys.argv[1]).read_text())
d=Path(sys.argv[2]); v=(d/'trial-args').read_text().splitlines()[0]
for name,key in [('kernel.macho','kernel_sha256'),('root-'+v+'.apfs','root_sha256')]:
    if hashlib.sha256((d/name).read_bytes()).hexdigest()!=doc[key]:raise RuntimeError('run did not use '+name)
if 'installed_source' in doc:
    if not doc['returned_store']['installed_slot_verified']:raise RuntimeError('installed return')
    print('Archived inputs and return to installed iOS verified. GPT checks are separate in recovery.')
else:
    if not doc['post_run_gpt_ok'] or not doc['android_automatic_return']:raise RuntimeError('post-run checks')
    print('Archived inputs, return and six GPT pairs verified.')
PY
}
run_trial "$@"
