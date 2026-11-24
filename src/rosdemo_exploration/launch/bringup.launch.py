"""One fresh mapping stack. Exploration starts paused; RViz runs on the PC."""
from pathlib import Path
import json
import math
import time
import yaml

import rclpy

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, IncludeLaunchDescription,
                            OpaqueFunction, RegisterEventHandler,
                            SetEnvironmentVariable, EmitEvent, TimerAction)
from launch.event_handlers import OnProcessExit
from launch.events import Shutdown
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def include(package, filename, arguments=None):
    return IncludeLaunchDescription(PythonLaunchDescriptionSource(str(
        Path(get_package_share_directory(package)) / 'launch' / filename)),
        launch_arguments=(arguments or {}).items())


def supervisor_exit(event,context):
    # SIGINT already requests global shutdown. Re-emitting Shutdown from every
    # clean child exit races the ROS adapters; unexpected exits still stop all.
    if context.is_shutdown:return []
    return [EmitEvent(event=Shutdown(reason='Exploration supervisor or explorer exited'))]


def setup(context):
    share = Path(get_package_share_directory('rosdemo_exploration'))
    backend=LaunchConfiguration('control_backend',default='legacy').perform(context)
    if backend not in ('legacy','lease_v1'):raise ValueError('unsupported control backend')
    authority_arguments={name:LaunchConfiguration(name,default='').perform(context)
                         for name in ('authority_socket','authority_generation','authority_boot_id')}
    private_prefix=LaunchConfiguration('localization_private_prefix',default='').perform(context)
    if backend=='lease_v1':
        from rosdemo_motion_guard.routing import lease_route
        from rosdemo_localization_context.endpoints import endpoint_plan
        endpoint_plan(private_prefix)
        lease_route(enable_motion=LaunchConfiguration('enable_motion').perform(context).lower()=='true',
            socket_path=authority_arguments['authority_socket'],
            authority_generation=authority_arguments['authority_generation'],boot_id=authority_arguments['authority_boot_id'])
    device = LaunchConfiguration('device').perform(context)
    lidar = LaunchConfiguration('lidar_port').perform(context)
    for port in (device, lidar):
        if not Path(port).exists():
            raise ValueError(f'Serial device is not connected: {port}')
    if Path(device).resolve() == Path(lidar).resolve():
        raise ValueError('STM32 and lidar must use different serial devices')
    motion = LaunchConfiguration('enable_motion').perform(context).lower()
    external_text = LaunchConfiguration('external_navigation').perform(context).lower()
    if external_text not in ('true', 'false'):
        raise ValueError('external_navigation must be true or false')
    external = external_text == 'true'
    bounds = yaml.safe_load(LaunchConfiguration('patrol_bounds').perform(context))
    if external and (not isinstance(bounds, list) or len(bounds) != 4 or
                     not all(isinstance(v, (float, int)) and math.isfinite(v) for v in bounds) or
                     bounds[0] >= bounds[1] or bounds[2] >= bounds[3]):
        raise ValueError('External navigation requires [xmin,xmax,ymin,ymax] patrol bounds')
    slam_params = Path(LaunchConfiguration('slam_params_file').perform(context)).expanduser()
    if not slam_params.is_file():
        raise ValueError(f'Missing SLAM parameters: {slam_params}')
    mapper_config = yaml.safe_load(slam_params.read_text())['slam_toolbox']['ros__parameters']
    slam_mode = LaunchConfiguration('slam_mode').perform(context)
    if slam_mode not in ('mapping', 'localization'):
        raise ValueError('slam_mode must be mapping or localization')
    if slam_mode == 'localization':
        prefix = Path(mapper_config.get('map_file_name', '')).expanduser()
        initial_pose = mapper_config.get('map_start_pose', [])
        if (not prefix.is_absolute() or
                any(not Path(str(prefix)+s).is_file() for s in ('.posegraph', '.data')) or
                len(initial_pose) != 3 or not all(math.isfinite(v) for v in initial_pose)):
            raise ValueError('Localization requires saved graph and finite map_start_pose')
        slam = include('rosdemo_mapping', 'localization.launch.py', {
            'params_file': str(slam_params), 'map_file_name': str(prefix),
            'localization_private_prefix':private_prefix,
            **{k:str(v) for k,v in zip(('initial_x','initial_y','initial_yaw'),initial_pose)}})
    else:
        slam = include('rosdemo_mapping', 'mapping.launch.py',
                       {'slam_params_file': str(slam_params),'localization_private_prefix':private_prefix})
    if mapper_config.get('restamp_tf', False) or mapper_config.get('occupancy_grid_snapshot', False):
        marker = Path(get_package_share_directory('slam_toolbox')) / 'rosdemo_runtime_patch.json'
        if not marker.is_file():
            raise ValueError('This configuration requires the compiled workspace SLAM runtime patch; '
                             'the unmodified apt 2.6.10 binary does not support restamp_tf')
        features = json.loads(marker.read_text()).get('features', [])
        for feature in ('restamp_tf', 'occupancy_grid_snapshot'):
            if mapper_config.get(feature, False) and feature not in features:
                raise ValueError(f'This SLAM overlay does not support {feature}; rebuild it first')
        if mapper_config.get('occupancy_grid_snapshot') and 'independent_map_publication' not in features:
            raise ValueError('Snapshot mapping requires the v3 independent map publication patch')
        if (mapper_config.get('publish_graph', True) is False or mapper_config.get('occupancy_render_threads', 1) != 1) and 'bounded_parallel_occupancy_render' not in features:
            raise ValueError('This mapping configuration requires the v4 render patch')
        if mapper_config.get('occupancy_temporal_clearing',False) and 'observed_temporal_occupancy_clearing' not in features:
            raise ValueError('Temporal occupancy clearing requires the v5 SLAM runtime patch')
    nav_params = Path(LaunchConfiguration('nav_params_file').perform(context)).expanduser()
    if not nav_params.is_file():
        raise ValueError(f'Missing Nav2 parameters: {nav_params}')
    if motion not in ('true', 'false'):
        raise ValueError('enable_motion must be true or false')
    # Refuse a second base/map/navigation stack. A PC RViz node is fine.
    rclpy.init(args=[])
    probe = rclpy.create_node('exploration_startup_check')
    try:
        until = time.monotonic()+2.5
        while time.monotonic() < until:
            rclpy.spin_once(probe, timeout_sec=0.1)
        existing = set(probe.get_node_names()) & {
            'rosdemo_base_driver', 'rosdemo_ekf', 'slam_toolbox',
            'c1_supervisor', 'controller_server', 'planner_server',
            'bt_navigator', 'explore_node', 'exploration_session'}
        if existing or probe.get_publishers_info_by_topic('/cmd_vel'):
            raise ValueError(f'Stop the existing robot stack/keyboards first: {sorted(existing)}')
    finally:
        probe.destroy_node()
        rclpy.shutdown()
    manager = Node(package='rosdemo_exploration', executable='exploration_session.py',
                   name='exploration_session', output='screen', parameters=[{
                       'max_run_s': float(LaunchConfiguration('max_run_s').perform(context)),
                       'enable_motion': motion == 'true', 'external_navigation': external,
                       'expected_cmd_vel_publisher':'foundation_lease_guard' if backend=='lease_v1' else 'scan_cmd_vel_guard',
                       'require_nav2_startup_ready': True,
                       'patrol_bounds': [float(v) for v in bounds] if external else [0.0]*4}])
    explorer = Node(package='explore_lite', executable='explore', name='explore_node',
                    output='screen', parameters=[str(share/'config/explore.yaml')])
    shutdown_handlers = [RegisterEventHandler(OnProcessExit(
        target_action=node, on_exit=supervisor_exit))
        for node in ([manager] if external else [manager, explorer])]
    profile = str(Path(get_package_share_directory('rosdemo_navigation')) /
                  'config/fastdds_udp.xml')
    return [SetEnvironmentVariable('FASTRTPS_DEFAULT_PROFILES_FILE', profile),
            *shutdown_handlers,
            # Deserialize a saved graph before starting the time-critical USB
            # output worker. Loading a large graph concurrently can trip its
            # existing STATUS-age bound even while no motion is requested.
            slam,
            TimerAction(period=5.0, actions=[include(
                'rosdemo_localization', 'localized_base_release.launch.py',
                {'device': device})]),
            TimerAction(period=8.0, actions=[include(
                'rosdemo_lidar', 'c1.launch.py',
                {'enable_lidar': 'true', 'serial_port': lidar})]),
            # Let sensors settle before Nav2 lifecycle configuration. No goals
            # are sent until the explicit exploration start service succeeds.
            TimerAction(period=16.0, actions=[include('rosdemo_navigation', 'navigation.launch.py', {
                'enable_motion': motion,
                'control_backend':backend,**authority_arguments,
                'params_file': str(nav_params)}),
                manager] + ([] if external else [explorer]))]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('device', default_value='/dev/serial/by-id/'
                              'usb-STMicroelectronics_STM32_Virtual_ComPort_338536803133-if00'),
        DeclareLaunchArgument('lidar_port', default_value='/dev/serial/by-id/'
                              'usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_'
                              'baf1a0e6536eef11a515e7c2c169b110-if00-port0'),
        DeclareLaunchArgument('enable_motion', default_value='false'),
        DeclareLaunchArgument('control_backend',default_value='legacy'),
        DeclareLaunchArgument('authority_socket',default_value=''),
        DeclareLaunchArgument('authority_generation',default_value=''),
        DeclareLaunchArgument('authority_boot_id',default_value=''),
        DeclareLaunchArgument('localization_private_prefix',default_value=''),
        DeclareLaunchArgument('max_run_s', default_value='60.0'),
        DeclareLaunchArgument('external_navigation', default_value='false',
            description='Use bounded external waypoints instead of frontier exploration'),
        DeclareLaunchArgument('patrol_bounds', default_value='[]',
            description='External navigation map-frame [xmin,xmax,ymin,ymax] metres'),
        DeclareLaunchArgument('slam_mode', default_value='mapping',
            description='mapping: extend graph; localization: navigate within a fixed saved graph'),
        DeclareLaunchArgument('nav_params_file', default_value=str(Path(
            get_package_share_directory('rosdemo_exploration'))/'config/nav2_exploration.yaml')),
        DeclareLaunchArgument('slam_params_file', default_value=str(Path(
            get_package_share_directory('rosdemo_exploration'))/'config/mapper_exploration.yaml'),
            description='Fresh mapping defaults; an explicit saved-posegraph config continues mapping'),
        OpaqueFunction(function=setup)])
