#!/bin/bash
# No scheduled actions. Reuse the release camera and microphone paths.
set -euo pipefail
source "$(dirname "$0")/env.sh"
if [[ ! -e "$W/private/apple-services/20F66-motion" ]]; then python3 "$P1/scripts/motion_inputs.py"; fi
python3 "$P1/scripts/dual_dsp.py" --inspect
P1_STORE_MOTION=1 bash "$P1/scripts/build-store-av.sh"
