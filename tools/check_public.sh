#!/bin/bash
# Host-only tests for a fresh Git clone. No ADB, firmware, IPSW or user logs.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
python3 tools/verify_series.py "${1:?provide path to the upstream Git repository}"
python3 tools/test_layout.py
python3 tools/test_install_local.py
PYTHONPATH=p1/tests python3 -m unittest test_store test_gl_refresh test_metal_cross \
  test_gnss_channels.TestBands.test_channel_totals \
  test_gnss_channels.TestBands.test_interrupted_checkpoint
tmp=$(mktemp -d)
trap 'rm -f "$tmp/gl-span"; rmdir "$tmp"' EXIT
cc -std=c11 -Wall -Wextra -Werror -O1 -Ip1/src -fsanitize=address,undefined \
   -fno-sanitize-recover=all p1/tests/gl-span.c -o "$tmp/gl-span"
"$tmp/gl-span"
