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

"""Launch the lifecycle base driver and its minimal robot description."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import Command, LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare


def generate_launch_description() -> LaunchDescription:
    package_share = FindPackageShare("rosdemo_base")
    description_share = FindPackageShare("rosdemo_description")
    config_file = PathJoinSubstitution([package_share, "config", "base_driver.yaml"])
    xacro_file = PathJoinSubstitution(
        [description_share, "urdf", "rosdemo.urdf.xacro"]
    )
    device = LaunchConfiguration("device")
    publish_tf = LaunchConfiguration("publish_tf")
    max_linear_x = LaunchConfiguration("max_linear_x_m_s")
    max_angular_z = LaunchConfiguration("max_angular_z_rad_s")
    wheel_diameter = LaunchConfiguration("wheel_diameter_m")
    track_width = LaunchConfiguration("track_width_m")

    robot_description = ParameterValue(Command(["xacro ", xacro_file]), value_type=str)

    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "device",
                default_value="",
                description="Verified STM32 /dev/serial/by-id path; no implicit device",
            ),
            DeclareLaunchArgument(
                "publish_tf",
                default_value="false",
                description="Allow this driver to own odom -> base_footprint",
            ),
            DeclareLaunchArgument(
                "max_linear_x_m_s",
                default_value="0.20",
                description="Host-side linear.x safety limit",
            ),
            DeclareLaunchArgument(
                "max_angular_z_rad_s",
                default_value="1.50",
                description="Host-side angular.z safety limit",
            ),
            DeclareLaunchArgument(
                "wheel_diameter_m",
                default_value="0.065",
                description="Effective wheel diameter used by ROS odometry",
            ),
            DeclareLaunchArgument(
                "track_width_m",
                default_value="0.395",
                description="Effective track width used by ROS odometry",
            ),
            Node(
                package="robot_state_publisher",
                executable="robot_state_publisher",
                name="robot_state_publisher",
                parameters=[{"robot_description": robot_description}],
                output="screen",
            ),
            Node(
                package="rosdemo_base",
                executable="rosdemo_base_driver",
                name="rosdemo_base_driver",
                parameters=[
                    config_file,
                    {
                        "transport.device": ParameterValue(device, value_type=str),
                        "publish_tf": ParameterValue(publish_tf, value_type=bool),
                        "command.max_linear_x_m_s": ParameterValue(
                            max_linear_x, value_type=float
                        ),
                        "command.max_angular_z_rad_s": ParameterValue(
                            max_angular_z, value_type=float
                        ),
                        "geometry.wheel_diameter_m": ParameterValue(
                            wheel_diameter, value_type=float
                        ),
                        "geometry.track_width_m": ParameterValue(
                            track_width, value_type=float
                        ),
                    },
                ],
                output="screen",
            ),
        ]
    )
