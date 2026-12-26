#!/bin/bash
# Read-only factory registry for the RAM-only SDSP workload.
set -euo pipefail
source "$(dirname "$0")/env.sh"
python3 "$P1/scripts/sensor_rpc_inputs.py"
python3 "$P1/scripts/sensor_files.py"
P1_SENSOR_FILES=1 bash "$P1/scripts/build-slpi.sh"
