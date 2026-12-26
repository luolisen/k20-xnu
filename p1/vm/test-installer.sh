#!/bin/bash
# Only loopback adb fixtures and BusyBox temporary files on the Ubuntu build VM.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
P=/media/psf/ExStorage/k20-xnu-p1
V=/home/k20build/k20-xnu-p1
if ! command -v adb >/dev/null; then
  apt-get -o Acquire::Retries=2 -o Acquire::http::Timeout=20 install -y --no-install-recommends adb
fi
command -v busybox
command -v adb
install -d -o k20build -g k20build -m700 "$V/installer-check"
runuser -u k20build -- /bin/bash -eu -c '
  cd "$HOME/k20-xnu-p1/installer-check"
  tar xf /media/psf/ExStorage/k20-xnu-p1/cache/installer-src.tar
  export HACKIOS_TEST_BUSYBOX=$(command -v busybox) HACKIOS_TEST_ADB=$(command -v adb)
  export HOME="$PWD/test-home"
  mkdir -p "$HOME"
  python3 -B -m unittest discover -s installer/tests -p "test_*.py" -v
'
