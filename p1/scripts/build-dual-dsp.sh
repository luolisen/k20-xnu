#!/bin/bash
set -euo pipefail
source "$(dirname "$0")/env.sh"
python3 "$P1/scripts/dual_dsp.py" --inspect
P1_MOTION_REVISION=159 P1_DSP_PAIR=1 bash "$P1/scripts/build-motion.sh"
