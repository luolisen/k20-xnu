#!/bin/bash
# No optical tests, touch playback, network association or lift actuation.
set -euo pipefail
source "$(dirname "$0")/env.sh"
P1_GL_SURFACES=1 P1_CAMERA_TUNING=1 P1_SB_PREPARE=1 P1_PREVIEW_NEON=1 P1_CAMERA_LIFETIME=1 \
P1_LINK_HEALTH=1 P1_VIDEO_NEON=1 P1_CAMERA_AVC=1 P1_CAMERA_COMPATIBLE=1 P1_CAMERA_AUDIO_CLOCK=1 \
P1_STORE_AV=1 bash "$P1/scripts/diag-image.sh" store
