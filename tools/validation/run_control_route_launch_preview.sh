#!/usr/bin/env bash
set -eo pipefail
source /opt/ros/humble/setup.bash
source "$1/setup.bash"
export PYTHONDONTWRITEBYTECODE=1
exec python3 "$3/tools/validation/control_route_launch_preview.py" --output "$2"
