#!/bin/bash
# Raphael DSP observation only. No sensor calibration or configuration export.
set -euo pipefail
source "$(dirname "$0")/env.sh"
python3 "$P1/scripts/slpi_inputs.py" --full
P1_GL_SURFACES=1 P1_LINK_HEALTH=1 P1_SLPI=1 bash "$P1/scripts/diag-image.sh" device
