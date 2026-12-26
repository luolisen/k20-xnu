#!/bin/bash
# Isolated 20F66 motion integration workload. Firmware and calibration in RAM.
set -euo pipefail
source "$(dirname "$0")/env.sh"
if [[ ! -e "$W/private/apple-services/20F66-motion" ]]; then python3 "$P1/scripts/motion_inputs.py"; fi
P1_MOTION=1 bash "$P1/scripts/build-sensor-files.sh"
