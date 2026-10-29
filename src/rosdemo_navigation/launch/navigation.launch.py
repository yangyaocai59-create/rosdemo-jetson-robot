"""Nav2 against existing SLAM; motion output is disconnected by default."""

from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, OpaqueFunction, LogInfo,
                            SetEnvironmentVariable, RegisterEventHandler, EmitEvent)
from launch.event_handlers import OnProcessExit
from launch.events import Shutdown
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node, ComposableNodeContainer
from launch_ros.descriptions import ComposableNode
from ament_index_python.packages import get_package_share_directory
from pathlib import Path


def start_navigation(context):
    value = LaunchConfiguration('enable_motion').perform(context).lower()
    if value not in ('true', 'false'):
        raise ValueError('enable_motion must be true or false')
    motion = value == 'true'
    share = Path(get_package_share_directory('rosdemo_navigation'))
    profile = Path(LaunchConfiguration('dds_profile').perform(context)).expanduser()
    if not profile.is_file():
        raise ValueError(f'Missing DDS profile: {profile}')
    params = str(Path(LaunchConfiguration('params_file').perform(context)).expanduser())
    if not Path(params).is_file():
        raise ValueError(f'Missing Nav2 parameters: {params}')
    collision_output = '/navigation/cmd_vel_collision'
    output = '/cmd_vel' if motion else '/navigation/cmd_vel_preview'
    specs = [
        ('nav2_controller', 'controller_server', 'controller_server',
         [('cmd_vel', '/navigation/cmd_vel_raw')], []),
        ('nav2_planner', 'planner_server', 'planner_server', [], []),
        ('nav2_bt_navigator', 'bt_navigator', 'bt_navigator', [], [{
            'default_nav_to_pose_bt_xml': str(share / 'behavior_trees' / 'to_pose.xml'),
            'default_nav_through_poses_bt_xml': str(share / 'behavior_trees' / 'through_poses.xml'),
        }]),
        ('nav2_velocity_smoother', 'velocity_smoother', 'velocity_smoother', [
            ('cmd_vel', '/navigation/cmd_vel_raw'),
            ('cmd_vel_smoothed', '/navigation/cmd_vel_smoothed')], []),
        ('nav2_collision_monitor', 'collision_monitor', 'collision_monitor', [], [{
            'cmd_vel_in_topic': '/navigation/cmd_vel_smoothed',
            'cmd_vel_out_topic': collision_output,
        }]),
    ]
    actions = [SetEnvironmentVariable('FASTRTPS_DEFAULT_PROFILES_FILE', str(profile)),
               LogInfo(msg=f'Jetson DDS transport profile: {profile}'), LogInfo(msg=(
        f'Nav2 output: {output}. Reuse existing base/EKF/lidar/SLAM. '
        'Close all keyboards before enabling motion. No goals are sent by this launch.'))]
    plugins = {
        'controller_server': 'nav2_controller::ControllerServer',
        'planner_server': 'nav2_planner::PlannerServer',
        'bt_navigator': 'nav2_bt_navigator::BtNavigator',
        'velocity_smoother': 'nav2_velocity_smoother::VelocitySmoother',
        'collision_monitor': 'nav2_collision_monitor::CollisionMonitor',
    }
    components = [ComposableNode(
        package=package, plugin=plugins[executable], name=name,
        parameters=[params] + extra, remappings=remappings)
        for package, executable, name, remappings, extra in specs]
    actions.append(Node(
        package='rosdemo_navigation', executable='scan_cmd_vel_guard.py',
        name='scan_cmd_vel_guard', output='screen', parameters=[{
            'input_topic': collision_output,
            'output_topic': output,
            'scan_topic': '/scan',
            'scan_timeout_s': 0.35,
        }]))
    # Configure/activate the command output before the producer. No automatic
    # lifecycle respawn or motion recovery after a process failure.
    components.append(ComposableNode(
        package='nav2_lifecycle_manager', plugin='nav2_lifecycle_manager::LifecycleManager',
        name='lifecycle_manager_navigation', parameters=[{
            'use_sim_time': False, 'autostart': False,
            'node_names': ['collision_monitor', 'velocity_smoother',
                           'controller_server', 'planner_server', 'bt_navigator'],
            'bond_timeout': 4.0, 'attempt_respawn_reconnection': False,
        }]))
    # Standard Humble component plugins share one process/context. Each gets
    # its own executor: lifecycle callbacks cannot block another component's
    # service executor. Keep rclcpp intra-process comms at its default (false)
    # so transient-local map/costmap topic QoS stays unchanged.
    container = ComposableNodeContainer(
        package='rosdemo_navigation', executable='nav2_managed_container',
        name='rosdemo_nav2_container', namespace='', output='screen',
        # Humble costmap child nodes read the process-wide ROS arguments;
        # component overrides alone only reach the parent server.
        parameters=[params], composable_node_descriptions=components, respawn=False,
        # The container intercepts stop signals, requests lifecycle shutdown,
        # then closes its context and exits without unloading component libraries.
        # Its own 12 s cleanup watchdog is inside this outer launch deadline.
        sigterm_timeout='14.0', sigkill_timeout='2.0')
    startup = Node(
        package='rosdemo_navigation', executable='nav2_startup_guard.py',
        name='nav2_startup_guard', output='screen', parameters=[{
            'discovery_settle_s': 3.0, 'startup_timeout_s': 35.0,
        }])

    def startup_exited(event, launch_context):
        if launch_context.is_shutdown:
            return []
        return [LogInfo(msg='Nav2 startup failed; stopping this launch without retry'),
                EmitEvent(event=Shutdown(reason='Nav2 lifecycle startup failed'))]

    def container_exited(event, launch_context):
        if launch_context.is_shutdown:
            return []
        return [LogInfo(msg='Nav2 component container exited; stopping this launch without retry'),
                EmitEvent(event=Shutdown(reason='Nav2 component container exited'))]

    actions.extend([
        RegisterEventHandler(OnProcessExit(target_action=container, on_exit=container_exited)),
        RegisterEventHandler(OnProcessExit(target_action=startup, on_exit=startup_exited)),
        LogInfo(msg='Nav2 composed startup: one process, dedicated executor per component'),
        container,
        startup,
    ])
    return actions


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument(
            'params_file', default_value=str(Path(get_package_share_directory(
                'rosdemo_navigation')) / 'config' / 'nav2.yaml'),
            description='Nav2 configuration; default preserves the accepted manual setup'),
        DeclareLaunchArgument(
            'dds_profile', default_value=str(Path(get_package_share_directory(
                'rosdemo_navigation')) / 'config' / 'fastdds_udp.xml'),
            description='Verified Jetson Fast DDS UDPv4 profile; does not change topic QoS'),
        DeclareLaunchArgument(
            'enable_motion', default_value='false',
            description='false: isolated command preview; true: output to real /cmd_vel'),
        OpaqueFunction(function=start_navigation),
    ])
