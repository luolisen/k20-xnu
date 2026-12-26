#!/bin/bash
set -euo pipefail
P=/media/psf/ExStorage/k20-xnu-p1
V=/home/k20build/k20-xnu-p1
install -m 600 -o k20build -g k20build "$P/src/helium/Mu-Silicium/pip-requirements.txt" "$V/mu-requirements.txt"
runuser -u k20build -- /bin/bash -c 'set -eu
cd "$HOME/k20-xnu-p1"
python3 -m venv venv
venv/bin/pip --disable-pip-version-check install -r mu-requirements.txt > pip-build.log 2>&1 || { tail -20 pip-build.log; exit 1; }
venv/bin/pip freeze > pip-freeze.txt
venv/bin/python -c "import edk2toolext, coloredlogs, pefile"
echo "UEFI venv ready"'
