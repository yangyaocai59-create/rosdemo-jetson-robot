#!/usr/bin/env bash
set -eo pipefail
source /opt/ros/humble/setup.bash
source "$1/setup.bash"
unset FASTDDS_DEFAULT_PROFILES_FILE FASTRTPS_DEFAULT_PROFILES_FILE
export ROS_DOMAIN_ID=147 ROS_LOCALHOST_ONLY=1 RMW_IMPLEMENTATION=rmw_fastrtps_cpp PYTHONDONTWRITEBYTECODE=1
exec /usr/bin/python3 -B "$3/tools/validation/navigation_observer_ros_preview.py" --output "$2"
