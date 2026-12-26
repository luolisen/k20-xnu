#!/bin/bash
# Same isolated RAM hardware set as 159, with a shutdown-driven lifetime.
set -euo pipefail
source "$(dirname "$0")/env.sh"
python3 "$P1/scripts/dual_dsp.py" --inspect
grep -aqF 'P1service: streaming=' "$S/build/artifacts/kernel.macho"
P1_MOTION_REVISION=160 P1_DSP_PAIR=1 bash "$P1/scripts/build-motion.sh"
