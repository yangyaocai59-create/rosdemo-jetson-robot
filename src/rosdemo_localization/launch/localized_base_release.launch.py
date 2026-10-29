#!/usr/bin/env python3
# Copyright 2026 Yang
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Launch the guarded base driver with authoritative wheel/IMU fusion."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def generate_launch_description() -> LaunchDescription:
    """Make EKF the only /odom and odom-to-base_footprint owner."""
    localization_share = FindPackageShare("rosdemo_localization")
    base_release = PathJoinSubstitution(
        [FindPackageShare("rosdemo_base"), "launch", "base_driver_release.launch.py"]
    )
    ekf_config = PathJoinSubstitution(
        [localization_share, "config", "ekf_authoritative.yaml"]
    )

    base = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(base_release),
        launch_arguments={
            "device": LaunchConfiguration("device"),
            "publish_tf": "false",
            "odom_topic": "/wheel/odometry",
            "require_calibrated_imu": "true",
        }.items(),
    )
    ekf = Node(
        package="robot_localization",
        executable="ekf_node",
        name="rosdemo_ekf",
        parameters=[ekf_config],
        remappings=[("odometry/filtered", "/odom")],
        output="screen",
    )
    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "device",
                description="Required: verified STM32 serial path on this Jetson",
            ),
            base,
            ekf,
        ]
    )
