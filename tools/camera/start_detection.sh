#!/usr/bin/env bash
set -eo pipefail
export DETECTION_TARGET="${1:-all}"
case "$DETECTION_TARGET" in apple|bottle|all) ;; *) echo 'Usage: start_detection.sh [apple|bottle|all]'; exit 2;; esac
camera_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec 8>"${XDG_RUNTIME_DIR:-/tmp}/rosdemo-d455-detection-${UID}.lock"
flock -n 8 || { echo 'Object detection is already running.'; exit 1; }
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-95}" ROS_LOCALHOST_ONLY="${ROS_LOCALHOST_ONLY:-1}" RMW_IMPLEMENTATION=rmw_fastrtps_cpp
unset FASTDDS_DEFAULT_PROFILES_FILE
export FASTRTPS_DEFAULT_PROFILES_FILE="$camera_dir/../../src/rosdemo_navigation/config/fastdds_udp.xml"
export RMW_FASTRTPS_PUBLICATION_MODE=ASYNCHRONOUS RMW_FASTRTPS_USE_QOS_FROM_XML=0
export PREVIEW_COLOR_TOPIC=/perception/annotated PREVIEW_PORT=8082
detector_pid=''; preview_pid=''
cleanup() {
 trap '' INT TERM
 if [[ -n "$preview_pid" ]]; then kill -INT "$preview_pid" 2>/dev/null || true; fi
 if [[ -n "$detector_pid" ]]; then kill -INT "$detector_pid" 2>/dev/null || true; fi
 wait "$preview_pid" "$detector_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM
/usr/bin/python3 "$camera_dir/detect_objects.py" &
detector_pid=$!
/usr/bin/python3 "$camera_dir/preview.py" &
preview_pid=$!
wait -n "$detector_pid" "$preview_pid"
