#!/bin/bash
# No UI actions, no GPS authority prompt, no playback or test pulses.
set -euo pipefail
source "$(dirname "$0")/env.sh"
P1_GL_SURFACES=1 P1_LINK_HEALTH=1 P1_SLPI=1 P1_SENSOR_FILES=1 P1_MOTION=1 \
P1_MOTION_REVISION=160 P1_DSP_PAIR=1 P1_LIGHT=1 P1_ORBITS=1 P1_QUIET_LOC=1 \
P1_GNSS_CLIENT=1 bash "$P1/scripts/diag-image.sh" device
