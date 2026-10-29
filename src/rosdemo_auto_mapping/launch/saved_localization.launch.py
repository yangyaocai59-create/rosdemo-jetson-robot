"""Independent stationary reload of a saved room; chassis velocity isolated."""
from pathlib import Path
import json
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument,OpaqueFunction,IncludeLaunchDescription,ExecuteProcess,RegisterEventHandler,SetEnvironmentVariable
from launch.event_handlers import OnProcessExit
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from ament_index_python.packages import get_package_share_directory
from rosdemo_auto_mapping.launch_safety import shutdown_on_unexpected_exit


def setup(context):
    folder=Path(LaunchConfiguration('session_directory').perform(context));session=json.loads((folder/'session.json').read_text());pose=session['initial_pose']
    bringup=IncludeLaunchDescription(PythonLaunchDescriptionSource(str(Path(get_package_share_directory('rosdemo_mapping'))/'launch/relocalization_bringup.launch.py')),launch_arguments={'map_file_name':session['map_prefix'],'params_file':str(folder/'localization.yaml'),**{k:str(v) for k,v in zip(('initial_x','initial_y','initial_yaw'),pose)}}.items())
    bag=ExecuteProcess(cmd=['ros2','bag','record','-o',str(folder/'rosbag'),'/scan','/map','/odom','/wheel/odometry','/imu/data_raw','/joint_states','/tf','/tf_static','/diagnostics','/cmd_vel','/relocalization/cmd_vel_disabled'],output='screen')
    return [SetEnvironmentVariable('RMW_FASTRTPS_PUBLICATION_MODE','ASYNCHRONOUS'),SetEnvironmentVariable('RMW_FASTRTPS_USE_QOS_FROM_XML','0'),RegisterEventHandler(OnProcessExit(on_exit=shutdown_on_unexpected_exit('Localization process exited; stop stationary session'))),bag,bringup]


def generate_launch_description():
    return LaunchDescription([DeclareLaunchArgument('session_directory'),OpaqueFunction(function=setup)])
