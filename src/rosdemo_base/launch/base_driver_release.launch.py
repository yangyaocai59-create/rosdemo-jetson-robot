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

"""Launch the accepted base configuration and activate it exactly once."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, EmitEvent, RegisterEventHandler
from launch.event_handlers import OnProcessStart
from launch.events import matches_action
from launch.substitutions import Command, LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import LifecycleNode, Node
from launch_ros.event_handlers import OnStateTransition
from launch_ros.events.lifecycle import ChangeState
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare
from lifecycle_msgs.msg import Transition


def generate_launch_description() -> LaunchDescription:
    package_share = FindPackageShare("rosdemo_base")
    description_share = FindPackageShare("rosdemo_description")
    config_file = PathJoinSubstitution(
        [package_share, "config", "base_driver_release.yaml"]
    )
    xacro_file = PathJoinSubstitution(
        [description_share, "urdf", "rosdemo.urdf.xacro"]
    )
    publish_tf = LaunchConfiguration("publish_tf")
    device = LaunchConfiguration("device")
    params_file = LaunchConfiguration("params_file")
    odom_topic = LaunchConfiguration("odom_topic")
    require_calibrated_imu = LaunchConfiguration("require_calibrated_imu")

    driver = LifecycleNode(
        package="rosdemo_base",
        executable="rosdemo_base_driver",
        name="rosdemo_base_driver",
        namespace="",
        parameters=[
            params_file,
            {
                "transport.device": ParameterValue(device, value_type=str),
                "publish_tf": ParameterValue(publish_tf, value_type=bool),
                "command.require_calibrated_imu": ParameterValue(
                    require_calibrated_imu, value_type=bool
                ),
            },
        ],
        remappings=[("odom", odom_topic)],
        output="screen",
    )

    configure_once = RegisterEventHandler(
        OnProcessStart(
            target_action=driver,
            on_start=[
                EmitEvent(
                    event=ChangeState(
                        lifecycle_node_matcher=matches_action(driver),
                        transition_id=Transition.TRANSITION_CONFIGURE,
                    )
                )
            ],
        )
    )
    activate_after_configure = RegisterEventHandler(
        OnStateTransition(
            target_lifecycle_node=driver,
            start_state="configuring",
            goal_state="inactive",
            entities=[
                EmitEvent(
                    event=ChangeState(
                        lifecycle_node_matcher=matches_action(driver),
                        transition_id=Transition.TRANSITION_ACTIVATE,
                    )
                )
            ],
        )
    )

    robot_description = ParameterValue(
        Command(["xacro ", xacro_file]), value_type=str
    )
    robot_state_publisher = Node(
        package="robot_state_publisher",
        executable="robot_state_publisher",
        name="robot_state_publisher",
        parameters=[{"robot_description": robot_description}],
        output="screen",
    )

    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "device",
                description="Required: verified STM32 serial path on this Jetson",
            ),
            DeclareLaunchArgument(
                "params_file",
                default_value=config_file,
                description="Base driver parameter YAML",
            ),
            DeclareLaunchArgument(
                "publish_tf",
                default_value="true",
                description="Allow the base driver to publish odom to base_footprint TF",
            ),
            DeclareLaunchArgument(
                "odom_topic",
                default_value="odom",
                description="Output topic for raw wheel odometry",
            ),
            DeclareLaunchArgument(
                "require_calibrated_imu",
                default_value="false",
                description="Inhibit motion until the STM32 IMU bias is valid",
            ),
            configure_once,
            activate_after_configure,
            robot_state_publisher,
            driver,
        ]
    )
