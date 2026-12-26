#!/bin/bash
# G8 uses the normal G7 media stack, with passive feedback and light.
set -euo pipefail
source "$(dirname "$0")/env.sh"
python3 "$P1/scripts/light_inputs.py"
grep -aqF 'P1act: store=1 usb=0 imu=0 stimulus=0' "$S/build/artifacts/kernel.macho"
P1_STORE_SENSE=1 bash "$P1/scripts/build-store-motion.sh"
