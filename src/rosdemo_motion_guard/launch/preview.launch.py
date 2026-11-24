from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('socket_path'), DeclareLaunchArgument('authority_generation'),
        DeclareLaunchArgument('boot_id'),
        Node(package='rosdemo_motion_guard', executable='lease_guard_preview',
             parameters=[{'socket_path': LaunchConfiguration('socket_path'),
                          'authority_generation': LaunchConfiguration('authority_generation'),
                          'boot_id': LaunchConfiguration('boot_id'),
                          'output_topic': '/test/foundation/cmd_vel'}])])
