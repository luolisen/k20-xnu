#!/bin/bash
# Firmware fusion and native magnetic heading are separate measurements.
set -euo pipefail
source "$(dirname "$0")/env.sh"
P1_MOTION_REVISION=157 bash "$P1/scripts/build-motion.sh"
