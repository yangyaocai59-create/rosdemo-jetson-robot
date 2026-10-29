#!/usr/bin/env bash
set -eo pipefail
camera_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec 9>"${XDG_RUNTIME_DIR:-/tmp}/rosdemo-d455-preview-${UID}.lock"
flock -n 9 || { echo 'D455 session already running; stop it first.'; exit 1; }
if pgrep -f '^/opt/ros/humble/lib/(realsense2_camera/realsense2_camera_node|robot_state_publisher/robot_state_publisher)' >/dev/null ||
   pgrep -f '^(/usr/bin/python3 )?.*/(rosdemo_base_driver|c1_supervisor)( |$)' >/dev/null; then
  echo 'Existing model, base or sensor process found; do not duplicate publishers.'; exit 1
fi
source /opt/ros/humble/setup.bash
source "$camera_dir/../../install/setup.bash"
export ROS_DOMAIN_ID=95 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
unset FASTDDS_DEFAULT_PROFILES_FILE
export FASTRTPS_DEFAULT_PROFILES_FILE="$camera_dir/../../src/rosdemo_navigation/config/fastdds_udp.xml"
export RMW_FASTRTPS_PUBLICATION_MODE=ASYNCHRONOUS RMW_FASTRTPS_USE_QOS_FROM_XML=0
exec ros2 launch "$camera_dir/alignment.launch.py"
