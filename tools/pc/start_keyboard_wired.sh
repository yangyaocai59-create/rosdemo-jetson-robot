#!/usr/bin/env bash
# Run on the PC desktop. Holds must still pass the existing teleop safety gate.
set -e
if [[ -n "${SSH_CONNECTION:-}" || -n "${SSH_TTY:-}" ]]; then
  echo '请在 PC 桌面的本地终端运行，不要在 SSH 终端运行。' >&2
  exit 1
fi
if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  echo '没有检测到图形桌面，请在 PC 桌面的本地终端运行。' >&2
  exit 1
fi
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
for pc_file in fastdds_direct_pc.xml pc_keyboard_teleop.py; do
  [[ -r "$script_dir/$pc_file" ]] || {
    echo "缺少 $script_dir/$pc_file，请先复制到 PC。" >&2
    exit 1
  }
done
unset AMENT_PREFIX_PATH COLCON_PREFIX_PATH CMAKE_PREFIX_PATH PYTHONPATH LD_LIBRARY_PATH
unset ROS_DISTRO ROS_VERSION ROS_PYTHON_VERSION FASTDDS_DEFAULT_PROFILES_FILE
source /opt/ros/humble/setup.bash
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
export FASTRTPS_DEFAULT_PROFILES_FILE="$script_dir/fastdds_direct_pc.xml"
echo 'PC 有线遥控：0.08 m/s、0.20 rad/s。点击窗口取得焦点，按住运动，松键停车。'
exec /usr/bin/python3 "$script_dir/pc_keyboard_teleop.py" --ros-args \
  -p linear_speed_m_s:=0.08 -p angular_speed_rad_s:=0.20
