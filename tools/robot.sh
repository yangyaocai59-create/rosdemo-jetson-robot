#!/usr/bin/env bash
set -eo pipefail
robot_ws="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
source /opt/ros/humble/setup.bash
source "$robot_ws/install/setup.bash"
set -u
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
unset FASTDDS_DEFAULT_PROFILES_FILE
export FASTRTPS_DEFAULT_PROFILES_FILE="$robot_ws/src/rosdemo_navigation/config/fastdds_udp.xml"
exec /usr/bin/python3 "$robot_ws/tools/robot_session.py" "$@"
