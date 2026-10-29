#!/usr/bin/env bash
# Camera and detector only. No localization, base, navigation, or motion.
set -euo pipefail
camera_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
mode="${1:-all}"
case "$mode" in all|apple|bottle) ;; *) echo 'Usage: start_object_vision.sh [all|apple|bottle]' >&2; exit 2;; esac
export ROS_DOMAIN_ID="${ROSDEMO_VISION_DOMAIN_ID:-0}" ROS_LOCALHOST_ONLY="${ROSDEMO_VISION_LOCALHOST_ONLY:-0}"
exec 7>"${XDG_RUNTIME_DIR:-/tmp}/rosdemo-object-vision-${UID}.lock"
flock -n 7 || { echo 'Object vision is already running.' >&2; exit 1; }
# Both child scripts retain their own locks and refuse duplicate camera/detector.
camera_pid=''; detector_pid=''
cleanup() {
  trap '' INT TERM
  [[ -z "$detector_pid" ]] || kill -TERM "$detector_pid" 2>/dev/null || true
  [[ -z "$camera_pid" ]] || kill -TERM "$camera_pid" 2>/dev/null || true
  [[ -z "$detector_pid" ]] || wait "$detector_pid" 2>/dev/null || true
  [[ -z "$camera_pid" ]] || wait "$camera_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM
bash "$camera_dir/start_d455_preview.sh" & camera_pid=$!
# The two components can discover each other after launch; avoid a fixed wait.
bash "$camera_dir/start_detection.sh" "$mode" & detector_pid=$!
echo "Object vision: domain=$ROS_DOMAIN_ID target=$mode; PC preview http://JETSON_IP:8082"
echo 'Press Ctrl+C to stop camera and detector.'
wait -n "$camera_pid" "$detector_pid"
