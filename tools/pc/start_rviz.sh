#!/usr/bin/env bash
# Copy this file and navigation_remote.rviz into ~/rosdemo_rviz on the PC.
set -e

rviz_wired=false
if [[ "${1:-}" == --wired && $# == 1 ]]; then
  rviz_wired=true
elif (($#)); then
  echo '用法：bash start_rviz.sh [--wired]' >&2
  exit 2
fi

if [[ -n "${SSH_CONNECTION:-}" || -n "${SSH_TTY:-}" ]]; then
  echo '请在 PC 桌面的本地终端运行，不要在 SSH 到 Jetson 的终端运行。' >&2
  exit 1
fi
if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  echo '没有检测到图形桌面，请在 PC 桌面的本地终端运行。' >&2
  exit 1
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
rviz_config="$script_dir/navigation_remote.rviz"
if [[ ! -r "$rviz_config" ]]; then
  echo "缺少配置文件：$rviz_config，请将它与 start_rviz.sh 放在同一目录。" >&2
  exit 1
fi
if [[ ! -r /opt/ros/humble/setup.bash ]]; then
  echo 'PC 上没有找到 /opt/ros/humble/setup.bash。' >&2
  exit 1
fi

# Use PC system ROS only, without another terminal's workspace overlay.
unset AMENT_PREFIX_PATH COLCON_PREFIX_PATH CMAKE_PREFIX_PATH PYTHONPATH LD_LIBRARY_PATH
unset ROS_DISTRO ROS_VERSION ROS_PYTHON_VERSION
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0
export ROS_LOCALHOST_ONLY=0
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp
unset FASTRTPS_DEFAULT_PROFILES_FILE FASTDDS_DEFAULT_PROFILES_FILE
if "$rviz_wired"; then
  if [[ ! -r "$script_dir/fastdds_direct_pc.xml" ]]; then
    echo '缺少 fastdds_direct_pc.xml，请先复制当前有线配置。' >&2
    exit 1
  fi
  export FASTRTPS_DEFAULT_PROFILES_FILE="$script_dir/fastdds_direct_pc.xml"
  echo 'PC RViz：使用有线接口配置；请确保网线连接、当前 PC 地址与配置相符。'
fi

echo 'PC RViz：域 0，Fast DDS；等待 Jetson 已启动的机器人节点。'
exec /opt/ros/humble/bin/rviz2 -d "$rviz_config"
