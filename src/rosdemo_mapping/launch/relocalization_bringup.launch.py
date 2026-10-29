"""Stationary saved-graph localization after moving the vehicle; no motion nodes."""
from pathlib import Path
import json
import math
import time

import rclpy
import yaml
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, GroupAction, IncludeLaunchDescription, OpaqueFunction, TimerAction, SetEnvironmentVariable
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import SetRemap


def include(package, filename, arguments):
    return IncludeLaunchDescription(PythonLaunchDescriptionSource(str(
        Path(get_package_share_directory(package)) / 'launch' / filename)),
        launch_arguments=arguments.items())


def setup(context):
    values = {k: LaunchConfiguration(k).perform(context) for k in
              ('map_file_name', 'params_file', 'initial_x', 'initial_y', 'initial_yaw', 'device', 'lidar_port')}
    for key in ('device', 'lidar_port', 'params_file'):
        if not Path(values[key]).expanduser().exists():
            raise ValueError(f'Missing {key}: {values[key]}')
    if Path(values['device']).resolve() == Path(values['lidar_port']).resolve():
        raise ValueError('STM32 and lidar must have separate serial ports')
    for key in ('initial_x', 'initial_y', 'initial_yaw'):
        if not math.isfinite(float(values[key])):
            raise ValueError('Initial pose must be finite')
    prefix = Path(values['map_file_name']).expanduser()
    if not prefix.is_absolute() or any(not Path(str(prefix)+s).is_file() for s in ('.posegraph', '.data')):
        raise ValueError('Absolute saved posegraph prefix and both files are required')
    config = yaml.safe_load(Path(values['params_file']).read_text())['slam_toolbox']['ros__parameters']
    required_features = [key for key in ('restamp_tf', 'occupancy_grid_snapshot') if config.get(key)]
    if config.get('occupancy_temporal_clearing'):
        required_features.append('observed_temporal_occupancy_clearing')
    if config.get('occupancy_grid_snapshot'):
        required_features.append('independent_map_publication')
    if config.get('publish_graph', True) is False or config.get('occupancy_render_threads', 1) != 1:
        required_features.append('bounded_parallel_occupancy_render')
    if required_features:
        marker = Path(get_package_share_directory('slam_toolbox')) / 'rosdemo_runtime_patch.json'
        if not marker.is_file():
            raise ValueError('Workspace SLAM runtime patch required by this configuration')
        supported = json.loads(marker.read_text()).get('features', [])
        if any(key not in supported for key in required_features):
            raise ValueError(f'SLAM overlay must support {required_features}; rebuild first')
    rclpy.init(args=[])
    probe = rclpy.create_node('stationary_relocalization_startup_check')
    try:
        deadline=time.monotonic()+2.5
        while time.monotonic()<deadline:
            rclpy.spin_once(probe, timeout_sec=.1)
        duplicates = set(probe.get_node_names()) & {'rosdemo_base_driver', 'rosdemo_ekf',
            'slam_toolbox', 'c1_supervisor', 'controller_server', 'planner_server',
            'bt_navigator', 'explore_node', 'exploration_session'}
        if duplicates or probe.get_publishers_info_by_topic('/cmd_vel'):
            raise ValueError(f'Close existing robot stack/keyboard first: {sorted(duplicates)}')
    finally:
        probe.destroy_node();rclpy.shutdown()
    profile = str(Path(get_package_share_directory('rosdemo_navigation')) / 'config' / 'fastdds_udp.xml')
    localization = include('rosdemo_mapping', 'localization.launch.py',
        {k:values[k] for k in ('map_file_name','params_file','initial_x','initial_y','initial_yaw')})
    # Isolation affects only the base include. Initial-pose messages still work.
    base = GroupAction([SetRemap(src='/cmd_vel', dst='/relocalization/cmd_vel_disabled'),
        include('rosdemo_localization','localized_base_release.launch.py', {'device':values['device']})])
    lidar = include('rosdemo_lidar','c1.launch.py',
                    {'enable_lidar':'true','serial_port':values['lidar_port']})
    return [SetEnvironmentVariable('FASTRTPS_DEFAULT_PROFILES_FILE',profile), localization,
            TimerAction(period=5.0,actions=[base]), TimerAction(period=8.0,actions=[lidar])]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('map_file_name'),
        DeclareLaunchArgument('params_file'),
        DeclareLaunchArgument('initial_x'), DeclareLaunchArgument('initial_y'), DeclareLaunchArgument('initial_yaw'),
        DeclareLaunchArgument('device', default_value='/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00'),
        DeclareLaunchArgument('lidar_port', default_value='/dev/serial/by-id/usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_baf1a0e6536eef11a515e7c2c169b110-if00-port0'),
        OpaqueFunction(function=setup)])
