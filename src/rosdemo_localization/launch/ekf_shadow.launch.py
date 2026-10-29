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

"""Launch non-authoritative wheel/IMU fusion for validation."""

from launch import LaunchDescription
from launch.substitutions import PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def generate_launch_description() -> LaunchDescription:
    """Run an EKF that publishes a shadow topic and no TF."""
    config = PathJoinSubstitution(
        [FindPackageShare("rosdemo_localization"), "config", "ekf_shadow.yaml"]
    )
    return LaunchDescription(
        [
            Node(
                package="robot_localization",
                executable="ekf_node",
                name="rosdemo_ekf_shadow",
                parameters=[config],
                remappings=[("odometry/filtered", "odometry/filtered_shadow")],
                output="screen",
            )
        ]
    )
