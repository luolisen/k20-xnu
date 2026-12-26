#!/bin/bash
set -eo pipefail
source "$(dirname "$0")/env.sh"
cd "$S"
python3 - "$W" <<'PY'
import hashlib,pathlib,runpy,sys,shutil
w=pathlib.Path(sys.argv[1])
a=runpy.run_path('tools/mk-ath10k.py')
a['CACHE'].mkdir(exist_ok=True,parents=True)
for filename,source,sha in a['SOURCES'].values():
    downloaded=w/'cache'/filename
    dest=a['CACHE']/filename
    if dest.is_file(): continue
    if downloaded.is_file():
        with downloaded.open('rb') as f:
            assert hashlib.file_digest(f,'sha256').hexdigest()==sha,filename
        shutil.copy2(downloaded,dest)
PY
python3 "$P1/scripts/fetch_wifi.py" "$S"
bash scripts/build-components.sh wifi
JOBS=8 bash scripts/build-components.sh kernel
python3 scripts/verify-products.py --complete
