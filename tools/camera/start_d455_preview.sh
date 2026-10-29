#!/usr/bin/env bash
set -eo pipefail
camera_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec 9>"${XDG_RUNTIME_DIR:-/tmp}/rosdemo-d455-preview-${UID}.lock"
flock -n 9 || { echo 'D455 preview is already running.'; exit 1; }
if pgrep -f '^/opt/ros/humble/lib/realsense2_camera/realsense2_camera_node' >/dev/null; then
  echo 'A RealSense driver is already running; close it first.'; exit 1
fi
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-95}" ROS_LOCALHOST_ONLY="${ROS_LOCALHOST_ONLY:-1}" RMW_IMPLEMENTATION=rmw_fastrtps_cpp
unset FASTDDS_DEFAULT_PROFILES_FILE
export FASTRTPS_DEFAULT_PROFILES_FILE="$camera_dir/../../src/rosdemo_navigation/config/fastdds_udp.xml"
export RMW_FASTRTPS_PUBLICATION_MODE=ASYNCHRONOUS RMW_FASTRTPS_USE_QOS_FROM_XML=0
camera_pid=''; preview_pid=''
cleanup() {
 trap '' INT TERM
 if [[ -n "$preview_pid" ]]; then kill -INT "$preview_pid" 2>/dev/null || true; fi
 if [[ -n "$camera_pid" ]]; then kill -INT "$camera_pid" 2>/dev/null || true; fi
 wait "$preview_pid" "$camera_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM
/opt/ros/humble/lib/realsense2_camera/realsense2_camera_node --ros-args -r __ns:=/camera -r __node:=d455 --params-file "$camera_dir/d455.yaml" &
camera_pid=$!
/usr/bin/python3 "$camera_dir/preview.py" &
preview_pid=$!
wait -n "$camera_pid" "$preview_pid"
