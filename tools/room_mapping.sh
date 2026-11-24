#!/usr/bin/env bash
set -eo pipefail
room_ws="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
# Manager-owned subprocesses retain the original implementation. Common
# interactive real runs go through the same manager as the web UI.
if [[ "${1:-}" == run && -z "${ROSDEMO_TASK_ID:-}" && "${ROSDEMO_LEGACY_MAINTENANCE:-0}" != 1 ]]; then
  for room_arg in "$@"; do
    if [[ "$room_arg" == --real ]]; then
      shift
      exec /usr/bin/python3 "$room_ws/tools/runtime/legacy_cli.py" map "$@"
    fi
  done
fi
if [[ -z "${ROSDEMO_TASK_ID:-}" && ( "${1:-}" == launch || "${1:-}" == start || "${1:-}" == return-home || "${ROSDEMO_LEGACY_MAINTENANCE:-0}" == 1 ) ]]; then
  echo '维护入口：可能绕过统一任务占用；请确认其他任务和遥控已退出。' >&2
fi
source /opt/ros/humble/setup.bash
source "$room_ws/install/setup.bash"
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
export RMW_FASTRTPS_PUBLICATION_MODE=ASYNCHRONOUS RMW_FASTRTPS_USE_QOS_FROM_XML=0
unset FASTDDS_DEFAULT_PROFILES_FILE
export FASTRTPS_DEFAULT_PROFILES_FILE="$room_ws/src/rosdemo_navigation/config/fastdds_udp.xml"
exec ros2 run rosdemo_auto_mapping room_mapping "$@"
