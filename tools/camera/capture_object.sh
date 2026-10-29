#!/usr/bin/env bash
set -eo pipefail
camera_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-95}" ROS_LOCALHOST_ONLY="${ROS_LOCALHOST_ONLY:-1}" RMW_IMPLEMENTATION=rmw_fastrtps_cpp
unset FASTDDS_DEFAULT_PROFILES_FILE
export FASTRTPS_DEFAULT_PROFILES_FILE="$camera_dir/../../src/rosdemo_navigation/config/fastdds_udp.xml"
export RMW_FASTRTPS_PUBLICATION_MODE=ASYNCHRONOUS RMW_FASTRTPS_USE_QOS_FROM_XML=0
exec /usr/bin/python3 "$camera_dir/capture_object.py" "$@"
