"""Explicit opt-in real sensor entry; default invocation opens no hardware."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    arguments = [
        DeclareLaunchArgument('enable_lidar', default_value='false'),
        DeclareLaunchArgument('serial_port', default_value=''),
        DeclareLaunchArgument('namespace', default_value=''),
        DeclareLaunchArgument('frame_id', default_value='laser'),
        DeclareLaunchArgument('scan_topic', default_value='/scan'),
        DeclareLaunchArgument('diagnostics_topic', default_value='/diagnostics'),
    ]
    return LaunchDescription(arguments + [Node(
        package='rosdemo_lidar', executable='c1_supervisor', output='screen',
        namespace=LaunchConfiguration('namespace'),
        condition=IfCondition(LaunchConfiguration('enable_lidar')),
        parameters=[{name: ParameterValue(LaunchConfiguration(name), value_type=str)
                     for name in ('serial_port', 'frame_id', 'scan_topic', 'diagnostics_topic')},
                    {'use_sim_time': False}],
    )])
