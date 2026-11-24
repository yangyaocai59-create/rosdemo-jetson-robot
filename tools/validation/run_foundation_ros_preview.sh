#!/usr/bin/env bash
# Explicit test-only launch; arguments are paths, never shell source.
set -eo pipefail
source /opt/ros/humble/setup.bash
source "$1/setup.bash"
unset FASTDDS_DEFAULT_PROFILES_FILE FASTRTPS_DEFAULT_PROFILES_FILE
export ROS_DOMAIN_ID=138 ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
exec python3 "$3/tools/validation/foundation_ros_preview.py" --install "$1" --output "$2"
