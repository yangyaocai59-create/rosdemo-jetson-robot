"""SLAM Toolbox localization only; reuse the existing base, EKF, model and lidar."""
import math
from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory


def start_localization(context):
    prefix = Path(LaunchConfiguration('map_file_name').perform(context)).expanduser()
    if not prefix.is_absolute():
        raise RuntimeError('map_file_name must be an absolute posegraph filename prefix')
    for suffix in ('.posegraph', '.data'):
        path = Path(str(prefix) + suffix)
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f'Missing or empty saved posegraph file: {path}')
    pose = [float(LaunchConfiguration(key).perform(context))
            for key in ('initial_x', 'initial_y', 'initial_yaw')]
    if not all(math.isfinite(value) for value in pose):
        raise RuntimeError('Initial x/y/yaw must be finite; yaw is in radians')
    params = str(Path(LaunchConfiguration('params_file').perform(context)).expanduser())
    if not Path(params).is_file():
        raise RuntimeError(f'Missing localization parameters: {params}')
    private_prefix = LaunchConfiguration('localization_private_prefix').perform(context)
    remappings = []
    if private_prefix:
        from rosdemo_localization_context.endpoints import native_remappings
        remappings = native_remappings(private_prefix)
    return [Node(package='slam_toolbox', executable='localization_slam_toolbox_node',
                 name='slam_toolbox', output='screen', remappings=remappings, parameters=[params, {
                     'use_sim_time': False, 'mode': 'localization',
                     'map_file_name': str(prefix), 'map_start_pose': pose}])]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('map_file_name', description='Absolute saved prefix without .posegraph'),
        DeclareLaunchArgument('params_file', default_value=str(Path(
            get_package_share_directory('rosdemo_mapping')) / 'config' / 'localization.yaml')),
        DeclareLaunchArgument('initial_x', description='Known initial map x, metres'),
        DeclareLaunchArgument('initial_y', description='Known initial map y, metres'),
        DeclareLaunchArgument('initial_yaw', description='Known initial map yaw, radians'),
        DeclareLaunchArgument('localization_private_prefix', default_value='',
            description='Opt-in private native endpoints; requires runtime controlled ingress. Empty keeps legacy mode.'),
        OpaqueFunction(function=start_localization),
    ])
