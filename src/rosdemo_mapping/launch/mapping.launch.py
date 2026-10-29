"""Start SLAM only; use the existing chassis, EKF, model and lidar launches."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    params = PathJoinSubstitution([
        FindPackageShare('rosdemo_mapping'), 'config', 'mapper.yaml'])
    official_launch = PathJoinSubstitution([
        FindPackageShare('slam_toolbox'), 'launch', 'online_async_launch.py'])
    return LaunchDescription([
        DeclareLaunchArgument(
            'slam_params_file', default_value=params,
            description='SLAM parameters for the real chassis'),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(official_launch),
            launch_arguments={
                'slam_params_file': LaunchConfiguration('slam_params_file'),
                'use_sim_time': 'false',
            }.items()),
    ])
