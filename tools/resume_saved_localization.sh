#!/usr/bin/env bash
# Manual resume; never starts navigation, teleop, motion goals or calibration.
set -eo pipefail
unset AMENT_PREFIX_PATH COLCON_PREFIX_PATH CMAKE_PREFIX_PATH PYTHONPATH LD_LIBRARY_PATH
unset FASTRTPS_DEFAULT_PROFILES_FILE FASTDDS_DEFAULT_PROFILES_FILE
source /opt/ros/humble/setup.bash
source /home/jetson/rosdemo_jetson_ws/install/setup.bash
set -u
export ROS_DOMAIN_ID=0 ROS_LOCALHOST_ONLY=0 RMW_IMPLEMENTATION=rmw_fastrtps_cpp
exec /usr/bin/python3 /home/jetson/rosdemo_jetson_ws/tools/resume_saved_localization.py "$@"
