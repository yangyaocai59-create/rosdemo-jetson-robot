"""Compose existing hardware/SLAM/Nav2; a single new room-level goal source."""
from pathlib import Path
import json
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument,OpaqueFunction,IncludeLaunchDescription,RegisterEventHandler,EmitEvent,ExecuteProcess,SetEnvironmentVariable
from launch.event_handlers import OnProcessExit
from launch.events import Shutdown
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory
from rosdemo_auto_mapping.launch_safety import shutdown_on_unexpected_exit
import yaml


def setup(context):
    folder=Path(LaunchConfiguration('session_directory').perform(context));real=LaunchConfiguration('enable_motion').perform(context)
    from rosdemo_auto_mapping.session_plan import load_session_plan
    _,files=load_session_plan(folder,allow_legacy=True)
    cfg=yaml.safe_load(files['room.yaml']);from rosdemo_auto_mapping.core import validate_config,envelope
    validate_config(cfg)
    node=Node(package='rosdemo_auto_mapping',executable='room_mapper',name='room_mapper',output='screen',parameters=[{'session_directory':str(folder)}])
    base=Path(get_package_share_directory('rosdemo_exploration'))/'launch/bringup.launch.py'
    stack=IncludeLaunchDescription(PythonLaunchDescriptionSource(str(base)),launch_arguments={
       'enable_motion':real,'external_navigation':'true','patrol_bounds':json.dumps(envelope(cfg)),
       'max_run_s':str(min(3600.,cfg['max_duration_s']+cfg['return_timeout_s']+60)),
       'slam_params_file':str(folder/'mapper.yaml'),'nav_params_file':str(folder/'nav2.yaml')}.items())
    recording=[]
    if cfg['record_rosbag']:
        bag=ExecuteProcess(cmd=['ros2','bag','record','-o',str(folder/'rosbag'),'/scan','/odom','/wheel/odometry','/imu/data_raw','/joint_states','/cmd_vel','/map','/tf','/tf_static','/diagnostics','/auto_mapping/state','/exploration/state','/plan'],output='screen')
        recording=[bag,RegisterEventHandler(OnProcessExit(target_action=bag,on_exit=shutdown_on_unexpected_exit('Evidence recorder exited; stop session')))]
    return [SetEnvironmentVariable('RMW_FASTRTPS_PUBLICATION_MODE','ASYNCHRONOUS'),SetEnvironmentVariable('RMW_FASTRTPS_USE_QOS_FROM_XML','0'),node,*recording,RegisterEventHandler(OnProcessExit(target_action=node,on_exit=shutdown_on_unexpected_exit('Room mapping task manager exited; fail closed'))),stack]


def generate_launch_description():
    return LaunchDescription([DeclareLaunchArgument('session_directory'),DeclareLaunchArgument('enable_motion',default_value='false'),OpaqueFunction(function=setup)])
