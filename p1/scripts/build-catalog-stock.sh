#!/bin/bash
# RAM only. Stable speaker, camera, network and GL options from the 181 trial.
set -euo pipefail
source "$(dirname "$0")/env.sh"
P1_GL_SURFACES=1 P1_CAMERA_TUNING=1 P1_SB_PREPARE=1 P1_PREVIEW_NEON=1 P1_CAMERA_LIFETIME=1 \
P1_LINK_HEALTH=1 P1_VIDEO_NEON=1 P1_CATALOG=1 P1_IDS=1 P1_CATALOG_STOCK=1 P1_ACCOUNT_PANEL=0 \
    bash "$P1/scripts/diag-image.sh" audio
