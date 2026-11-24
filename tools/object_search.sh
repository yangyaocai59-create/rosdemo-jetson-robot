#!/usr/bin/env bash
# Explicit commands only; stack starts paused, search is the sole motion request.
set -eo pipefail
camera_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/camera" && pwd)"
command="${1:-help}"
if [[ "$command" == search && -z "${ROSDEMO_TASK_ID:-}" && "${ROSDEMO_LEGACY_MAINTENANCE:-0}" != 1 ]]; then
  shift
  exec /usr/bin/python3 "$camera_dir/../runtime/legacy_cli.py" search "$@"
fi
if [[ "$command" == search && -z "${ROSDEMO_TASK_ID:-}" ]]; then
  echo '维护入口：可能绕过统一任务占用；请确认其他任务和遥控已退出。' >&2
fi
case "$command" in
  help|-h|--help)
    echo 'Usage: bash ~/rosdemo_jetson_ws/tools/object_search.sh {vision|stack|search|stop|result|prepare-map}'
    echo 'vision: 相机识别；stack: 定位导航（暂停）；search: 开始真实搜索；stop: 暂停运动；result: 查看最新结果'
    exit 0 ;;
  prepare-map) shift; exec /usr/bin/python3 "$camera_dir/../tasks/prepare_environment.py" "$@" ;;
  result) exec /usr/bin/python3 "$camera_dir/search_result.py" ;;
  vision) exec bash "$camera_dir/start_object_vision.sh" all ;;
  stack|search|stop|mapping-adapter|preflight) ;;
  *) echo '未知命令，使用 help 查看'; exit 2 ;;
esac
source /opt/ros/humble/setup.bash
source "$camera_dir/../../install/setup.bash"
unset FASTDDS_DEFAULT_PROFILES_FILE FASTRTPS_DEFAULT_PROFILES_FILE
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
search_seconds="$(/usr/bin/python3 - "$camera_dir/.." <<'PYPOLICY'
import sys
sys.path.insert(0,sys.argv[1])
from framework.policy import POLICY
print(POLICY['search']['max_seconds'])
PYPOLICY
)"
# A prepared map is selected explicitly; verify files again before stack/search.
search_bundle=""
if [[ "$command" == stack || "$command" == search ]] && [[ -f "$HOME/rosdemo_tasks/search_environments/active.txt" ]]; then
  search_bundle="$(cat "$HOME/rosdemo_tasks/search_environments/active.txt")"
  /usr/bin/python3 - "$search_bundle" "$camera_dir/../tasks" <<'PYVERIFY'
import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[2])
from prepare_environment import verify
verify(json.loads((Path(sys.argv[1])/'manifest.json').read_text()))
PYVERIFY
fi
case "$command" in
  preflight) shift; exec /usr/bin/python3 "$camera_dir/../tasks/preflight.py" "$@" ;;
  mapping-adapter) shift; exec /usr/bin/python3 "$camera_dir/../tasks/mapping_adapter.py" "$@" ;;
  stack)
    bounds="[0.0,6.0,-9.0,1.0]"
    if [[ -n "$search_bundle" ]]; then
      localization_dir="$search_bundle"
      bounds="$(/usr/bin/python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["rectangle"])' "$search_bundle/environment.json")"
    else
    localization_dir="$(cat "$HOME/rosdemo_room_sessions/localization_runs/latest_localization.txt")"
    fi
    test -f "$localization_dir/localization.yaml" || { echo '没有可用定位配置'; exit 1; }
    exec ros2 launch rosdemo_exploration bringup.launch.py enable_motion:=true external_navigation:=true \
      patrol_bounds:="$bounds" max_run_s:="$search_seconds" slam_mode:=localization \
      slam_params_file:="$localization_dir/localization.yaml" nav_params_file:="$camera_dir/nav2_object_search.yaml" ;;
  search)
    checkpoint="$HOME/rosdemo_checkpoints/latest_room_mapping.json"
    home_config="$camera_dir/fixed_search_home.json"
    if [[ -n "$search_bundle" ]]; then
      checkpoint="$search_bundle/environment.json"
      home_config="$search_bundle/home.json"
    fi
    test -f "$checkpoint" || { echo '找不到环境地图检查点'; exit 1; }
    output="${ROSDEMO_SEARCH_OUTPUT:-$HOME/rosdemo_photos/search_$(date +%Y%m%d_%H%M%S)_$$}"
    echo "开始真实搜索；结果目录：$output。Ctrl+C中止；其他终端可使用 stop。"
    recovery_args=()
    if [[ -n "${ROSDEMO_RECOVERY_RESULT:-}" ]]; then
      recovery_args=(--operation "$ROSDEMO_SEARCH_OPERATION" --recovery-result "$ROSDEMO_RECOVERY_RESULT")
    fi
    exec /usr/bin/python3 "$camera_dir/run_object_search.py" "$output" --checkpoint "$checkpoint" --home-config "$home_config" --allow-motion --max-seconds "$search_seconds" --target "${ROSDEMO_SEARCH_TARGET:-bottle}" "${recovery_args[@]}" ;;
  stop)
    # No restart, no clearing faults, no kill-all; the existing supervisor owns stopping.
    timeout 12s ros2 service call /exploration/set_enabled std_srvs/srv/SetBool '{data: false}'
    echo '已执行暂停请求，请确认回复 success:true 和现场停车。未响应时不要以此代替现场急停。'
    ;;
esac
