#!/bin/bash
set -euo pipefail
source "$(dirname "$0")/env.sh"
P1_MOTION_REVISION=158 bash "$P1/scripts/build-motion.sh"
